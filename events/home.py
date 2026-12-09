"""
What the Home page ("my work") shows each person.

Home lists only what the person looking at it can act on, each with a link
straight to the task. Who sees a section follows the same permissions as the
page it links to, so Home never offers a door that then refuses you.

* Everyone in LNL: the events they are crewing or chiefing next, and what they
  owe after an event they chiefed (a crew chief report, crew hours) while it
  can still be written.
* Anyone who may chief: upcoming events that still need a chief.
* Officers who approve events: events waiting for approval, soonest first,
  because the date is what makes one urgent.
* Billing reviewers, billers and the Treasurer: how many events wait at each
  step that is theirs to take. Steps waiting on someone else (a client, an
  approval in Workday) are left out: there is nothing to do about them here.
"""
import datetime

from django.db.models import Count, F, Q
from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent, CCR_DELTA, CCReport
from events.views.list import events_url

#: How many rows a section shows before it points to the full list.
SHOW = 5
#: How far ahead "needs a chief" looks. Further out, there is time; nearer, it matters.
CHIEF_HORIZON = datetime.timedelta(days=21)

LIVE = Q(cancelled=False) & Q(closed=False)


class Section(object):
    """ One block of Home: a heading, its rows, and where the full list is. """

    def __init__(self, key, title, rows=(), total=None, more_url=None, more_label=None, empty=None, counts=None):
        self.key = key
        self.title = title
        self.rows = list(rows)
        self.total = len(self.rows) if total is None else total
        self.more_url = more_url
        self.more_label = more_label
        self.empty = empty
        self.counts = counts or []          # [(label, number, url)] for a section of tallies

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
    their report or their crew's hours -- only while a report can still be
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


def _needs_chief(now):
    """ The Needs a chief list's own rule (events.views.list.findchief), limited to the next three weeks. """
    return BaseEvent.objects.filter(LIVE, Q(event_status="Incoming") | Q(event_status="Confirmed"))\
        .annotate(num_ccs=Count('ccinstances'))\
        .filter(Q(Event___ccs_needed__gt=F('num_ccs')) |
                Q(num_ccs__lt=Count('serviceinstance__service__category', distinct=True)))\
        .filter(datetime_start__gte=now, datetime_start__lte=now + CHIEF_HORIZON)\
        .select_related('location').distinct().order_by('datetime_start')


def _awaiting_approval(now):
    return BaseEvent.objects.filter(LIVE, approved=False, datetime_end__gte=now)\
        .select_related('location').order_by('datetime_start')


def build(user, now=None):
    """ Every section Home shows this user, in the order they appear. """
    now = now or timezone.now()
    sections = []

    if user.is_lnl:
        owed = _owed_after_events(user, now)
        if owed:
            sections.append(Section('owed', 'To do after your events', owed[:SHOW], total=len(owed),
                                    more_url=reverse('my:events'), more_label='All your events'))
        rows, total = _my_next_events(user, now)
        sections.append(Section(
            'next', 'Your next events', rows, total=total, more_url=reverse('my:events'),
            more_label='All your events',
            empty="You're not on a crew for anything coming up."))

    if user.has_perm('events.can_chief_event') and user.has_perm('events.view_events'):
        events = _needs_chief(now)
        sections.append(Section('chief', 'Needs a chief in the next three weeks', events[:SHOW],
                                total=events.count(), more_url=events_url('needs-chief'),
                                more_label='Every event that needs a chief',
                                empty='Every event in the next three weeks has its chiefs.'))

    if user.has_perm('events.approve_event'):
        events = _awaiting_approval(now)
        sections.append(Section('approve', 'Waiting for approval', events[:SHOW], total=events.count(),
                                more_url=events_url('incoming'), more_label='Incoming events',
                                empty='Nothing is waiting for approval.'))

    counts = []
    if user.has_perm('events.review_event'):
        n = BaseEvent.objects.filter(LIVE, approved=True, reviewed=False, datetime_end__lte=now).count()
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
        sections.append(Section('money', 'Billing and money', counts=counts))

    return sections
