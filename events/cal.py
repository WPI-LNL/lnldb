"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **The feed** (``EventFeed``, ``/list/feed.ics``), the one ``.ics`` address people subscribe to in a calendar app, as
  on production: LNL's events and meetings (``entries.for_feed``), with no sign-in, cached for 15 minutes. The Calendar
  page offers it.
- **JSON** the calendars draw: ``EverythingCalJsonView`` for the Calendar page's members' calendar, and a public one
  with no login. Each entry says which of ``KINDS`` it is, and ``?show=`` picks the kinds a calendar sends (``offered``
  and ``shown``). The calendar script asks for every kind once a month and does the showing and hiding itself, so each
  event and part also says its ``stage`` (``STAGES``, the colors in the Events menu), its side of the partition, and
  on the members' calendar whether it needs a crew chief.
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by the email to someone put
  on a crew, meeting invites and notices, and the calendar file of one event or meeting.

What goes on each is decided in ``events/entries.py``. Anything that goes on a calendar has the ``cal_*`` methods
(``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``) and ``cal_kind``.
"""
import datetime
import json
from collections import namedtuple
from email.utils import parseaddr
from urllib.parse import urlsplit

import icalendar

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.template.defaultfilters import slugify
from django.urls.base import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.generic.base import View
from django.views.decorators.cache import cache_page
from django_ical.views import ICalFeed

from events import entries, terms
from events.lists import needs_chief
from events.models import BaseEvent, CalendarNote, EventGroup, EventOccurrence, get_host
from events.states import LOCKED, NOT_OFF, UNDECIDED as UNDECIDED_STATES, State
from events.visibility import Visibility, public
from helpers.mixins import LoginRequiredMixin

JSON = 'application/json'

#: What can be on the site's calendars (each entry's ``cal_kind``), in the order a calendar's Show filter lists them,
#: with its words. Academic dates are WPI's terms and breaks and the calendar notes officers type (a reading day, a
#: holiday): to a reader they are one thing.
KINDS = {'event': 'Events', 'part': 'Occurrences', 'meeting': 'Meetings', 'hours': 'Office hours',
         'academic': 'Academic dates'}
#: Where an event stands, as the calendar colors it, with the words of its tick box in the Events menu, which is also
#: the key to the colors. Each event and part in the feeds says its stage (``stage_of``).
STAGES = {'approval': 'Not confirmed yet', 'confirmed': 'Confirmed', 'review': 'Waiting for billing review',
          'done': 'Billed, paid or closed', 'off': 'Canceled', 'other': "Not LNL's"}
#: The stages a public event can be at, for the public calendar's key: public events are never called off, closed or
#: billed, and drop off once they end (``PublicFacingCalJsonView``), so only these three colors can show there.
PUBLIC_STAGES = ('approval', 'confirmed', 'other')
#: The stage still being decided. Those events are officers only until confirmed, so its box is offered to exec alone
#: (ticked at first, since deciding them is their job), and ticking it is what has the members' calendar send them
#: (``entries.for_exec``).
UNDECIDED = 'approval'
#: Only the events that still need a crew chief (``lists.needs_chief``), on the members' calendar.
NEEDS_CHIEF = 'needs-chief'
#: Each calendar's choices, and the ones it shows until the reader changes them: the Calendar page's members' calendar,
#: and the public calendar, which keeps to what is public and has no stages to choose.
CALENDARS = {
    'everything': (tuple(KINDS) + tuple(STAGES) + (NEEDS_CHIEF,),
                   {'event', 'part', 'meeting', 'academic'} | set(STAGES)),
    'public': (('event', 'part', 'meeting', 'academic'), {'event', 'part', 'meeting', 'academic'}),
}
#: The Meetings menu's box for the types with no public name (and archived ones).
OTHER_MEETINGS = 'meeting-other'
#: What an old link to an event list's calendar (``?status=``) ticks in the Events menu, for the lists that are a stage
#: or need a chief. The rest open the members' calendar as it starts.
LIST_TICKS = {'expected': (UNDECIDED,), 'requested': (UNDECIDED,), 'accepted': (UNDECIDED,), 'confirmed': ('confirmed',),
              'pending-review': ('review',), 'closed': ('done',), 'called-off': ('off',),
              'needs-chief': ('confirmed', NEEDS_CHIEF)}


def color_key(stages=tuple(STAGES)):
    """The key to a calendar's colors, ``(stage, words)``, for ``partials/_calendar_key.html``."""
    return [(stage, STAGES[stage]) for stage in stages]


