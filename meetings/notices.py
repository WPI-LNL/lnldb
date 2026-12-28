"""Meeting notices and crew lists: the events each offers, and sending one now or at a time set ahead. The views and
the jobs in ``meetings/jobs.py`` share them. A scheduled notice goes with the events that were ticked."""
import datetime
from email.encoders import encode_base64
from email.mime.base import MIMEBase

from django.contrib import messages
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from data.templatetags.lnldb_tags import day
from emails.generators import generate_notice_cc_email, generate_notice_email
from events.cal import generate_ics
from events.models import Event2019
from events.states import State

from .models import AnnounceSend, CCNoticeSend, MeetingAnnounce, MeetingType, notice_events

#: How many days before the meeting both kinds of notice offer events from, and how many days after it each does.
DAYS_BEFORE = 4
NOTICE_DAYS, CREW_LIST_DAYS = 9, 17
#: The Secretary is nudged about a meeting with no notice (``meetings/jobs.py``) this long before the notice its type
#: needs (``MeetingType.notice_hours``).
NUDGE_AHEAD = datetime.timedelta(hours=24)
#: A new scheduled notice goes this long before that, to spare.
SCHEDULE_AHEAD = datetime.timedelta(hours=8)
#: What a scheduled notice's time is worked out from for a type of meeting that needs none.
USUAL_NOTICE = datetime.timedelta(hours=24)
#: A crew list the mail server won't take is tried again for this long after the time it was to go.
CREW_LIST_TRIES = datetime.timedelta(days=1)
#: The job that sends scheduled notices runs every this many minutes (``meetings/jobs.py``), so one can go this late.
SENT_EVERY = 15


def offered(meeting, days_after):
    """The events a notice for this meeting may list: Confirmed, Happened or Reviewed, so none still asked for, closed
    or called off, from 4 days before the meeting to ``days_after`` days after. ``notice_events`` keeps only the Public
    ones and drops tests."""
    return notice_events(Event2019.objects.filter(
        datetime_start__gte=meeting.datetime - datetime.timedelta(days=DAYS_BEFORE),
        datetime_start__lte=meeting.datetime + datetime.timedelta(days=days_after),
        state__in=(State.CONFIRMED, State.HAPPENED, State.REVIEWED), costs_billed=False))


def already_out(user, meetings, says, link):
    """A warning for each of these meetings still to come whose notice has gone out: which lists it went to, then what
    the caller ``says``, then a ``link`` to write a new notice for whoever may send one."""
    went = {}
    for send in AnnounceSend.objects.filter(
            announce__meeting__in=[meeting for meeting in meetings if meeting.endtime >= timezone.now()],
            sent_success=True).select_related('announce__meeting__meeting_type', 'announce__email_to').order_by('pk'):
        # A dict keyed by list name keeps each list once, in the order it was sent to.
        went.setdefault(send.announce.meeting, {})[send.announce.email_to.name] = True
    return [format_html(
        'The notice for the {} meeting on {} already went to {}. {}{}', meeting.meeting_type, day(meeting.datetime),
        ' and '.join(lists), says, format_html(
            ' <a href="{}">{}</a>.', reverse('meetings:email', args=[meeting.pk]), link)
        if user.has_perm('meetings.send_mtg_notice', meeting) else '') for meeting, lists in went.items()]


def warn_after_moving(request, meetings):
    """After meetings moved: a warning for each scheduled meeting notice still waiting on one, since its words were
    written with the old day and time and it still goes at the time it was set for. A waiting crew list gets none: its
    subject is worked out from the meeting when it goes. One whose notice already went out gets a warning to write a
    new one."""
    for warning in already_out(request.user, meetings, 'It has the old day, time or place.', 'Write a new one'):
        messages.warning(request, warning)
    for notice in MeetingAnnounce.objects.filter(
            meeting__in=meetings, send_at__isnull=False).select_related('meeting__meeting_type'):
        messages.warning(request, format_html(
            'The notice for the {} meeting on {} is still scheduled, written for the old day and time. '
            '<a href="{}">Check its words and when it goes</a>.', notice.meeting.meeting_type,
            day(notice.meeting.datetime), reverse('meetings:email-edit', args=[notice.meeting_id, notice.pk])))


