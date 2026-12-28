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
"""
import datetime
from dataclasses import dataclass, field

from django.utils import timezone
from django.utils.formats import date_format

from events.models import EventRules, Position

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
        """One a calendar keeps per person, event and day, so a later invite for the same day replaces it."""
        return 'crew-%d-%d-%s@lnldb' % (self.event.pk, self.person.pk, self.day.strftime('%Y%m%d'))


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
    rules = EventRules.load()
    jobs = ', '.join(dict.fromkeys(row.job for row in rows))
    title = '%s: %s' % (jobs, event.event_name)
    tied = {part.pk: part for row in rows for part in row.occurrences.all()}
    parts = sorted(tied.values() if tied else event.occurrences.select_related('location'), key=lambda p: p.start)
    pieces = [_piece(part.name, part.start, part.end, part.location or event.location, part) for part in parts]
    found = []
    if not tied:
        window = _piece('The event', event.datetime_start, event.datetime_end, event.location)
        if event.time_unknown:
            found.append(Entry(event, person, title, timezone.localdate(event.datetime_start),
                               timezone.localdate(event.datetime_end), [window], all_day=True,
                               notes=["The times aren't set yet."]))
        elif window.end - window.start >= rules.invite_long_hours * HOUR \
                and not any(window.start <= part.start < window.end for part in parts):
            note = "Not working time: the exact times come from the event's parts, once it has some."
            first, last = timezone.localdate(window.start), timezone.localdate(window.end)
            for day in dict.fromkeys((first, last)):
                found.append(Entry(event, person, title, day, day, [window], all_day=True, free=True, notes=[note]))
        else:
            pieces.append(window)
    found += _merged(event, person, title, sorted(pieces, key=lambda p: p.start), rules.invite_merge_hours * HOUR)
    called = min((row.call_time for row in rows if row.call_time), default=None)
    timed = [entry for entry in found if not entry.all_day]
    first = next((entry for entry in timed if entry.end > called), None) if called else None
    if first is not None:
        first.start = called
        first.notes.insert(0, 'Call time: %s.' % date_format(timezone.localtime(called), 'D M j, g:i A'))
    elif timed and not any(row.is_chief for row in rows):
        timed[0].notes.insert(0, 'Ask your crew chief when to arrive.')
    return sorted(found, key=lambda entry: (entry.day, entry.all_day is False))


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
