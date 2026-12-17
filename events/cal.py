"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app). The public ones are ``EventFeed`` and
  ``LightEventFeed`` (no occurrences); ``FullEventFeed`` is an old address that gives the same as ``EventFeed``.
  ``PersonalFeed`` is each person's own address for their calls, the members' calendar or exec's. A calendar app can't
  sign in, so its address has a key only they have, and what it gives follows their permissions at the time. All are
  cached for 15 minutes.
- **JSON** the calendars draw: ``EverythingCalJsonView`` for the Calendar page's members' calendar, and a public one
  with no login. Each entry says which of ``KINDS`` it is, and ``?show=`` picks the kinds a calendar sends (``offered``
  and ``shown``). The calendar script asks for every kind once a month and does the showing and hiding itself, so each
  event and part also says its ``stage`` (``STAGES``, the colours in the Events menu), its side of the partition, and
  on the members' calendar whether it needs a crew chief.
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by crew chief emails and
  meeting invites.

What goes on each is decided in ``events/entries.py``. Anything that goes on a calendar has the ``cal_*`` methods
(``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``) and ``cal_kind``.
"""
import json
from collections import namedtuple
from urllib.parse import urlsplit

import icalendar

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.template.defaultfilters import slugify
from django.urls.base import reverse
from django.utils import timezone
import datetime
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.generic.base import View
from django.views.decorators.cache import cache_page
from django_ical.views import ICalFeed


from accounts.models import UserPreferences
from events import entries, terms
from events.lists import needs_chief
from events.models import BaseEvent, CalendarNote, EventGroup, EventOccurrence, events_with_projection, projection_only_events
from events.states import LOCKED, OFF, UNDECIDED as UNDECIDED_STATES, State
from events.visibility import Visibility, public
from helpers.mixins import LoginRequiredMixin

JSON = 'application/json'

#: What can be on the site's calendars (each entry's ``cal_kind``), in the order a calendar's Show filter lists them,
#: with its words. Academic dates are WPI's terms and breaks and the calendar notes officers type (a reading day, a
#: holiday): to a reader they are one thing.
KINDS = {'event': 'Events', 'part': 'Occurrences', 'meeting': 'Meetings', 'hours': 'Office hours',
         'academic': 'Academic dates'}
#: Where an event stands, as the calendar colours it, with the words of its tick box in the Events menu, which is also
#: the key to the colours. Each event and part in the feeds says its stage (``stage_of``).
STAGES = {'approval': 'Not confirmed yet', 'confirmed': 'Confirmed', 'review': 'Waiting for billing review',
          'done': 'Billed, paid or closed', 'off': 'Cancelled or declined', 'other': "Not LNL's"}
#: The stages a public event can be at, for the public calendar's key: public events are never called off, closed or
#: billed, and drop off once they end (``PublicFacingCalJsonView``), so only these three colours can show there.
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


def colour_key(stages=tuple(STAGES)):
    """The key to a calendar's colours, ``(stage, words)``, for ``partials/_calendar_key.html``."""
    return [(stage, STAGES[stage]) for stage in stages]


def stage_of(event):
    """The ``STAGES`` key for an event's colour on the calendars."""
    if event.not_ours:
        return 'other'
    if event.state in UNDECIDED_STATES:
        return UNDECIDED
    if event.state in OFF:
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


def shown(request, which):
    """What a calendar's feed and its page take as chosen: those in ``?show=`` (none when it is empty), or else the
    calendar's first choice with the Calendar page's old ``?hours=1`` and ``?undecided=1``. Never one this reader isn't
    offered. The old word ``undecided`` in ``?show=`` is the stage still being decided."""
    offer = {choice: on for choice, _, on in offered(request.user, which)}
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
#: colours, ``more`` the rest of the Events menu, ``meeting`` the Meetings menu, and ``split`` the Meetings chip when it
#: has that menu.
Chip = namedtuple('Chip', 'kind words ticked place')