def stage_of(event):
    """The ``STAGES`` key for an event's color on the calendars."""
    if event.not_ours:
        return 'other'
    if event.state in UNDECIDED_STATES:
        return UNDECIDED
    if event.cancelled:  # one canceled with its costs billed too, which is reviewed or closed
        return 'off'
    return {State.CONFIRMED: 'confirmed', State.HAPPENED: 'review'}.get(event.state, 'done')


def meeting_boxes(which):
    """The Meetings menu: ``(choice, words)`` for each meeting type with a public name (``meetings.terms.public_types``,
    General and Exec as seeded), then *Other* for the rest, on the public calendar only those on it. None when there
    would be one box or none, as a menu of one says nothing the chip doesn't."""
    from meetings.models import MeetingType
    from meetings.terms import public_types
    named = public_types().filter(public_calendar=True) if which == 'public' else public_types()
    boxes = [(meeting_key(kind.pk, {kind.pk}), kind.name) for kind in named]
    rest = MeetingType.objects.exclude(pk__in=[kind.pk for kind in named])
    if which == 'public':
        rest = rest.filter(public_calendar=True)
    if rest.exists():
        boxes.append((OTHER_MEETINGS, 'Other'))
    return boxes if len(boxes) > 1 else []


def meeting_key(type_id, named):
    """A meeting's box in the Meetings menu: its type's, if the type has one (``named``, the ids of those that do), or
    else *Other*."""
    return 'meeting-%d' % type_id if type_id in named else OTHER_MEETINGS


def offered(user, which):
    """A calendar's Show filter for one reader: ``(choice, words, on at first)`` for each kind, stage, meeting type and
    narrowing they may choose there. Every meeting type is on at first."""
    choices, first = CALENDARS[which]
    words = dict(KINDS, **STAGES, **{NEEDS_CHIEF: 'Only ones that need a chief'})
    found = []
    for choice in choices:
        if choice == 'meeting' and not (which == 'public' or user.has_perm('meetings.list_mtgs')):
            continue
        if choice == UNDECIDED and not user.has_perm('events.approve_event'):
            continue
        found.append((choice, words[choice], choice in first))
        if choice == 'meeting':
            found += [(key, name, True) for key, name in meeting_boxes(which)]
    return found


def shown(request, which, offer=None):
    """What a calendar's feed and its page take as chosen: those in ``?show=`` (none when it is empty), or else the
    calendar's first choice with the Calendar page's old ``?hours=1`` and ``?undecided=1``. Never one this reader isn't
    offered. The old word ``undecided`` in ``?show=`` is the stage still being decided."""
    offer = {choice: on for choice, _, on in (offered(request.user, which) if offer is None else offer)}
    if 'show' in request.GET:
        asked = set(request.GET['show'].split(','))
    else:
        asked = {choice for choice, on in offer.items() if on}
        asked |= {name for name, old in (('hours', 'hours'), (UNDECIDED, 'undecided')) if request.GET.get(old)}
    if 'undecided' in asked:
        asked.add(UNDECIDED)
    if 'meeting' in asked and not any(choice.startswith('meeting-') for choice in asked):
        # A link from before the Meetings menu: every type, as it showed then.
        asked |= {choice for choice in offer if choice.startswith('meeting-')}
    return asked & offer.keys()


def show_for_list(user, key):
    """The ``?show=`` an old link to one event list's calendar becomes: the members' calendar's first choice with that
    list's stage in place of the stages, or needing a chief. None for a list that isn't a stage."""
    if key not in LIST_TICKS:
        return None
    first = {choice for choice, _, on in offered(user, 'everything') if on and choice not in STAGES}
    return ','.join(sorted(first | set(LIST_TICKS[key])))


#: One tick box of a Show filter. ``place`` is where it goes: ``top`` a chip of its own, ``stage`` the Events menu's
#: colors, ``more`` the rest of the Events menu, ``meeting`` the Meetings menu, and ``split`` the Meetings chip when it
#: has that menu.
Chip = namedtuple('Chip', 'kind words ticked place')


