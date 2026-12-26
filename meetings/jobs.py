"""The meetings app's scheduled jobs (``data/jobs.py`` runs them): notices sent at their set time, and the Secretary
nudged when a meeting has no notice a day before it has to go."""
from itertools import chain

from django.urls import reverse
from django.utils import timezone

from data.jobs import each, every
from data.models import ClubDetails
from emails.generators import DefaultLNLEmailGenerator
from events.models import get_host

from . import notices
from .models import CCNoticeSend, Meeting, MeetingAnnounce, clock, day_words


def _claim(model, notice):
    """Take a due notice off the waiting list, so a run cut short can't send it twice. False if another run has it."""
    return bool(model.objects.filter(pk=notice.pk, send_at=notice.send_at).update(send_at=None))


def _too_late(model, notice):
    """A claimed notice past its ``last_try``: recorded as not sent, and the Secretary told, instead of sending it late
    or trying again forever."""
    notices.record_not_sent(notice)
    what, when = ('The meeting notice "%s"' % notice.subject, 'before the meeting started') if model is MeetingAnnounce \
        else ('The crew list', 'within a day of the time set for it')
    DefaultLNLEmailGenerator(
        subject='Not sent: a notice for %s' % notice.meeting.name, to_emails=[ClubDetails.load().secretary_email],
        body="%s for %s wasn't sent %s, so it wasn't sent at all.\n\n%s" % (
            what, notice.meeting.name, when, get_host() + reverse('meetings:detail', args=[notice.meeting_id]))).send()


def _send_due(notice, sender, now):
    """Send one notice whose time has come with ``sender``, and say whether it went. One another run has, or that is
    past its ``last_try``, doesn't go."""
    model, when = type(notice), notice.send_at
    if not _claim(model, notice):
        return False
    if notices.last_try(notice, when) <= now:
        _too_late(model, notice)
        return False
    try:
        return sender(notice)
    except Exception:
        # Back on the list, so the next run tries again.
        model.objects.filter(pk=notice.pk).update(send_at=when)
        raise


@every('send-meeting-notices', minutes=notices.SENT_EVERY)
def send_meeting_notices():
    """Meeting notices and crew lists scheduled for a time that has come are sent, with the events that were ticked."""
    now = timezone.now()
    senders = {MeetingAnnounce: notices.send_notice, CCNoticeSend: notices.send_crew_list}
    # One list of both kinds, so a notice that fails doesn't keep the crew lists waiting for the next run.
    due = chain.from_iterable(model.objects.filter(send_at__lte=now).select_related('meeting') for model in senders)
    sent = each(due, lambda notice: _send_due(notice, senders[type(notice)], now))
    return '%d notice%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''


@every('nudge-meeting-notices', minutes=15)
def nudge_meeting_notices():
    """The Secretary is emailed about a meeting with no notice written or scheduled a day before the notice has to go,
    once per meeting. Only meetings of a type that needs one (``MeetingType.notice_hours``), as the bylaws ask."""
    due = notices.without_notice(Meeting.objects.filter(notice_nudged=False).select_related('meeting_type'),
                                 timezone.now())

    def nudge(meeting):
        if not Meeting.objects.filter(pk=meeting.pk, notice_nudged=False).update(notice_nudged=True):
            return False
        try:
            local = timezone.localtime(meeting.datetime)
            when = '%s at %s' % (day_words(local), clock(local))
            link = get_host() + reverse('meetings:email', args=[meeting.pk])
            DefaultLNLEmailGenerator(
                subject='No notice yet for %s' % meeting.name, to_emails=[ClubDetails.load().secretary_email],
                body="%s is on %s, and no meeting notice has been written or scheduled for it. The bylaws ask for "
                     "one at least %s before.\n\nWrite it: %s" % (
                         meeting.name, when, meeting.meeting_type.notice_words, link)).send()
        except Exception:
            Meeting.objects.filter(pk=meeting.pk).update(notice_nudged=False)
            raise
        return True

    nudged = each(due, nudge)
    return 'Nudged about %d meeting%s.' % (nudged, '' if nudged == 1 else 's') if nudged else ''
