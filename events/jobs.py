"""The events app's scheduled jobs (``data/jobs.py`` runs them). Each change is logged in the event's status log with
nobody as the person who made it."""
import datetime
from collections import namedtuple

import reversion
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from data.dates import midnight
from data.jobs import daily, each, every, weekly
from data.templatetags.lnldb_tags import when
from emails import letters
from emails.generators import SurveyEmailGenerator
from events import checkin, edits, invites, office_hours as officehours, reports, surveys
from events.crew import coming_chiefs, leave_unanswered
from events.live25 import LookupFailed, find_event_id
from events.models import BaseEvent, Category, CrewAttendanceRecord, Event2019, EventGroup, EventRules, Hours, ReportReminder, get_host
from events.progress import plural, span
from events.reminders import Unreachable, remind
from events.states import OVER, State
from events.tell import line_about, tell_exec_now, tell_hp_now, tell_now, ways
from events.workflow import Refused, move


def _moving(to, comment):
    """Moves one event, in its own revision. One that can't go, because someone just changed it, is left."""
    def move_one(event):
        try:
            with reversion.create_revision():
                move(event, to)
                reversion.set_comment(comment)
        except Refused:
            return False
        return True
    return move_one


@every('mark-events-happened', minutes=15)
def mark_happened():
    """Confirmed events whose end has passed become Happened."""
    now = timezone.now()
    over = BaseEvent.objects.filter(state=State.CONFIRMED, datetime_end__lt=now).exclude(occurrences__end__gte=now)
    moved = each(over, _moving(State.HAPPENED, 'Happened'))
    return plural(moved, 'event') + ' happened.' if moved else ''


@every('send-surveys', minutes=15)
def send_surveys():
    """The post-event survey goes to the requester once an event has happened, and a group's one survey to each of its
    requesters once all its events have."""
    def send(event):
        # Claimed first, so a run cut short can't send it twice. A send that fails is tried again next time.
        if not Event2019.objects.filter(pk=event.pk, survey_sent=False).update(survey_sent=True):
            return False
        try:
            SurveyEmailGenerator(event=event, subject=letters.fill_subject(letters.words('survey')[0], {'event': event.event_name}),
                                 to_emails=event.contact.email).send()
        except Exception:
            Event2019.objects.filter(pk=event.pk).update(survey_sent=False)
            raise
        return True

    def send_group(group):
        """A group's one survey, to each of its requesters, kept on its last event (``surveys.group_due``)."""
        if not EventGroup.objects.filter(pk=group.pk, survey_sent=False).update(survey_sent=True):
            return False
        try:
            event = surveys.filed_on(group)
            for person in surveys.group_recipients(group):
                SurveyEmailGenerator(event=event, group=group, to_emails=person.email, subject=letters.fill_subject(
                    letters.words('survey')[0], {'event': group.name})).send()
        except Exception:
            EventGroup.objects.filter(pk=group.pk).update(survey_sent=False)
            raise
        return True

    sent = each(surveys.due(), send) + each(surveys.group_due(), send_group)
    return plural(sent, 'survey') + ' sent.' if sent else ''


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
    return plural(found, 'event') + ' found.' if found else ''


def without_payer(now):
    """Confirmed events soon (``EventRules.missing_payer_days``) that nobody is down to pay for: no payer and no client,
    since with no payer the first client pays (``BaseEvent.org_to_be_billed``). The weekly email and the Treasurer's Home
    both use it."""
    return BaseEvent.objects.filter(
        state=State.CONFIRMED, kind__billable=True, lnl_own=False, billing_org__isnull=True, org__isnull=True,
        datetime_start__range=(now, now + datetime.timedelta(days=EventRules.load().missing_payer_days))
    ).order_by('datetime_start')


@weekly('missing-payers', weekday=0, hour=8)
def missing_payers():
    """The VP hears about the events nobody is down to pay for (``without_payer``)."""
    events = without_payer(timezone.now())
    if not events:
        return ''
    tell_exec_now(
        plural(len(events), 'event') + ' with no payer',
        'These events are confirmed and happen in the next %s, but have no payer and no client, so nobody is '
        'set to pay for them. Set the payer on each one, or tick "LNL\'s own event".\n\n%s' % (
            span(EventRules.load().missing_payer_days), '\n'.join(line_about(event) for event in events)))
    return plural(len(events), 'event') + ' with no payer.'


@weekly('events-to-review', weekday=0, hour=8)
def to_review():
    """The VP hears each week about the events that are over and still waiting for billing review, the longest over
    first (the *Waiting for billing review* list). Tests are left out."""
    from events.lists import LISTS, events_url
    events = [event for event in LISTS['pending-review'].events().select_related('kind').order_by('datetime_end')
              if not event.is_test]
    if not events:
        return ''
    today = timezone.localdate()
    tell_exec_now(
        plural(len(events), 'event') + ' waiting for billing review',
        'These events are over and have not been reviewed for billing, so the Treasurer cannot bill them yet. Review '
        'them from the Waiting for billing review list:\n%s%s\n\n' % (get_host(), events_url('pending-review'))
        + '\n'.join('%s (over %s)' % (line_about(event), plural(
            (today - timezone.localtime(event.datetime_end).date()).days, 'day')) for event in events))
    return plural(len(events), 'event') + ' waiting for review.'


