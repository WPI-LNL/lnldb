"""The events app's scheduled jobs (``data/jobs.py`` runs them). Each change is logged in the event's status log with
nobody as the person who made it."""
import datetime

import reversion
from django.conf import settings
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from data.jobs import daily, every, weekly
from emails.generators import DefaultLNLEmailGenerator, SurveyEmailGenerator
from events import checkin, clients, reports, surveys
from events.live25 import LookupFailed, find_event_id
from events.models import (BaseEvent, CrewAttendanceRecord, Event2019, Hours, Organization, Position, ReportReminder,
                           get_host)
from events.reminders import remind
from events.states import State
from events.workflow import Refused, move


def _move_each(events, to, comment):
    """Move each event, in its own revision. One that can't go, because someone just changed it, is left."""
    moved = 0
    for event in events:
        try:
            with reversion.create_revision():
                move(event, to)
                reversion.set_comment(comment)
            moved += 1
        except Refused:
            continue
    return moved


@every('mark-events-happened', minutes=15)
def mark_happened():
    """Confirmed events whose end has passed become Happened."""
    now = timezone.now()
    over = BaseEvent.objects.filter(state=State.CONFIRMED, datetime_end__lt=now).exclude(occurrences__end__gte=now)
    moved = _move_each(over, State.HAPPENED, 'Happened')
    return '%d events happened.' % moved if moved else ''


@every('send-surveys', minutes=15)
def send_surveys():
    """The post-event survey goes to the requester once an event has happened."""
    sent, problem = 0, None
    for event in surveys.due():
        # Claimed first, so a run cut short can't send it twice. A send that fails is tried again next time.
        if not Event2019.objects.filter(pk=event.pk, survey_sent=False).update(survey_sent=True):
            continue
        try:
            SurveyEmailGenerator(event=event, subject='Post-event survey for {}'.format(event.event_name),
                                 to_emails=event.contact.email).send()
            sent += 1
        except Exception as error:
            Event2019.objects.filter(pk=event.pk).update(survey_sent=False)
            problem = error  # the others still go out; the log gets this one
    if problem:
        raise problem
    return '%d surveys sent.' % sent if sent else ''


@every('find-25live-events', minutes=60)
def find_25live_events():
    """Events with a 25Live reservation code get the link to their page there."""
    found = 0
    for event in Event2019.objects.filter(event_id__isnull=True, datetime_end__gte=timezone.now()) \
            .exclude(reference_code__isnull=True).exclude(reference_code=''):
        try:
            number = find_event_id(event.reference_code)
        except LookupFailed as problem:
            return "25Live didn't answer (%s). Trying again in an hour." % problem
        if number:
            Event2019.objects.filter(pk=event.pk).update(event_id=number)
            found += 1
    return '%d events found.' % found if found else ''


@weekly('missing-payers', weekday=0, hour=8)
def missing_payers():
    """The VP hears about confirmed events in the next three weeks that nobody is down to pay for."""
    now = timezone.now()
    events = BaseEvent.objects.filter(
        state=State.CONFIRMED, kind__billable=True, lnl_own=False, billing_org__isnull=True,
        datetime_start__range=(now, now + datetime.timedelta(weeks=3))).order_by('datetime_start')
    if not events:
        return ''
    lines = '\n'.join('- %s, %s: %s%s' % (event.event_name, event.datetime_nice, get_host(),
                                          reverse('events:detail', args=[event.pk])) for event in events)
    DefaultLNLEmailGenerator(
        subject='%d event%s with no payer' % (len(events), '' if len(events) == 1 else 's'),
        to_emails=[settings.EMAIL_TARGET_VP_DB],
        body='These events are confirmed and happen in the next three weeks, but nobody is set to pay for them. Set the '
             'payer on each one, or tick "LNL\'s own event".\n\n' + lines).send()
    return '%d events have no payer.' % len(events)


@every('close-check-ins', minutes=15)
def close_check_ins():
    """Check-ins nobody checked out of are closed once check-in ends, and their owner is asked when they left."""
    closed = 0
    now = timezone.now()
    for record in CrewAttendanceRecord.objects.filter(active=True).select_related('event', 'user'):
        if record.event is not None and checkin.closes_at(record.event) > now:
            continue
        if not CrewAttendanceRecord.objects.filter(pk=record.pk, active=True).update(active=False, forgot=True):
            continue
        closed += 1
        if record.event is not None and record.user.email:
            DefaultLNLEmailGenerator(
                subject="You didn't check out of %s" % record.event.event_name, to_emails=[record.user.email],
                body='You checked in to "%s" and never checked out, so your hours are missing. When did you leave?\n\n'
                     '%s%s' % (record.event.event_name, get_host(),
                               reverse('events:fix-checkout', args=[record.pk]))).send()
    return '%d check-ins closed.' % closed if closed else ''