def chips(request, which):
    """A calendar's Show filter as its page draws it (``partials/_calendar_show.html``): a ``Chip`` for each choice,
    ticked as the page's address asks, the same way the feed reads it. Events and the other kinds are chips; the stages,
    occurrences and *Only ones that need a chief* go in the Events chip's menu, and the meeting types in the Meetings
    chip's."""
    offer = offered(request.user, which)
    show = shown(request, which, offer)
    menu = any(kind.startswith('meeting-') for kind, _, _ in offer)
    return [Chip(kind, words, kind in show, 'stage' if kind in STAGES else 'more' if kind in ('part', NEEDS_CHIEF)
                 else 'meeting' if kind.startswith('meeting-') else 'split' if kind == 'meeting' and menu else 'top')
            for kind, words, _ in offer]


def described(item):
    """An entry's description with the link to its page at the end. Most calendars hide the URL field, so the feed and
    the invites both carry the link here (#602). A term, a break or a calendar note has no page, only the site's home
    address, and that is left out."""
    description, link = item.cal_desc() or '', item.cal_link()
    if link and link not in description and link.rstrip('/') != get_host().rstrip('/'):
        description = (description.rstrip() + "\n\n" if description.strip() else "") + link
    return description


class BaseFeed(ICalFeed):
    """A calendar feed of anything with the ``cal_*`` methods. Subclasses choose the items."""
    product_id = '-//' + settings.ALLOWED_HOSTS[0] + ' //LNLDB//EN'
    timezone = 'UTC'
    file_name = "event.ics"

    @method_decorator(cache_page(15 * 60))
    def __call__(self, *args, **kwargs):
        return super().__call__(*args, **kwargs)

    def item_title(self, item):
        return item.cal_name()

    def item_description(self, item):
        return described(item)

    def item_location(self, item):
        return item.cal_location()

    def item_guid(self, item):
        return item.cal_guid()

    def item_link(self, item):
        return item.cal_link()

    def item_start_datetime(self, item):
        return item.cal_start()

    def item_end_datetime(self, item):
        return item.cal_end()


class EventFeed(BaseFeed):
    """LNL's calendar feed (``entries.for_feed``)."""

    def items(self):
        return entries.for_feed()


class PublicFacingCalJsonView(View):
    """The public calendar: Public events that haven't ended and their parts shown on calendars, the meetings from today
    on of types on the public calendar, academic dates and public calendar notes. No login."""
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        return HttpResponse(json.dumps(public_fields(shown(request, 'public'), *asked_for(request))), content_type=JSON)


class EverythingCalJsonView(LoginRequiredMixin, View):
    """The Calendar page's calendar: the members' calendar, with the events still being decided too when exec ask for
    them (the ``approval`` stage), meetings and academic dates, and office hours if asked for. Every stage and both sides
    of the partition are sent, each event marked, and the calendar script keeps to the ticks and the side chosen."""
    http_method_names = ['get']

    def get(self, request):
        if not request.user.has_perm('events.view_events'):
            raise PermissionDenied
        return HttpResponse(json.dumps(everything_fields(request.user, shown(request, 'everything'), *asked_for(request))),
                            content_type=JSON)


def public_fields(show, first, last):
    """What the public calendar draws between two moments, of the kinds in ``show``."""
    events = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED))
    found = entries.with_occurrences(_between(events, first, last)) + terms.calendar_entries(first, last)
    if 'meeting' in show:
        # From today on, as its events drop off once they end.
        today = timezone.localdate()
        day, last_day = max(first and _day(first) or today, today), last and _day(last)
        found += entries.meetings(day, last_day, public=True)
    notes = CalendarNote.objects.filter(audience=Visibility.PUBLIC)
    return _fields(_only(found, show), public=True) + (_note_fields(notes, first, last) if 'academic' in show else [])


def everything_fields(user, show, first, last):
    """What the members' calendar draws for one reader between two moments, of the kinds in ``show``. The only stage it
    reads there is the one still being decided, which adds those events; the script hides the other stages itself."""
    day, last_day = first and _day(first), last and _day(last)
    found = (entries.for_exec if UNDECIDED in show else entries.for_members)(user, day, last_day)
    found = [entry for entry in found if last_day is None or _day(entry.cal_start()) <= last_day]
    if 'hours' in show:
        found += entries.hours(user, day, last_day)
    return _fields(_only(found, show), edit_notes=user.has_perm('events.change_calendarnote'), chiefs=True)


def _month(year, month, by):
    """A month as ``(year, month)``, moved by some months."""
    year, month = divmod(year * 12 + month - 1 + by, 12)
    return year, month + 1