@every('send-crew-invites', minutes=15)
def send_crew_invites():
    """Calendar entries for the crews of confirmed events: new ones, updates and cancellations (``events/invites.py``)."""
    changed = invites.send()
    return '%d calendar entr%s sent.' % (changed, 'y' if changed == 1 else 'ies') if changed else ''


@every('close-check-ins', minutes=15)
def close_check_ins():
    """Check-ins nobody checked out of are closed once check-in ends, and their owner is asked when they left. Someone
    the message couldn't reach is asked again at the next run."""
    now = timezone.now()

    def close(record):
        if record.event is not None and checkin.closes_at(record.event) > now:
            return False
        try:
            return leave_unanswered(record, tell_now)
        except Exception:
            # Not asked, so it is still to do. Slack is sent even when the email fails, so someone who wants both has been
            # asked, and isn't asked again every 15 minutes. For Slack alone, a failure is the email sent when Slack failed.
            if set(ways(record.user)) != {'email', 'slack'}:
                CrewAttendanceRecord.objects.filter(pk=record.pk).update(active=True, forgot=False)
            raise

    closed = each(CrewAttendanceRecord.objects.filter(active=True).select_related('event', 'user'), close)
    return plural(closed, 'check-in') + ' closed.' if closed else ''


@daily('events-with-no-lead', hour=8)
def no_lead():
    """Every day, the confirmed events soon (``EventRules.missing_chief_days``) that are missing a crew chief: none at
    all, a department they book that no chief covers, or one still wanted (``events.lists.needs_chief``). Films go to
    the Head Projectionist's list, the rest to the VP's. An event is listed each day until it has the chiefs it
    needs, and one whose missing chief isn't posted on Crew wanted says so (``docs/plans/crew-posting.md``)."""
    from events.crew import CHIEFS_AND_SERVICES, chief_gaps
    from events.interest import calls_for, missing_chiefs, to_post
    from events.lists import needs_chief
    now, ahead = timezone.now(), EventRules.load().missing_chief_days
    events = list(needs_chief(BaseEvent.objects.filter(
        state=State.CONFIRMED, datetime_start__gte=now,
        datetime_start__lt=midnight(timezone.localdate() + datetime.timedelta(days=ahead + 1)))).select_related('kind')
        .prefetch_related(*CHIEFS_AND_SERVICES).order_by('datetime_start'))
    if not events:
        return ''
    projection = {event.pk for event in events if event.is_film}
    categories, called = list(Category.objects.filter(is_projection=True)), calls_for(events)
    unposted = {event.pk for event in events
                if to_post(missing_chiefs(event, categories), called[event.pk])}
    for send, these in ((tell_exec_now, [event for event in events if event.pk not in projection]),
                        (tell_hp_now, [event for event in events if event.pk in projection])):
        if these:
            send(plural(len(these), 'event') + ' in the next %s missing a crew chief' % span(ahead),
                 'These events are %s%s away or less and are still missing a crew chief.\n\n' % (
                     'a ' if ahead in (1, 7) else '', span(ahead))
                 + '\n'.join('%s (%s%s)' % (line_about(event), '; '.join(chief_gaps(event)),
                                             '; not posted on Crew wanted' if event.pk in unposted else '')
                              for event in these))
    return plural(len(events), 'event') + ' missing a crew chief.'


#: The row in the jobs' log (``data.models.JobRun``) that says up to when the VP's list has heard of the small edits. It is
#: no job of its own, as the command's heartbeat isn't.
SUMMARIZED = 'edit-summary (sent up to)'


@daily('edit-summary', hour=8)
def edit_summary():
    """The VP hears once a day of the edits it wasn't told of at once (``edits.small_edits``): each event, and who changed
    what. It starts where the last one stopped, so a run that comes late misses nothing and a second says nothing
    again."""
    from data.models import JobRun
    now = timezone.now()
    log, _ = JobRun.objects.get_or_create(name=SUMMARIZED, defaults={'started': now - datetime.timedelta(days=1)})
    since = log.started
    found = edits.small_edits(since, now)
    # Claimed first, so a run cut short can't send it twice. A send that fails is tried again with the next day's.
    if not JobRun.objects.filter(pk=log.pk, started=since).update(started=now, finished=now) or not found:
        return ''
    try:
        tell_exec_now(
            plural(len(found), 'event') + ' edited',
            'What changed since the last summary, besides the times, places, charges and cancellations you were told of '
            'at once.\n\n' + '\n\n'.join('\n'.join([line_about(event), *(
                '  %s, %s: %s' % (person.get_full_name() or person, when(at), what) for at, person, what in changes)])
                for event, changes in found.items()))
    except Exception:
        JobRun.objects.filter(pk=log.pk).update(started=since)
        raise
    return plural(len(found), 'event') + ' summed up.'


