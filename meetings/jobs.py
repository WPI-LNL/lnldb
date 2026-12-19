"""The meetings app's scheduled jobs (``data/jobs.py`` runs them): notices sent at their set time, and the Secretary
nudged when a meeting has no notice 48 hours before it."""
import datetime

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from data.jobs import each, every
from emails.generators import DefaultLNLEmailGenerator
from events.models import get_host

from . import notices
from .models import AnnounceSend, CCNoticeSend, Meeting, MeetingAnnounce, _clock

NUDGE_BEFORE = datetime.timedelta(hours=48)


def _claim(model, notice):
    """Take a due notice off the waiting list, so a run cut short can't send it twice. False if another run has it."""
    return bool(model.objects.filter(pk=notice.pk, send_at=notice.send_at).update(send_at=None))


def _too_late(model, notice):
    """A claimed notice whose meeting has started: recorded as not sent, and the Secretary told, instead of sending
    it late or trying again for ever."""
    if model is MeetingAnnounce:
        AnnounceSend.objects.create(announce=notice, sent_success=False)
        what = 'The meeting notice "%s"' % notice.subject
    else:
        model.objects.filter(pk=notice.pk).update(sent_success=False, sent_at=timezone.now())
        what = 'The crew list'
    DefaultLNLEmailGenerator(
        subject='Not sent: a notice for %s' % notice.meeting.name, to_emails=[settings.EMAIL_TARGET_S],
        body="%s for %s wasn't sent before the meeting started, so it wasn't sent at all.\n\n%s" % (
            what, notice.meeting.name, get_host() + reverse('meetings:detail', args=[notice.meeting_id]))).send()


@every('send-meeting-notices', minutes=15)
def send_meeting_notices():
    """Meeting notices and crew lists scheduled for a time that has come are sent, with the events that were ticked."""
    now = timezone.now()

    def send(model, sender):
        def one(notice):
            when = notice.send_at
            if not _claim(model, notice):
                return False
            if notice.meeting.datetime <= now:
                _too_late(model, notice)
                return False
            try:
                return sender(notice)
            except Exception:
                # Back on the list, so the next run tries again.
                model.objects.filter(pk=notice.pk).update(send_at=when)
                raise
        return one

    sent = each(MeetingAnnounce.objects.filter(send_at__lte=now).select_related('meeting'),
                send(MeetingAnnounce, notices.send_notice))
    sent += each(CCNoticeSend.objects.filter(send_at__lte=now).select_related('meeting'),
                 send(CCNoticeSend, notices.send_crew_list))
    return '%d notice%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''


@every('nudge-meeting-notices', minutes=15)
def nudge_meeting_notices():
    """The Secretary is emailed about a meeting 48 hours away with no notice written or scheduled, once per meeting.
    Only meetings of a type that needs 24 hours' notice (General and Exec), as the bylaws ask."""
    now = timezone.now()
    due = Meeting.objects.filter(datetime__gt=now, datetime__lte=now + NUDGE_BEFORE, notice_nudged=False,
                                 meetingannounce__isnull=True, meeting_type__notice_required=True)

    def nudge(meeting):
        if not Meeting.objects.filter(pk=meeting.pk, notice_nudged=False).update(notice_nudged=True):
            return False
        try:
            local = timezone.localtime(meeting.datetime)
            when = '%s at %s' % (date_format(local, 'l, F j'), _clock(local))
            link = get_host() + reverse('meetings:email', args=[meeting.pk])
            DefaultLNLEmailGenerator(
                subject='No notice yet for %s' % meeting.name, to_emails=[settings.EMAIL_TARGET_S],
                body="%s is on %s, and no meeting notice has been written or scheduled for it. The bylaws ask for "
                     "one at least 24 hours before.\n\nWrite it: %s" % (meeting.name, when, link)).send()
        except Exception:
            Meeting.objects.filter(pk=meeting.pk).update(notice_nudged=False)
            raise
        return True

    nudged = each(due, nudge)
    return 'Nudged about %d meeting%s.' % (nudged, '' if nudged == 1 else 's') if nudged else ''