def chips(request, which):
    """A calendar's Show filter as its page draws it (``partials/_calendar_show.html``): a ``Chip`` for each choice,
    ticked as the page's address asks, the same way the feed reads it. Events and the other kinds are chips; the stages,
    occurrences and *Only ones that need a chief* go in the Events chip's menu, and the meeting types in the Meetings
    chip's."""
    show = shown(request, which)
    offer = offered(request.user, which)
    menu = any(kind.startswith('meeting-') for kind, _, _ in offer)
    return [Chip(kind, words, kind in show, 'stage' if kind in STAGES else 'more' if kind in ('part', NEEDS_CHIEF)
                 else 'meeting' if kind.startswith('meeting-') else 'split' if kind == 'meeting' and menu else 'top')
            for kind, words, _ in offer]


class BaseFeed(ICalFeed):
    """A calendar feed of anything with the ``cal_*`` methods. Subclasses choose the items."""
    product_id = '-//' + settings.ALLOWED_HOSTS[0] + ' //LNLDB//EN'
    timezone = 'UTC'
    file_name = "event.ics"

    @method_decorator(cache_page(15 * 60))
    def __call__(self, *args, **kwargs):
        return super(BaseFeed, self).__call__(*args, **kwargs)

    def item_title(self, item):
        return item.cal_name()

    def item_description(self, item):
        if item.cal_desc():
            return item.cal_desc()
        else:
            return ""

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
    """What anyone may see (``entries.for_everyone``)."""
    occurrences = True

    def items(self):
        return entries.for_everyone(self.occurrences)


class FullEventFeed(EventFeed):
    """An old address people are still subscribed to. It used to carry events nobody had approved yet, without asking
    who was reading; those are for officers only now, and officers see them on the site's calendars."""


class LightEventFeed(EventFeed):
    """The same without occurrences."""
    occurrences = False


class PersonalFeed(BaseFeed):
    """One person's own feed: ``calls``, ``members``, ``exec`` or ``hours``. A wrong key looks like an address that isn't there."""
    WHICH = {'calls': entries.my_calls, 'members': entries.for_members, 'exec': entries.for_exec,
             'hours': entries.hours}

    def get_object(self, request, user_id, key, which):
        prefs = UserPreferences.objects.filter(user=user_id, user__is_active=True).select_related('user').first()
        if prefs is None or not prefs.calendar_key or not constant_time_compare(key, prefs.calendar_key):
            raise Http404
        return prefs.user, which

    def items(self, found):
        user, which = found
        return self.WHICH[which](user)


class PublicFacingCalJsonView(View):
    """The public calendar: Public events that haven't ended and their parts shown on calendars, the meetings from today
    on of types on the public calendar, academic dates and public calendar notes. No login."""
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        show = shown(request, 'public')
        events = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED))
        first, last = asked_for(request)
        found = entries.with_occurrences(_between(events, first, last)) + terms.calendar_entries(first, last)
        if 'meeting' in show:
            # From today on, as its events drop off once they end.
            today = timezone.localdate()
            day, last_day = max(first and _day(first) or today, today), last and _day(last)
            found += entries.meetings(day, last_day, public=True)
        notes = CalendarNote.objects.filter(audience=Visibility.PUBLIC)
        return HttpResponse(json.dumps(
            _fields(_only(found, show), public=True) + (_note_fields(notes, first, last) if 'academic' in show else [])),
            content_type=JSON)


class EverythingCalJsonView(LoginRequiredMixin, View):
    """The Calendar page's calendar: the members' calendar, with the events still being decided too when exec ask for
    them (the ``approval`` stage), meetings and academic dates, and office hours if asked for. Every stage and both sides
    of the partition are sent, each event marked, and the calendar script keeps to the ticks and the side chosen."""
    http_method_names = ['get']

    def get(self, request):
        if not request.user.has_perm('events.view_events'):
            raise PermissionDenied
        show = shown(request, 'everything')
        first, last = asked_for(request)
        day, last_day = first and _day(first), last and _day(last)
        found = (entries.for_exec if UNDECIDED in show else entries.for_members)(request.user, day, last_day)
        found = [entry for entry in found if last_day is None or _day(entry.cal_start()) <= last_day]
        if 'hours' in show:
            found += entries.hours(request.user, day, last_day)
        return HttpResponse(json.dumps(_fields(_only(found, show), edit_notes=request.user.has_perm('events.change_calendarnote'),
                                               chiefs=True)), content_type=JSON)