def opening(request, which, offer=None):
    """The months a calendar's page comes with, so its first drawing waits for no second request: what the feed would
    answer for the month the page opens at (``?date=``, or today) and the month either side, which is all a month's grid
    touches. It is asked as the script asks, for every choice the reader is offered, and says so (``show``), so the
    script uses it only when that is what it would have asked for. Any other month it asks the feed for, as before.
    ``offer`` is the page's ``chips``, which hold those choices, so they aren't worked out a second time."""
    try:
        day = datetime.date.fromisoformat(request.GET.get('date', '')[:10])
    except ValueError:
        day = timezone.localdate()
    first, last, after = (_month(day.year, day.month, by) for by in (-1, 1, 2))
    show = sorted(chip[0] for chip in (offered(request.user, which) if offer is None else offer))
    between = [moment_from('%04d-%02d-01' % month) for month in (first, after)]
    found = everything_fields(request.user, set(show), *between) if which == 'everything' else \
        public_fields(set(show), *between)
    return {'first': '%04d-%02d' % first, 'last': '%04d-%02d' % last, 'show': show, 'entries': found}


def _only(found, show):
    """The entries of the kinds asked for."""
    return [entry for entry in found if entry.cal_kind in show]


def _cal_classes(event, films, plain=False):
    """The CSS classes that color a calendar event: its status, and the purple bar if its id is in ``films``. One LNL isn't
    doing isn't waiting for anything, whatever status it was left at. ``plain`` colors it as confirmed whatever it has
    become since, for the public calendar (``_event_fields``)."""
    status = 'other' if event.not_ours else 'confirmed' if plain else slugify(event.status)
    return 'cal-status-' + status + (' cal-projection' if event.pk in films else '')


def _iso(moment):
    """A time as the calendar script wants it, in local time with no zone. A plain date stays a date."""
    return timezone.make_naive(moment).isoformat() if isinstance(moment, datetime.datetime) else moment.isoformat()


def _day(moment):
    return timezone.localtime(moment).date() if isinstance(moment, datetime.datetime) else moment


#: What the entries say about their events, asked for all of them at once: the ids of the films and of those that need a
#: crew chief, how many parts each shows, and the names of their groups by id.
About = namedtuple('About', 'films wanting parts groups')


def _fields(found, public=False, edit_notes=False, chiefs=False):
    """What the calendar script draws, for anything with the ``cal_*`` methods. ``public`` is for the public calendar,
    which leaves out group names, and where a meeting links nowhere, as its page is for members. With ``edit_notes``,
    clicking a calendar note opens its edit page. With ``chiefs``, an event that needs a crew chief and wasn't called off, and its parts, say
    ``needsChief``. Words are plain text: the script writes them as text, never as HTML.

    Each entry says its ``kind`` and has its ``cal-kind-*`` class."""
    # Each event came from entries.with_occurrences, with its kind and how many parts it shows, so only who needs a
    # chief and the groups' names are asked for here
    events = {event.pk: event for event in (entry if isinstance(entry, BaseEvent) else entry.event for entry in found
                                            if isinstance(entry, (BaseEvent, EventOccurrence)))}
    in_groups = set() if public else {event.group_id for event in events.values() if event.group_id}
    about = About(
        films={pk for pk, event in events.items() if event.is_film},
        wanting=set(needs_chief(BaseEvent.objects.filter(NOT_OFF, pk__in=list(events))).values_list('pk', flat=True))
        if chiefs and events else set(),
        parts={pk: event.parts_shown for pk, event in events.items() if event.parts_shown},
        groups=dict(EventGroup.objects.filter(pk__in=in_groups).values_list('pk', 'name')) if in_groups else {})
    named = set()
    if any(entry.cal_kind == 'meeting' for entry in found):
        from meetings.terms import public_types
        named = set(public_types().values_list('pk', flat=True))
    out = []
    for entry in found:
        if isinstance(entry, (BaseEvent, EventOccurrence)):
            out.append(_event_fields(entry, about, public))
        elif isinstance(entry, CalendarNote):
            url = reverse('events:calendar-note', args=[entry.pk]) if edit_notes else ''
            out.append(_drawn(entry, entry.cal_name(), url, classes=' cal-note'))
        elif entry.cal_kind == 'meeting':
            out.append(_meeting_fields(entry, named, public))
        else:
            out.append(_drawn(entry, entry.cal_name(), _path(entry)))
    return out