def notice_needed(meeting_type):
    """How long before a meeting of this type its notice should go."""
    return USUAL_NOTICE if meeting_type.notice_hours is None else datetime.timedelta(hours=meeting_type.notice_hours)


def without_notice(meetings, now, ahead=datetime.timedelta(0)):
    """Those of a queryset of meetings still to come that need a notice and have none written or scheduled: the ones
    near enough for the nudge, or within ``ahead`` if that is further."""
    near = Q(pk__in=[])
    for kind in MeetingType.objects.filter(notice_hours__isnull=False):
        near |= Q(meeting_type=kind, datetime__lte=now + max(ahead, notice_needed(kind) + NUDGE_AHEAD))
    return meetings.filter(near, datetime__gt=now, meetingannounce__isnull=True)


def default_send_at(meeting):
    """When a new notice is scheduled for unless changed: 8 hours before it has to go, or nothing if that has passed."""
    when = meeting.datetime - notice_needed(meeting.meeting_type) - SCHEDULE_AHEAD
    return when if when > timezone.now() else None


def nudge_again(meeting):
    """A meeting put off to beyond the nudge's time is nudged about again when it comes near. Doesn't save."""
    if meeting.datetime > timezone.now() + notice_needed(meeting.meeting_type) + NUDGE_AHEAD:
        meeting.notice_nudged = False


def is_late(meeting, when):
    """Whether a notice going out at ``when`` misses the hours the bylaws ask for, for a type of meeting that needs
    them (24, seeded for General and Exec, and set on the type in the admin)."""
    kind = meeting.meeting_type
    return kind.notice_hours is not None and meeting.datetime - when < notice_needed(kind)


def calendar_part(calendar, method, name='meeting.ics'):
    """The email attachment for a calendar file from ``generate_ics``, in the form Outlook accepts. ``method`` is
    ``PUBLISH`` for one to add by hand, ``REQUEST`` for an invite to answer, or ``CANCEL``, and must match the file's."""
    part = MIMEBase('text', "calendar", method=method, name=name)
    part.set_payload(calendar)
    encode_base64(part)
    part.add_header('Content-Description', 'Add to Calendar')
    part.add_header('Content-Class', "urn:content-classes:calendarmessage")
    part.add_header('Filename', name)
    part.add_header('Path', name)
    return part


def last_try(notice, due):
    """When to give up on sending a notice that was to go at ``due``: once its meeting has started, or a day later for a
    crew list, which often goes after the meeting."""
    return due + CREW_LIST_TRIES if isinstance(notice, CCNoticeSend) else notice.meeting.datetime


def record_not_sent(notice):
    """Record a meeting notice or crew list as not sent, which its meeting's page then says."""
    if isinstance(notice, CCNoticeSend):
        CCNoticeSend.objects.filter(pk=notice.pk).update(sent_success=False, sent_at=timezone.now())
    else:
        AnnounceSend.objects.create(announce=notice, sent_success=False)


def send_notice(notice):
    """Send a meeting notice, with the meeting's calendar file attached, and log it. Whether it went."""
    email = generate_notice_email(notice)
    email.attach(calendar_part(generate_ics([notice.meeting], None), 'PUBLISH'))
    success = email.send() == 1
    AnnounceSend.objects.create(announce=notice, sent_success=success)
    return success


def send_crew_list(notice):
    """Send a crew list and record when and whether it went."""
    notice.sent_success = generate_notice_cc_email(notice).send() == 1
    notice.sent_at = timezone.now()
    notice.send_at = None
    notice.save()
    return notice.sent_success
