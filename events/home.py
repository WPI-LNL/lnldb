"""
What the Home page ("my work") shows each person.

Home lists only what the person looking at it can act on, each with a link
straight to the task. Who sees a section follows the same permissions as the
page it links to, so Home never offers a door that then refuses you. Hidden
and test events show only to those the event lists would show them to
(events.views.list.visible_to).

* Everyone in LNL: a check-in bar while an event is on, the events they are
  crewing or chiefing next, what they owe after an event they chiefed (a crew
  chief report, crew hours) while it can still be written, their next meeting,
  their own tally for the term, and what the club has on in the next few days.
* Anyone who may chief: upcoming events that still need a chief.
* Officers who approve events: events waiting for approval, soonest first,
  because the date is what makes one urgent.
* Billing reviewers, billers and the Treasurer: how many events wait at each
  step that is theirs to take. Steps waiting on someone else (a client, an
  approval in Workday) are left out: there is nothing to do about them here.
* Clients: their own upcoming requests.

On top of those rules, the admin's Home sections (data.HomeSection) can take a
section off Home, change its order within its column, or keep it to some
groups. A section with no row there shows, in its default place.
"""
import datetime

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from data.models import HOME_SECTIONS, HomeSection
from events.models import BaseEvent, CCR_DELTA, CCReport
from events.views.list import events_url, needs_chief
from events.states import State
from events.visibility import visible_to

#: How many rows a section shows before it points to the full list.
SHOW = 5
#: How far ahead "needs a chief" looks. Further out, there is time; nearer, it matters.
CHIEF_HORIZON = datetime.timedelta(days=21)
#: How far ahead "next meeting" looks.
MEETING_HORIZON = datetime.timedelta(days=14)
#: Meetings attended this far back tell which kinds of meeting someone goes to.
MEETING_HISTORY = datetime.timedelta(days=180)
#: The meeting type that counts toward staying active (accounts.views.secretary_dashboard).
GENERAL_MEETING = 'General'

LIVE = Q(cancelled=False) & Q(closed=False)


class Section(object):
    """ One block of Home: a heading, its rows, and where the full list is. """

    def __init__(self, key, title, rows=(), total=None, more_url=None, more_label=None, empty=None, counts=None,
                 note=None):
        self.key = key
        self.title = title
        self.rows = list(rows)
        self.total = len(self.rows) if total is None else total
        self.more_url = more_url
        self.more_label = more_label
        self.empty = empty
        self.counts = counts or []          # [(label, number, url)] for a section of tallies
        self.note = note                    # a line under a tally's heading
        self.place = 'main'
        self.order = 0

    @property
    def hidden(self):
        return max(self.total - len(self.rows), 0)


def _my_next_events(user, now):
    """ Events this person chiefs or crews that have not ended yet, soonest first. """
    events = BaseEvent.objects.filter(LIVE, datetime_end__gte=now)\
        .filter(Q(ccinstances__crew_chief=user) | Q(hours__user=user)).distinct()\
        .select_related('location').order_by('datetime_start')
    rows = []
    chiefing = set(user.ccinstances.filter(event__in=events).values_list('event_id', flat=True))
    for event in events[:SHOW]:
        rows.append({'event': event, 'role': 'Crew chief' if event.pk in chiefing else 'Crew',
                     'on_now': event.datetime_start <= now})
    return rows, events.count()


def _owed_after_events(user, now):
    """
    Events this person chiefed that have ended, are not closed, and still need
    their report or their crew's hours: only while a report can still be
    written (CCR_DELTA days), after which nothing here can be done about it.
    """
    window = now - datetime.timedelta(days=CCR_DELTA)
    events = BaseEvent.objects.filter(LIVE, approved=True, reviewed=False,
                                      datetime_end__lt=now, datetime_end__gte=window,
                                      ccinstances__crew_chief=user).distinct()\
        .annotate(hour_rows=Count('hours', distinct=True),
                  hours_blank=Count('hours', filter=Q(hours__hours__isnull=True), distinct=True))\
        .order_by('datetime_end')
    reported = set(CCReport.objects.filter(crew_chief=user, event__in=events).values_list('event_id', flat=True))
    rows = []
    for event in events:
        report = event.pk not in reported
        hours = event.hour_rows == 0 or event.hours_blank > 0
        if report or hours:
            rows.append({'event': event, 'report': report, 'hours': hours,
                         'due': event.datetime_end + datetime.timedelta(days=CCR_DELTA)})
    return rows