def _path(entry):
    return urlsplit(entry.cal_link() or '').path


def _drawn(entry, title, url, description=None, classes='', all_day=False):
    """What every entry says. One whose start is a plain date is all day anyway."""
    start = entry.cal_start()
    return {
        'id': entry.cal_guid(), 'title': title,
        'description': (entry.cal_desc() or '') if description is None else description, 'url': url,
        'className': 'cal-kind-' + entry.cal_kind + classes,
        'allDay': all_day or not isinstance(start, datetime.datetime),
        'start': _iso(start), 'end': _iso(entry.cal_end()), 'kind': entry.cal_kind}


def _event_fields(entry, about, public=False):
    """An event, or one part of one. They share ``together``, their group's when the event is in one, so the calendar can
    mark them as one. A part carries its own name and its event's, an event how many parts it shows, and the tooltip
    starts with what each goes with.

    For the partition switch a film and its parts say ``projection`` (``projection_filter``'s Projection side; every
    other event is Event Production's). Each says its ``stage``, which the Events menu ticks: on the ``public``
    calendar one of ``PUBLIC_STAGES``, and its color with it."""
    is_part = isinstance(entry, EventOccurrence)
    event = entry.event if is_part else entry
    count, group = about.parts.get(event.pk, 0), about.groups.get(event.group_id)
    description = entry.cal_desc() or ''
    if is_part:
        goes_with = [_occurrence_of(event.event_name, count)]
    else:
        description = '%s (%s). %s' % (event.location.name, event.location.building.shortname, description)
        goes_with = [_occurrences(count)] if count else []
    if event.group_id in about.groups:
        goes_with.append('In %s' % group)
    if goes_with:
        description = ' · '.join(goes_with) + '\n' + description
    stage = stage_of(event)
    # Where an event is with its review and its bill is for members: to a visitor it stays confirmed
    plain = public and stage not in PUBLIC_STAGES
    fields = _drawn(entry, entry.cal_name(), reverse('events:detail', args=[event.pk]), description,
                    ' ' + _cal_classes(event, about.films, plain), all_day=not is_part and event.time_unknown)
    fields['together'] = 'group-%d' % event.group_id if event.group_id else 'event-%d' % event.pk
    fields['stage'] = 'confirmed' if plain else stage
    if event.pk in about.wanting:
        fields['needsChief'] = True
    if event.pk in about.films:
        fields['projection'] = True
    if event.group_id in about.groups:
        fields['groupName'] = group
    if is_part:
        fields.update(partName=entry.name, eventName=event.event_name)
    elif count:
        fields['parts'] = count
    return fields


def _meeting_fields(entry, named, public):
    """A meeting, named by its type. ``meetingType`` is its box in the Meetings menu."""
    kind = entry.meeting_type.name
    fields = _drawn(entry, kind if 'meeting' in kind.lower() else '%s meeting' % kind, '' if public else _path(entry))
    fields['meetingType'] = meeting_key(entry.meeting_type_id, named)
    return fields


def _occurrences(count):
    return '%d occurrence%s' % (count, '' if count == 1 else 's')


def _occurrence_of(name, count):
    return 'One of %d occurrences of %s' % (count, name) if count > 1 else 'Occurrence of %s' % name


def _note_fields(notes, first, last):
    """Calendar JSON for the public calendar's notes: all-day academic dates, in the range the calendar asked for."""
    if first:
        notes = notes.filter(end__gte=_day(first))
    if last:
        notes = notes.filter(start__lte=_day(last))
    return [{"id": note.cal_guid(), "title": note.cal_name(), "allDay": True,
             "className": "cal-kind-academic cal-note", "start": note.cal_start().isoformat(),
             "end": note.cal_end().isoformat(), "description": "", "kind": note.cal_kind} for note in notes]


def _between(events, first, last):
    """The events in the range the calendar asked for, and those with a part shown in it. It starts 30 days early so
    events already under way show."""
    on, parts = Q(), EventOccurrence.objects.filter(display_on_cal=True)
    if first:
        early = datetime.timedelta(days=30 if last else 0)
        on &= Q(datetime_start__gte=first - early)
        parts = parts.filter(end__gte=first)
    if last:
        on &= Q(datetime_start__lte=last)
        parts = parts.filter(start__lte=last)
    return events.filter(on | Q(pk__in=parts.values('event'))) if on else events


