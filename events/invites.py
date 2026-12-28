"""Calendar entries for someone on an event's crew: when they are needed, not the event's whole window.

``entries(person, event)`` works them out from their crew rows (``docs/plans/crew-invites.md``, "What goes in someone's
calendar"):

- The pieces are the parts they are tied to, or else the event itself and all its parts.
- An event of ``EventRules.invite_long_hours`` or more with no part inside it isn't working time (a rental, a run of
  shows): an all-day entry on its first day and one on its last, shown as free.
- Pieces less than ``EventRules.invite_merge_hours`` apart are one entry.
- A call time moves the start of the first entry that ends after it. Nothing relies on one: without it an entry starts
  when its first piece does, and no earlier time is guessed.
- An event whose times aren't known is all-day on its days. A piece that ends when it starts, or before, gets an hour.

Someone with two rows on the event (two departments) gets one set of entries, their jobs joined in the title. An entry
has the ``cal_*`` methods ``cal.generate_ics`` reads.

``send(now)``, the ``send-crew-invites`` job, keeps calendars right: it works out every entry that should be in
someone's calendar, compares it with what was sent (``CrewInvite``) and emails only the difference, one email for each
entry (Outlook may act on only the first of several in one email). A new entry is an invite, a changed one an update
with the next ``SEQUENCE``, and one nobody should have any more a cancellation: the event was called off or unconfirmed,
they left the crew, unticked *Events I'm on the crew of* or were deactivated, or a part went. Only confirmed events that
need crew and aren't tests, and only entries that haven't ended. The first run ever records what everyone has and sends
nothing, so the crews already on events when it starts aren't all emailed at once.

Anyone who can see an event can ask for it in their calendar too (``CalendarFollow``, ``followed``): the event and its
parts shown on calendars, kept right the same way, and canceled once they can't see it any more. Their crew entries
take its place while they have any.
"""
import datetime
import hashlib
from collections import defaultdict
from dataclasses import dataclass, field

from django.conf import settings
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from data.jobs import each
from events.models import CalendarFollow, CrewInvite, EventKind, EventRules, Position, get_host
from events.states import State
from events.visibility import can_view
from helpers.challenges import still_here

HOUR = datetime.timedelta(hours=1)


@dataclass
class Piece:
    """One stretch of the event someone is needed for: a part, or the event itself (``part`` None)."""
    name: str
    start: datetime.datetime
    end: datetime.datetime
    place: object
    part: object = None
    end_unknown: bool = False


@dataclass
class Entry:
    """One calendar entry: timed, or all-day from ``start`` to ``end`` as dates (``end`` the last day)."""
    event: object
    person: object
    title: str
    start: object
    end: object
    pieces: list = field(default_factory=list)
    all_day: bool = False
    free: bool = False
    notes: list = field(default_factory=list)
    sequence: int = 0
    kind: str = 'crew'
    nth: int = 1

    @property
    def until(self):
        """When it ends, as a time, all-day ones at the end of their last day."""
        if not self.all_day:
            return self.end
        return timezone.make_aware(datetime.datetime.combine(self.end + datetime.timedelta(days=1), datetime.time()))

    @property
    def begins(self):
        """When it starts, as a time, all-day ones at the start of their first day."""
        return timezone.make_aware(datetime.datetime.combine(self.start, datetime.time())) if self.all_day else self.start

    def digest(self):
        """What a calendar shows of it, in short, to tell when it changed."""
        shown = '\n'.join(map(str, (self.title, self.start, self.end, self.all_day, self.free, self.cal_location(),
                                     self.cal_desc())))
        return hashlib.sha256(shown.encode()).hexdigest()

    @property
    def day(self):
        return self.start if self.all_day else timezone.localdate(self.start)

    def cal_name(self):
        return self.title

    def cal_start(self):
        return self.start

    def cal_end(self):
        """An all-day entry ends on the day after its last one, as calendars count it."""
        return self.end + datetime.timedelta(days=1) if self.all_day else self.end

    def cal_location(self):
        place = self.pieces[0].place if self.pieces else self.event.location
        return getattr(place, 'name', '') or ''

    def cal_desc(self):
        """Every piece in it with its time and place, what is not known, and the LNL contact."""
        lines = ['%s: %s%s' % (piece.name, _when(piece), ', %s' % piece.place.name if piece.place else '')
                 for piece in self.pieces]
        contact = self.event.lnl_contact
        return '\n'.join([*lines, *([''] if lines and self.notes else []), *self.notes,
                          *(['', 'LNL contact: %s' % contact.name] if contact else [])])

    def cal_link(self):
        return self.event.cal_link()

    def cal_guid(self):
        """One a calendar keeps per person, event and day, so a later invite for the same day replaces it. A second
        entry on one day is numbered (``nth``), or the job would keep only one of them."""
        return '%s-%d-%d-%s%s@lnldb' % (self.kind, self.event.pk, self.person.pk, self.day.strftime('%Y%m%d'),
                                        '-%d' % self.nth if self.nth > 1 else '')