def _needs_chief(user, now):
    """ The Needs a chief list's own rule (events.views.list.findchief), limited to the next three weeks. """
    events = BaseEvent.objects.filter(LIVE, state__in=(State.ACCEPTED, State.CONFIRMED))\
        .filter(datetime_start__gte=now, datetime_start__lte=now + CHIEF_HORIZON)
    return needs_chief(visible_to(user, events)).select_related('location').order_by('datetime_start')


def _awaiting_approval(user, now):
    return visible_to(user, BaseEvent.objects.filter(state=State.REQUESTED, datetime_end__gte=now))\
        .select_related('location').order_by('datetime_start')


def _checkin(user, now):
    """
    The check-in bar: Check out while this person is checked in to an event, else Check in while the check-in page
    has an event to offer (events.views.flow.checkin_events, the page's own rule). None when there is neither.
    """
    record = user.event_records.filter(active=True).select_related('event').first()
    if record:
        return {'checked_in': record.event}
    from events.views.flow import checkin_events
    events = list(checkin_events(now)[:3])
    if events:
        return {'events': events}
    return None


def _next_meetings(user, now):
    """
    Meetings in the next two weeks of the kinds this person goes to: the types they attended in the last six
    months, or General meetings for someone who hasn't been to one yet.
    """
    from meetings.models import Meeting
    types = set(Meeting.objects.filter(attendance=user, datetime__gte=now - MEETING_HISTORY)
                .values_list('meeting_type_id', flat=True))
    meetings = Meeting.objects.filter(datetime__gte=now - datetime.timedelta(hours=1),
                                      datetime__lte=now + MEETING_HORIZON)\
        .select_related('meeting_type', 'location').order_by('datetime')
    if types:
        meetings = meetings.filter(meeting_type_id__in=types)
    else:
        meetings = meetings.filter(meeting_type__name=GENERAL_MEETING)
    return list(meetings[:2])


def _this_term(user, now):
    """ This person's events crewed, hours and General meetings in the current WPI term (finance's term dates). """
    from finance.activity import term_for
    from meetings.models import Meeting
    term = term_for(timezone.localdate(now))
    start = timezone.make_aware(datetime.datetime.combine(term.first, datetime.time.min))
    hours = user.hours.filter(event__datetime_start__gte=start, event__datetime_start__lte=now)
    events = hours.values('event').distinct().count()
    total = hours.aggregate(n=Sum('hours'))['n'] or 0
    meetings = Meeting.objects.filter(attendance=user, meeting_type__name=GENERAL_MEETING,
                                      datetime__gte=start, datetime__lte=now).count()
    profile = reverse('accounts:me')
    return term, [
        ('Events crewed', events, reverse('my:events')),
        ('Hours', float(total), profile),
        ('General meetings', meetings, profile),
    ]


def _soon(user, now):
    """ What the club has on from today until the end of the day LANDING_TIMEDELTA hours from now. """
    hours = settings.LANDING_TIMEDELTA or 48
    today_min = timezone.make_aware(datetime.datetime.combine(timezone.localdate(now), datetime.time.min))
    end = timezone.localtime(now + datetime.timedelta(hours=hours))
    end_max = timezone.make_aware(datetime.datetime.combine(end.date(), datetime.time.max))
    events = visible_to(user, BaseEvent.objects.filter(
        Q(datetime_start__range=(today_min, end_max)) | Q(datetime_end__range=(today_min, end_max))))\
        .filter(approved=True).exclude(Q(closed=True) | Q(cancelled=True))\
        .select_related('location').prefetch_related('org', 'ccinstances__crew_chief').order_by('datetime_start')
    return events, max(round(hours / 24), 2)


def _allowed(user):
    """
    The admin's Home sections, as a test of whether a section key shows to this user and its order. A section with
    no row shows in its default order.
    """
    rows = {row.key: row for row in HomeSection.objects.prefetch_related('groups')}
    mine = set(user.groups.values_list('pk', flat=True))
    default = {key: order for key, name, place, order in HOME_SECTIONS}
    places = {key: place for key, name, place, order in HOME_SECTIONS}

    def allowed(key):
        row = rows.get(key)
        if row is None:
            return True
        if not row.active:
            return False
        groups = {g.pk for g in row.groups.all()}
        return not groups or bool(groups & mine)

    def place(section):
        row = rows.get(section.key)
        section.place = places.get(section.key, 'main')
        section.order = row.order if row else default.get(section.key, 0)
        return section

    return allowed, place