def asked_for(request):
    """The first and last moment a calendar asks for (``start`` and ``end``), each None if it is missing or makes no
    sense."""
    return [moment_from(request.GET.get(name)) for name in ('start', 'end')]


def moment_from(text):
    """A calendar's start or end as a time: seconds or milliseconds since 1970, or an ISO date. None for anything else."""
    try:
        if text and text.lstrip('-').replace('.', '', 1).isdigit():
            seconds = float(text) / (1000 if len(text) == 13 else 1)
            return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
        moment = datetime.datetime.fromisoformat(text) if text else None
        if moment and not 1900 <= moment.year <= 9000:
            return None  # no calendar goes there, and the sums on a range would run off the end of the dates
        return timezone.make_aware(moment) if moment and timezone.is_naive(moment) else moment
    except (ValueError, OverflowError, OSError):
        return None


class EventAttendee:
    """
    Used when generating an iCalendar event. The 'attendee' field should be an instance of the default User class.
    Set 'required' to False to list the attendee as an optional participant.
    """
    def __init__(self, event, attendee, required=True):
        self.event = event
        self.attendee = attendee
        self.required = required

    @property
    def email(self):
        """ Email address of the user """
        return self.attendee.email

    @property
    def cn(self):
        """ Common name of the user """
        return self.attendee.name

    @property
    def role(self):
        """ iCalendar ROLE parameter """
        return "REQ-PARTICIPANT" if self.required else "OPT-PARTICIPANT"


def _in_utc(when):
    """A time in UTC, as one read from the database is. One still in memory from a form has local time, and the file would
    name a time zone it doesn't describe. A date, for an all-day entry, stays as it is."""
    return when.astimezone(datetime.timezone.utc) if isinstance(when, datetime.datetime) else when


#: Where the ``SEQUENCE`` of an item that keeps none counts from.
SEQUENCE_FROM = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)


def generate_ics(events, attendees, request=False, cancel=False):
    """
    An iCalendar file (.ics), as bytes, for a calendar invite.

    Each event must have cal_name(), cal_desc(), cal_guid(), cal_start(), cal_end(), cal_location() and cal_link(), as
    ``BaseEvent``, ``Meeting`` and a crew member's ``invites.Entry`` do. One with ``free`` set shows as free time.
    ``attendees`` are ``EventAttendee`` objects. ``request`` asks each attendee to accept (replies aren't sent back),
    and ``cancel`` cancels the events.

    An invite or a cancellation carries what WPI's Outlook needs to change an entry it already has, as a test send
    showed (``docs/plans/crew-invites.md``): the no-reply address as the organizer, and a ``SEQUENCE`` higher than the
    last one sent: the item's own ``sequence`` if it keeps one, otherwise the minutes since 2020, which only grow.
    """
    if not attendees:
        attendees = []

    cal = icalendar.Calendar()
    cal['method'] = 'CANCEL' if cancel else 'REQUEST' if request else 'PUBLISH'
    asks = request or cancel
    clock = int((timezone.now() - SEQUENCE_FROM).total_seconds() // 60)
    cal['prodid'] = '-//WPI Lens and Lights//LNLDB//EN'
    cal['version'] = '2.0'

    for event in events:
        vevent = icalendar.Event()
        vevent['summary'] = event.cal_name()
        vevent['description'] = described(event)
        vevent['uid'] = event.cal_guid()
        vevent.add('dtstart', _in_utc(event.cal_start()))
        vevent.add('dtend', _in_utc(event.cal_end()))
        vevent.add('dtstamp', timezone.now())
        if asks:
            vevent.add('sequence', getattr(event, 'sequence', clock))
            vevent.add('organizer', 'mailto:%s' % parseaddr(settings.EMAIL_FROM_NOREPLY)[1],
                       parameters={'CN': 'WPI Lens and Lights'})
        vevent['location'] = event.cal_location()
        if getattr(event, 'free', False):
            vevent['transp'] = 'TRANSPARENT'
        if cancel:
            vevent['status'] = "CANCELLED"
        else:
            vevent['url'] = event.cal_link()
        for attendee in attendees:
            if attendee.event == event:
                vevent.add(
                    'attendee', 'MAILTO:%s' % attendee.email,
                    parameters={'RSVP': 'FALSE', 'CN': attendee.cn, 'ROLE': attendee.role}
                )
        cal.add_component(vevent)

    return cal.to_ical()