#: Someone to remind about an event or a group: when it ended, and whether the report, the hours or both are missing.
Owed = namedtuple('Owed', 'person event group ended report hours')


def _owed(since):
    """What to remind people of. One entry for each person and event (or group), about events that ended since a day.
    A report from before that day is still owed, but nobody is reminded of it any more, so it isn't read."""
    owed = {}
    for duty in reports.missing(event__datetime_end__gte=midnight(since)):
        if duty.person.is_active and not (duty.event and duty.event.is_test):
            owed[duty.person, duty.event, duty.group] = Owed(duty.person, duty.event, duty.group, duty.ended, True, False)
    quiet = BaseEvent.objects.filter(
        state__in=OVER, kind__needs_crew=True, costs_billed=False, datetime_end__gte=midnight(since)).exclude(
        pk__in=Hours.objects.filter(hours__gt=0).values('event')).select_related('kind').prefetch_related(
        'positions__areas__category', 'positions__person')
    for event in quiet:
        for lead in coming_chiefs(event) if not event.is_test else ():
            key = (lead.person, event, None)
            owed[key] = owed.get(key, Owed(lead.person, event, None, event.datetime_end, False, True))._replace(hours=True)
    return owed.values()


@daily('report-reminders', hour=9)
def report_reminders():
    """Crew chiefs who owe a report, or whose event has no hours, are reminded some days after it
    (``EventRules.report_reminder_days``)."""
    today, days_after = timezone.localdate(), EventRules.load().remind_after
    since = today - datetime.timedelta(days=days_after[-1] + 7)

    def send(owed):
        ended = timezone.localtime(owed.ended).date()
        due = [day for day in (ended + datetime.timedelta(days=days) for days in days_after) if day <= today]
        if not due or ended < since or ReportReminder.objects.filter(
                event=owed.event, group=owed.group, crew_chief=owed.person, sent__gte=midnight(due[-1])).exists():
            return False
        try:
            remind(owed.person, event=owed.event, group=owed.group, report=owed.report, hours=owed.hours)
        except Unreachable:  # no reason to call the whole run failed; the next run tries again
            return False
        return True

    sent = each(_owed(since), send)
    return plural(sent, 'reminder') + ' sent.' if sent else ''


@daily('office-hours-reminders', hour=9, retry=True)
def office_hours_reminders():
    """On the first day of classes of A, B, C and D-Term, everyone on exec who can set office hours is asked to set
    theirs for it, and a week later anyone who still has none is asked again (``events/office_hours.py``). By email, since it is part of
    the job. One email goes to them all, so a run that failed sent nothing and is tried again that day."""
    from events.models import Term
    today = timezone.localdate()
    again = today - datetime.timedelta(days=officehours.REMIND_AGAIN)
    sent = 0
    for term in Term.objects.filter(term__in=officehours.TERMS, classes_start__in=(today, again)):
        people = officehours.officers()
        if term.classes_start == again:
            people = [person for person in people if not term.office_hours.filter(officer=person).exists()]
        if people:
            tell_now({person: ['email'] for person in people}, 'Set your office hours for %s' % term.code,
                     '%s classes %s %s. Set your office hours for this term, so they show on the calendars and the '
                     "club's website. Last term's don't carry over, but you can copy them.\n\n%s%s" % (
                         term.get_term_display(), 'start' if term.classes_start == today else 'started',
                         '%s %d' % (term.classes_start.strftime('%A, %B'), term.classes_start.day), get_host(), reverse('my:office-hours')))
            sent += len(people)
    return plural(sent, 'officer') + ' reminded.' if sent else ''


@every('close-events-with-no-bill', minutes=15)
def close_unbilled():
    """Reviewed events that need no bill close once they are over: kinds that are never billed, and those marked No bill
    needed. One reviewed early, such as with its group, waits until its crew have checked out."""
    reviewed = BaseEvent.objects.filter(state=State.REVIEWED)
    candidates = reviewed.filter(Q(kind__billable=False) | Q(no_bill_needed__isnull=False)).filter(
        billings__isnull=True, multibillings__isnull=True).exclude(pk__in=checkin.not_over(reviewed).values('pk'))
    # Only ones a review put here. An event someone reopened from Closed waits for them, and one from before statuses
    # has no review in its log (close_finished_events deals with those).
    events = []
    for event in candidates:
        last = event.status_changes.filter(to_state=State.REVIEWED).exclude(from_state=F('to_state')).first()
        if last is not None and last.from_state not in ('', State.CLOSED):
            events.append(event)
    moved = each(events, _moving(State.CLOSED, 'Closed'))
    return plural(moved, 'event') + ' closed.' if moved else ''