def _when(piece):
    start, end = timezone.localtime(piece.start), timezone.localtime(piece.end)
    if piece.end_unknown:
        return 'from %s' % date_format(start, 'D M j, g:i A')
    last = date_format(end, 'g:i A' if end.date() == start.date() else 'D M j, g:i A')
    return '%s to %s' % (date_format(start, 'D M j, g:i A'), last)


def entries(person, event, rows=None):
    """The calendar entries of someone on this event's crew, soonest first, or none if they aren't on it. ``rows`` are
    their crew rows on it, when the caller has them."""
    rows = list(rows if rows is not None else Position.objects.filter(event=event, person=person)
                .prefetch_related('occurrences__location'))
    if not rows:
        return []
    jobs = ', '.join(dict.fromkeys(row.job for row in rows))
    tied = {part.pk: part for row in rows for part in row.occurrences.all()}
    parts = tied.values() if tied else event.occurrences.select_related('location')
    found = _built(person, event, '%s: %s' % (jobs, event.event_name), parts, whole=not tied, kind='crew',
                   long_note="Not working time: the exact times come from the event's parts, once it has some.")
    called = min((row.call_time for row in rows if row.call_time), default=None)
    timed = [entry for entry in found if not entry.all_day]
    first = next((entry for entry in timed if entry.end > called), None) if called else None
    if first is not None:
        first.start = called
        first.notes.insert(0, 'Call time: %s.' % date_format(timezone.localtime(called), 'D M j, g:i A'))
    elif timed and not any(row.is_chief for row in rows):
        timed[0].notes.insert(0, 'Ask your crew chief when to arrive.')
    return sorted(found, key=lambda entry: (entry.day, entry.all_day is False))


def followed(person, event):
    """The calendar entries of someone who asked for the event in their calendar (``CalendarFollow``): the event and the
    parts shown on calendars, not crew-only ones such as prep sessions, under the same rules, with no call time."""
    parts = [part for part in event.occurrences.select_related('location') if part.display_on_cal]
    return sorted(_built(person, event, event.event_name, parts, whole=True, kind='follow',
                         long_note="The event runs from the first of these days to the last."),
                  key=lambda entry: (entry.day, entry.all_day is False))


def _built(person, event, title, parts, whole, kind, long_note):
    """The entries from these parts, and from the event's own window when ``whole``, before any call time."""
    rules = EventRules.load()
    parts = sorted(parts, key=lambda part: part.start)
    pieces = [_piece(part.name, part.start, part.end, part.location or event.location, part) for part in parts]
    found = []
    if whole:
        window = _piece('The event', event.datetime_start, event.datetime_end, event.location)
        if event.time_unknown:
            found.append(Entry(event, person, title, timezone.localdate(event.datetime_start),
                               timezone.localdate(event.datetime_end), [window], all_day=True,
                               notes=["The times aren't set yet."]))
        elif window.end - window.start >= rules.invite_long_hours * HOUR \
                and not any(window.start <= part.start < window.end for part in parts):
            first, last = timezone.localdate(window.start), timezone.localdate(window.end)
            for day in dict.fromkeys((first, last)):
                found.append(Entry(event, person, title, day, day, [window], all_day=True, free=True,
                                   notes=[long_note]))
        else:
            pieces.append(window)
    found += _merged(event, person, title, sorted(pieces, key=lambda p: p.start), rules.invite_merge_hours * HOUR)
    on_day = defaultdict(int)
    for entry in sorted(found, key=lambda entry: (entry.day, not entry.all_day)):
        entry.kind = kind
        on_day[entry.day] += 1
        entry.nth = on_day[entry.day]
    return found


def _piece(name, start, end, place, part=None):
    """A piece whose end isn't after its start gets an hour, and says the end isn't known."""
    if end <= start:
        return Piece(name, start, start + HOUR, place, part, end_unknown=True)
    return Piece(name, start, end, place, part)


def _merged(event, person, title, pieces, gap):
    """Pieces in order of start, joined into one entry while each starts less than ``gap`` after the last ended."""
    found = []
    for piece in pieces:
        if found and piece.start - found[-1].end < gap:
            found[-1].end = max(found[-1].end, piece.end)
            found[-1].pieces.append(piece)
        else:
            found.append(Entry(event, person, title, piece.start, piece.end, [piece]))
        if piece.end_unknown:
            found[-1].notes.append("The end time of %s isn't known." % piece.name.lower()
                                   if piece.part else "The end time isn't known.")
    return found


# --- Keeping calendars right ----------------------------------------------------------------------------------------

