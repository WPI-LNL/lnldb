"""The event lists: what each choice at ``/db/events/?status=`` holds, who may open it, and its columns.

Each is one ``EventList`` in ``LISTS``, and both the list (``events/views/list.py``) and Home's counts read it, so they
can't disagree. To add one, add it here and give it a link in ``EVENT_VIEWS`` in ``data/navigation.py`` with the same
permission.

An event that turned out not to be LNL's (``kind.purpose`` "not ours") keeps the status it had, but nobody has to answer it,
so the lists of requests leave it out.
"""
import datetime
from dataclasses import dataclass, field
from typing import Callable

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from events.models import BaseEvent, EventKind, EventOccurrence, Position
from events.states import NOT_OFF, REVIEWABLE, UNDECIDED, UNDER_WAY, State

VIEW, DECIDE, REVIEW = 'events.view_events', 'events.approve_event', 'events.review_event'


@dataclass(frozen=True)
class Column:
    """One column of a list: a field or property of the event, and its heading. ``sortable`` ones sort by clicking it,
    and a ``figure`` lines up at the right."""
    name: str
    label: str
    sortable: bool = True
    figure: bool = False


NAME, CLIENT, PLACE = Column('event_name', 'Event'), Column('org', 'Client'), Column('location', 'Location')
STARTS, ENDS = Column('datetime_start', 'Starts'), Column('datetime_end', 'Ends')
ASKED = Column('submitted_on', 'Submitted on')
STATUS, CONTACT = Column('state', 'Status', sortable=False), Column('lnl_contact', 'LNL contact', sortable=False)
CHIEFS, SERVICES = Column('crew_chief', 'Crew chief', sortable=False), Column('service_categories', 'Services', sortable=False)
REPORTS = Column('num_crew_needing_reports', 'Missing reports', figure=True)
CHIEF_COUNT = Column('num_ccs', 'Crew chiefs so far', sortable=False, figure=True)
#: Whether its chief gaps are posted on Crew wanted, with a Post button (``events.interest.mark_postings``).
POSTED = Column('posting', 'Crew wanted', sortable=False)
TASKS, CONFIRMED = Column('tasks', 'Tasks', sortable=False), Column('approval', 'Confirmed', sortable=False)
TERM = Column('term', 'Term', sortable=False)

#: What most lists show.
USUAL = (NAME, CLIENT, PLACE, STATUS, CONTACT, CHIEFS, STARTS, ENDS, TERM, SERVICES)
#: Expected events, which have no crew yet.
SETTLING = (NAME, CLIENT, PLACE, CONTACT, ASKED, STARTS, TERM, SERVICES)
#: The lists of requests and confirmed events: the same, with the crew chiefs and when it ends (#804).
DECIDING = (NAME, CLIENT, PLACE, CONTACT, CHIEFS, ASKED, STARTS, ENDS, TERM, SERVICES)

#: How far back and ahead a list looks when nobody picks dates. None is as far as there is.
YEAR, TODAY = datetime.timedelta(days=366), datetime.timedelta(0)


@dataclass(frozen=True)
class EventList:
    """One list. ``events`` makes its queryset, before it is cut down to what the person can see."""
    title: str
    events: Callable
    perm: str = VIEW
    columns: tuple = USUAL
    #: Columns that start out hidden in the Columns menu.
    hidden: tuple = ()
    back: datetime.timedelta = None
    ahead: datetime.timedelta = None
    newest_first: bool = False
    #: The old pages that were this list, whose addresses still work (``events/urls/events.py``).
    old: tuple = field(default=())

    def dates(self):
        """The first and last day it covers when nobody picked any, as ``YYYY-MM-DD``, or None."""
        today = timezone.localdate()
        return (str(today - self.back) if self.back is not None else None,
                str(today + self.ahead) if self.ahead is not None else None)

    @property
    def order(self):
        return '-datetime_start' if self.newest_first else 'datetime_start'


def needs_chief(events):
    """The events missing a crew chief: none at all, a department they book that no chief covers, or a chief still
    wanted (``events.crew.chief_gaps`` says which). Kinds that need no crew, such as a rental, are left out."""
    from events.crew import needs_chief_filter
    return events.filter(kind__needs_crew=True).filter(needs_chief_filter()).annotate(num_ccs=Count(
        'positions', filter=Q(positions__tier=Position.CHIEF, positions__person__is_active=True), distinct=True))