@daily('events-with-no-lead', hour=8)
def no_lead():
    """Exec hears about confirmed events a week away that still have nobody in charge."""
    day = timezone.localdate() + datetime.timedelta(days=7)
    events = BaseEvent.objects.filter(
        state=State.CONFIRMED, kind__needs_crew=True, datetime_start__date=day).exclude(
        pk__in=Position.objects.filter(role__is_lead=True, person__isnull=False, event__isnull=False).values('event'))
    if not events:
        return ''
    lines = '\n'.join('- %s, %s: %s%s' % (event.event_name, event.datetime_nice, get_host(),
                                          reverse('events:detail', args=[event.pk])) for event in events)
    DefaultLNLEmailGenerator(
        subject='%d event%s next week with no crew chief' % (len(events), '' if len(events) == 1 else 's'),
        to_emails=[settings.EMAIL_TARGET_VP_DB],
        body='These events are a week away and nobody is in charge of them yet.\n\n' + lines).send()
    return '%d events have no lead.' % len(events)


@daily('report-reminders', hour=9)
def report_reminders():
    """Crew chiefs who owe a report, or whose event has no hours, are reminded the day after it and then weekly for three
    weeks."""
    today = timezone.localdate()
    since = today - datetime.timedelta(days=reports.REMIND_AFTER[-1] + 7)
    owed = {}
    for duty in reports.missing():
        if not (duty.event and duty.event.is_test):
            owed[duty.person, duty.event, duty.group] = [duty.ended, True, False]
    quiet = BaseEvent.objects.filter(
        state__in=reports.OVER, kind__needs_crew=True, costs_billed=False, datetime_end__date__gte=since).exclude(
        pk__in=Hours.objects.filter(hours__gt=0).values('event')).prefetch_related('positions__role')
    for event in quiet:
        for position in event.positions.all():
            if position.role.is_lead and position.person and not event.is_test:
                owed.setdefault((position.person, event, None), [event.datetime_end, False, True])[2] = True
    sent, problem = 0, None
    for (person, event, group), (ended, report, hours) in owed.items():
        ended = timezone.localtime(ended).date()
        due = [ended + datetime.timedelta(days=days) for days in reports.REMIND_AFTER
               if ended + datetime.timedelta(days=days) <= today]
        if not due or ended < since or ReportReminder.objects.filter(
                event=event, group=group, crew_chief=person, sent__date__gte=due[-1]).exists():
            continue
        try:
            remind(person, event=event, group=group, report=report, hours=hours)
            sent += 1
        except Exception as error:
            problem = error  # the others still go out; the log gets this one
    if problem:
        raise problem
    return '%d reminders sent.' % sent if sent else ''


@weekly('client-checks', weekday=0, hour=9)
def client_checks():
    """Whoever is in charge of a client with something coming up is asked to check its details, once a year."""
    asked, problem = 0, None
    for org in clients.to_ask():
        to = [address for address in (org.user_in_charge.email, org.exec_email) if address]
        if not to:
            continue
        try:
            DefaultLNLEmailGenerator(
                subject="Are %s's details up to date?" % org.name, to_emails=list(dict.fromkeys(to)),
                reply_to=[settings.EMAIL_TARGET_VP],
                body='%s has something coming up with Lens and Lights. Once a year we ask whoever is in charge to check its '
                     'email address, who can act for it, and the worktag it pays from.\n\n%s can do that here: %s%s\n\n'
                     "If someone else is in charge now, transfer it to them from the client's page." % (
                         org.name, org.user_in_charge, get_host(), reverse('orgs:check', args=[org.pk]))).send()
        except Exception as error:
            problem = error  # the others still go out; the log gets this one
            continue
        Organization.objects.filter(pk=org.pk).update(asked_to_check_on=timezone.localdate())
        asked += 1
    if problem:
        raise problem
    return '%d clients asked.' % asked if asked else ''


@every('close-events-with-no-bill', minutes=15)
def close_unbilled():
    """Reviewed events that need no bill close: kinds that are never billed, and those marked No bill needed."""
    candidates = BaseEvent.objects.filter(state=State.REVIEWED).filter(
        Q(kind__billable=False) | Q(no_bill_needed__isnull=False)).filter(
        billings__isnull=True, multibillings__isnull=True)
    # Only ones a review put here. An event someone reopened from Closed waits for them, and one from before statuses
    # has no review in its log (close_finished_events deals with those).
    events = []
    for event in candidates:
        last = event.status_changes.filter(to_state=State.REVIEWED).exclude(from_state=F('to_state')).first()
        if last is not None and last.from_state not in ('', State.CLOSED):
            events.append(event)
    moved = _move_each(events, State.CLOSED, 'Closed')
    return '%d events closed.' % moved if moved else ''