def build(user, now=None):
    """ Every section Home shows this user, sorted by column order. Each section's place says where it sits. """
    now = now or timezone.now()
    allowed, place = _allowed(user)
    sections = []

    def add(section):
        sections.append(place(section))

    if user.is_lnl:
        if allowed('checkin'):
            checkin = _checkin(user, now)
            if checkin:
                add(Section('checkin', 'Check in', rows=[checkin]))
        if allowed('owed'):
            owed = _owed_after_events(user, now)
            if owed:
                add(Section('owed', 'To do after your events', owed[:SHOW], total=len(owed),
                            more_url=reverse('my:events'), more_label='All your events'))
        if allowed('next'):
            rows, total = _my_next_events(user, now)
            add(Section('next', 'Your next events', rows, total=total, more_url=reverse('my:events'),
                        more_label='All your events', empty="You're not on a crew for anything coming up."))
        if allowed('meeting'):
            meetings = _next_meetings(user, now)
            if meetings:
                can_open = user.has_perm('meetings.view_mtg_attendance')
                add(Section('meeting', 'Next meeting' if len(meetings) == 1 else 'Next meetings',
                            [{'meeting': m, 'url': m.get_absolute_url() if can_open else None} for m in meetings]))
        if allowed('term'):
            term, counts = _this_term(user, now)
            add(Section('term', 'This term', counts=counts,
                        note='%s term, since %s %d' % (term.code, term.first.strftime('%b'), term.first.day)))
        if allowed('soon'):
            events, days = _soon(user, now)
            calendar = events_url('upcoming', view='calendar') if user.has_perm('events.view_events') else None
            add(Section('soon', 'Happening in the next %d days' % days, events, more_url=calendar,
                        more_label='Calendar', empty='Nothing is on in the next %d days.' % days))

    if allowed('chief') and user.has_perm('events.can_chief_event') and user.has_perm('events.view_events'):
        events = _needs_chief(user, now)
        add(Section('chief', 'Needs a chief in the next three weeks', events[:SHOW],
                    total=events.count(), more_url=events_url('needs-chief'),
                    more_label='Every event that needs a chief',
                    empty='Every event in the next three weeks has its chiefs.'))

    if allowed('approve') and user.has_perm('events.approve_event'):
        events = _awaiting_approval(user, now)
        add(Section('approve', 'Requests waiting for an answer', events[:SHOW], total=events.count(),
                    more_url=events_url('requested'), more_label='Requested events',
                    empty='No request is waiting for an answer.'))

    if allowed('money'):
        counts = []
        if user.has_perm('events.review_event'):
            n = visible_to(user, BaseEvent.objects.filter(LIVE, approved=True, reviewed=False,
                                                              datetime_end__lte=now)).count()
            counts.append(('Waiting for billing review', n, events_url('pending-review')))
        if user.has_perm('events.bill_event'):
            from finance.billing import CREATE_ISD, READY, billing_items, by_stage
            from finance.views.billing import billing_url
            stages = by_stage(billing_items(user))
            counts.append(('Ready to bill', len(stages[READY]), billing_url(READY)))
            counts.append(('ISDs to create', len(stages[CREATE_ISD]), billing_url(CREATE_ISD)))
            # Closing paid events is tidying up, not a task waiting on someone, and
            # years of it make a number that means nothing at a glance. It stays on
            # the Billing page's Paid tab.
        if user.has_perm('finance.edit_subledger'):
            from finance.models import WorkdayTransaction
            counts.append(('Workday lines to settle', WorkdayTransaction.objects.unreconciled().count(),
                           reverse('finance:queue')))
        if counts:
            add(Section('money', 'Billing and money', counts=counts))

    if allowed('requests') and not user.is_lnl:
        requests = user.submitter.filter(datetime_end__gte=now).exclude(cancelled=True)\
            .select_related('location').order_by('datetime_start')
        add(Section('requests', 'Your upcoming requests', requests[:10], total=requests.count(),
                    more_url=reverse('my:workorders'), more_label='Request an event',
                    empty='You have no upcoming events with LNL.'))

    sections.sort(key=lambda s: s.order)       # stable: sections with the same order keep the order above
    return sections