@dataclass
class Sent:
    """An entry as it was sent (a ``CrewInvite``), with what a cancellation of it needs."""
    record: CrewInvite
    sequence: int

    def cal_name(self):
        return self.record.summary

    def cal_start(self):
        return timezone.localdate(self.record.start) if self.record.all_day else self.record.start

    def cal_end(self):
        return timezone.localdate(self.record.end) if self.record.all_day else self.record.end

    def cal_location(self):
        return ''

    def cal_desc(self):
        return ''

    def cal_link(self):
        return self.record.event.cal_link() if self.record.event else get_host()

    def cal_guid(self):
        return self.record.uid


def wanted(now):
    """``{uid: entry}`` for every entry that should be in someone's calendar now."""
    rows = Position.objects.filter(still_here('person__'), event__state=State.CONFIRMED, event__kind__needs_crew=True) \
        .exclude(event__kind__purpose=EventKind.Purpose.TEST).exclude(person__email='') \
        .exclude(person__preferences__crew_invites=False) \
        .filter(Q(event__datetime_end__gte=now) | Q(event__occurrences__end__gte=now)).distinct() \
        .select_related('person', 'event__location', 'event__lnl_contact').prefetch_related('occurrences__location')
    theirs = defaultdict(list)
    for row in rows:
        theirs[row.person, row.event].append(row)
    # shortcut: works out every upcoming crew's entries each run, a few queries an event; fine for a club's few dozen
    # upcoming events, keep a list of changed events if it ever runs slow.
    found = [entry for (person, event), held in theirs.items() for entry in entries(person, event, held)]
    follows = CalendarFollow.objects.filter(still_here('person__'), event__state=State.CONFIRMED) \
        .exclude(event__kind__purpose=EventKind.Purpose.TEST).exclude(person__email='') \
        .filter(Q(event__datetime_end__gte=now) | Q(event__occurrences__end__gte=now)).distinct() \
        .select_related('person', 'event__location', 'event__lnl_contact')
    for follow in follows:
        # Their crew entries cover it; a follow comes back if they leave the crew. Seeing it is asked each time.
        if (follow.person, follow.event) not in theirs and can_view(follow.person, follow.event):
            found += followed(follow.person, follow.event)
    return {entry.cal_guid(): entry for entry in found if entry.until >= now}


def send(now=None):
    """Email what changed in everyone's calendar entries, and record it. Returns how many entries changed."""
    now = now or timezone.now()
    want = wanted(now)
    quiet = not CrewInvite.objects.exists()
    records = {record.uid: record for record in CrewInvite.objects.filter(Q(end__gte=now) | Q(uid__in=want))
               .select_related('person', 'event')}
    work = [(entry, records.get(uid)) for uid, entry in want.items()
            if uid not in records or records[uid].canceled or records[uid].sent != entry.digest()]
    work += [(None, record) for uid, record in records.items() if uid not in want and not record.canceled]
    return each(work, lambda item: _change(*item, quiet=quiet))


def _change(entry, record, quiet=False):
    """Send one entry, an update of it or its cancellation, then record it, so a failed email is tried again next
    run."""
    if entry is None:
        if not quiet and record.person.email:  # an address taken off since can't be told, but the record still closes
            _email(record.person, Sent(record, record.sequence + 1), 'Canceled', cancel=True)
        record.sequence += 1
        record.canceled = True
        record.save()
        return True
    entry.sequence = 0 if record is None else record.sequence + 1
    if not quiet:
        _email(entry.person, entry, 'Calendar' if record is None or record.canceled else 'Changed')
    CrewInvite.objects.update_or_create(uid=entry.cal_guid(), defaults={
        'person': entry.person, 'event': entry.event, 'sequence': entry.sequence, 'summary': entry.title[:255],
        'start': entry.begins, 'end': entry.until, 'all_day': entry.all_day, 'sent': entry.digest(),
        'canceled': False})
    return True


def _email(person, item, word, cancel=False):
    """One entry, or its cancellation, in its own email from the no-reply address."""
    from emails.generators import DefaultLNLEmailGenerator
    from events.cal import EventAttendee, generate_ics
    from meetings.notices import calendar_part

    method = 'CANCEL' if cancel else 'REQUEST'
    ics = generate_ics([item], [EventAttendee(item, person)], request=not cancel, cancel=cancel)
    if item.cal_guid().startswith('follow-'):
        body = ("Here is the %scalendar entry for %s, which you added to your calendar. To take it out, press Remove "
                "from my calendar on its page: %s" % ('canceled ' if cancel else '', item.cal_name(), item.cal_link()))
    else:
        body = ("Here is the %scalendar entry for %s, which you're on the crew of. To stop these, untick Events I'm on "
                "the crew of in your preferences at %s%s" % ('canceled ' if cancel else '', item.cal_name(), get_host(),
                                                          reverse('accounts:preferences')))
    DefaultLNLEmailGenerator('%s: %s' % (word, item.cal_name()), to_emails=[person.email],
                             from_email=settings.EMAIL_FROM_NOREPLY, body=body,
                             attachments=[calendar_part(ics, method, 'invite.ics')]).send()