def to_answer(events):
    """Without the events LNL turned out not to be doing, which nobody has to answer."""
    return events.exclude(kind__purpose=EventKind.Purpose.NOT_OURS)


def still_on():
    """An event that hasn't ended, its last part (a strike) included, as a filter."""
    now = timezone.now()
    return Q(datetime_end__gte=now) | Exists(EventOccurrence.objects.filter(event=OuterRef('pk'), end__gte=now))


def _in(*states):
    return lambda: BaseEvent.objects.filter(state__in=states)


def _asked(state):
    return lambda: to_answer(BaseEvent.objects.filter(state=state))


#: Every list, by its ``?status=``.
LISTS = {
    # Without the called off, the canceled ones whose costs are billed included: they have a list of their own
    'upcoming': EventList('Upcoming events', lambda: BaseEvent.objects.filter(still_on(), NOT_OFF),
                          old=('allfuture',)),
    'needs-chief': EventList('Needs a chief', lambda: needs_chief(BaseEvent.objects.filter(state=State.CONFIRMED)),
                             columns=(NAME, CLIENT, PLACE, STATUS, CONTACT, CHIEFS, STARTS, ENDS, CHIEF_COUNT, SERVICES, POSTED),
                             hidden=('state', 'num_ccs'), back=TODAY, old=('findchief',)),
    'expected': EventList('Expected events', _asked(State.EXPECTED), DECIDE, SETTLING, back=YEAR, old=('prerequest',)),
    'requested': EventList('Requested events', _asked(State.REQUESTED), DECIDE, DECIDING, back=YEAR, old=('prospective',)),
    'accepted': EventList('Accepted events', _in(State.ACCEPTED), VIEW, DECIDING, back=YEAR, old=('incoming',)),
    'confirmed': EventList('Confirmed events', _in(State.CONFIRMED), VIEW, DECIDING, back=YEAR, old=('confirmed',)),
    'open': EventList('Open events', lambda: BaseEvent.objects.filter(UNDER_WAY),
                      columns=(NAME, CLIENT, PLACE, CHIEFS, CONTACT, STARTS, SERVICES, TASKS), old=('open',)),
    'pending-review': EventList(
        'Waiting for billing review', lambda: BaseEvent.objects.filter(~still_on(), state__in=REVIEWABLE),
        REVIEW, (NAME, CLIENT, PLACE, STARTS, CONTACT, CHIEFS, REPORTS, SERVICES, TASKS), old=('unreviewed',)),
    'closed': EventList('Closed events', _in(State.CLOSED), columns=(NAME, CLIENT, PLACE, STARTS, CHIEFS, SERVICES),
                        newest_first=True, old=('closed',)),
    'called-off': EventList('Canceled and declined events', lambda: BaseEvent.objects.exclude(NOT_OFF),
                            columns=(NAME, CLIENT, PLACE, STATUS, STARTS, SERVICES), newest_first=True),
    'gear-out': EventList(
        'Gear still out', lambda: BaseEvent.objects.filter(kind__priced_by_gear=True, pull_list__pulled=True,
                                                           pull_list__returned=False).distinct(),
        columns=(NAME, CLIENT, STATUS, CONTACT, STARTS, ENDS)),
    'all': EventList('All events', lambda: BaseEvent.objects.all(), newest_first=True, old=('all',)),
    'never-settled': EventList(
        'Past requests never settled', lambda: to_answer(BaseEvent.objects.filter(
            state__in=UNDECIDED, datetime_end__lt=timezone.now())), DECIDE,
        (NAME, CLIENT, PLACE, STATUS, CONTACT, ASKED, STARTS, TERM, SERVICES), old=('never-settled',)),
}

#: What three lists were called before, in bookmarks and old emails.
RENAMED = {'pre-request': 'expected', 'prospective': 'requested', 'incoming': 'accepted'}


def events_url(status=None, **params):
    """The address of an event list, with any other filters."""
    if status:
        params = dict(params, status=status)
    query = urlencode({name: value for name, value in params.items() if value})
    return reverse('events:list') + ('?' + query if query else '')