def _only(found, show):
    """The entries of the kinds asked for."""
    return [entry for entry in found if entry.cal_kind in show]


def _cal_classes(event, films):
    """The CSS classes that colour a calendar event: its status, and the purple bar if its id is in ``films``. One LNL isn't
    doing isn't waiting for anything, whatever status it was left at."""
    return 'cal-status-' + ('other' if event.not_ours else slugify(event.status)) + (' cal-projection' if event.pk in films else '')


def _iso(moment):
    """A time as the calendar script wants it, in local time with no zone. A plain date stays a date."""
    return timezone.make_naive(moment).isoformat() if isinstance(moment, datetime.datetime) else moment.isoformat()


def _day(moment):
    return timezone.localtime(moment).date() if isinstance(moment, datetime.datetime) else moment


def _fields(found, public=False, edit_notes=False, chiefs=False):
    """What the calendar script draws, for anything with the ``cal_*`` methods. ``public`` is for the public calendar,
    which leaves out group names. Words are plain text: the script writes them as text, never as HTML. With ``edit_notes``, clicking a calendar note opens its edit page. With ``chiefs``,
    an event that needs a crew chief, and its parts, say ``needsChief``.

    Each entry says its ``kind`` and has its ``cal-kind-*`` class. An event and its parts share ``together``, their
    group's when the event is in one, so the calendar can mark them as one. A part carries its own name and its event's,
    an event how many parts it shows, and the tooltip starts with what each goes with. A meeting is named by its type.

    For the partition switch an event and its parts say ``projection``: ``only`` for nothing but projection, ``also``
    beside other services, left out for none (``projection_filter``'s two sides). Each says its
    ``stage``, which the Events menu ticks, and a meeting its ``meetingType``, its box in the Meetings menu. On the public
    calendar a meeting links nowhere, as its page is for members."""
    ids = [entry.pk if isinstance(entry, BaseEvent) else entry.event_id for entry in found
           if isinstance(entry, (BaseEvent, EventOccurrence))]
    films = events_with_projection(ids)
    alone = projection_only_events(films)
    parts = dict(EventOccurrence.objects.filter(event__in=ids, display_on_cal=True).order_by()
                 .values_list('event').annotate(Count('pk')))
    groups = {} if public else dict(EventGroup.objects.filter(events__in=ids).values_list('pk', 'name').distinct())
    wanting = set(needs_chief(BaseEvent.objects.filter(pk__in=ids)).values_list('pk', flat=True)) if chiefs and ids else set()
    named = None
    out = []
    for entry in found:
        event = entry.event if isinstance(entry, EventOccurrence) else entry
        is_event, description = isinstance(event, BaseEvent), entry.cal_desc() or ''
        if entry is event and is_event:
            description = '%s (%s). %s' % (event.location.name, event.location.building.shortname, description)
        if is_event:
            url = reverse('events:detail', args=[event.pk])
        elif isinstance(entry, CalendarNote):
            url = reverse('events:calendar-note', args=[entry.pk]) if edit_notes else ''
        else:
            url = urlsplit(entry.cal_link() or '').path
        title, classes = entry.cal_name(), 'cal-kind-' + entry.cal_kind
        if is_event:
            classes += ' ' + _cal_classes(event, films)
            together = [_occurrence_of(event.event_name, parts.get(event.pk, 0)) if entry is not event
                        else _occurrences(parts[event.pk]) if parts.get(event.pk) else '',
                        'In %s' % groups[event.group_id] if event.group_id in groups else '']
            if any(together):
                description = ' · '.join(line for line in together if line) + '\n' + description
        elif isinstance(entry, CalendarNote):
            classes += ' cal-note'
        elif entry.cal_kind == 'meeting':
            kind = entry.meeting_type.name
            title = kind if 'meeting' in kind.lower() else '%s meeting' % kind
            if public:
                url = ''
        out.append({
            'id': entry.cal_guid(), 'title': title, 'description': description, 'url': url,
            'className': classes,
            'allDay': entry is event and is_event and event.time_unknown or not isinstance(
                entry.cal_start(), datetime.datetime),
            'start': _iso(entry.cal_start()), 'end': _iso(entry.cal_end()), 'kind': entry.cal_kind})
        if entry.cal_kind == 'meeting':
            if named is None:
                from meetings.terms import public_types
                named = set(public_types().values_list('pk', flat=True))
            out[-1]['meetingType'] = meeting_key(entry.meeting_type_id, named)
        if is_event:
            out[-1]['together'] = 'group-%d' % event.group_id if event.group_id else 'event-%d' % event.pk
            out[-1]['stage'] = stage_of(event)
            if event.pk in wanting:
                out[-1]['needsChief'] = True
            if event.pk in films:
                out[-1]['projection'] = 'only' if event.pk in alone else 'also'
            if event.group_id in groups:
                out[-1]['groupName'] = groups[event.group_id]
            if entry is not event:
                out[-1].update(partName=entry.name, eventName=event.event_name)
            elif parts.get(event.pk):
                out[-1]['parts'] = parts[event.pk]
    return out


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
    found = []
    for note in notes:
        entry = {"id": note.cal_guid(), "title": note.cal_name(), "allDay": True,
                 "className": "cal-kind-academic cal-note", "start": note.cal_start().isoformat(),
                 "end": note.cal_end().isoformat(),
                 "description": "", "kind": note.cal_kind}
        found.append(entry)
    return found


def _between(events, first, last):
    """The events in the range the calendar asked for. It starts 30 days early so events already under way show."""
    if first:
        early = datetime.timedelta(days=30 if last else 0)
        events = events.filter(datetime_start__gte=first - early)
    if last:
        events = events.filter(datetime_start__lte=last)
    return events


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
        return timezone.make_aware(moment) if moment and timezone.is_naive(moment) else moment
    except (ValueError, OverflowError, OSError):
        return None


class EventAttendee(object):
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
        if self.required:
            return "REQ-PARTICIPANT"
        else:
            return "OPT-PARTICIPANT"


def generate_ics(events, attendees, request=False, cancel=False):
    """
    Generate an iCalendar file (ics) - AKA calendar invite

    Event objects must support the following methods: cal_name(), cal_desc(), cal_guid(), cal_start(), cal_end(),
    cal_location(), cal_link()

    :param events: List of compatible event objects (i.e. BaseEvent, Meeting, etc.)
    :param attendees: List of EventAttendee objects
    :param request: If True, will prompt user to accept invite (replies are not sent back)
    :param cancel: If True, the resulting file will indicate that the event has been cancelled
    :return: byte string containing file contents
    """
    if not attendees:
        attendees = []

    cal = icalendar.Calendar()
    if request or cancel:
        cal['method'] = 'REQUEST'
    else:
        cal['method'] = 'PUBLISH'
    cal['prodid'] = '-//WPI Lens and Lights//LNLDB//EN'
    cal['version'] = '2.0'

    for event in events:
        vevent = icalendar.Event()
        vevent['summary'] = event.cal_name()
        # Most calendars hide the URL field, so the link to the page goes in the description too (#602).
        description, link = event.cal_desc() or '', event.cal_link()
        if link and link not in description:
            description = (description.rstrip() + "\n\n" if description.strip() else "") + link
        vevent['description'] = description
        vevent['uid'] = event.cal_guid()
        vevent.add('dtstart', event.cal_start())
        vevent.add('dtend', event.cal_end())
        vevent.add('dtstamp', timezone.now())
        vevent['location'] = event.cal_location()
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
