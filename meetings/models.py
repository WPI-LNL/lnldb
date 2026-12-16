"""Meetings: the meetings themselves, their attachments, and the notices and crew lists emailed from them."""
import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls.base import reverse
from django.utils import timezone

from django_extensions.db.models import TimeStampedModel

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from events.models import BaseEvent, get_host
from events.visibility import public


def get_default_email():
    """The LNL News list, made if it doesn't exist yet: where a crew list notice goes unless told otherwise."""
    qs = TargetEmailList.objects.filter(email="lnlnews@wpi.edu")
    if not qs.exists():
        email = TargetEmailList(name="LNL News", email="lnlnews@wpi.edu")
        email.save()
    else:
        email = qs.first()
    return email.pk


# An idea never built: a through model on Meeting.attendance, to let chosen attendees see closed minutes.
# class MeetingAttendee(models.Model):
#     meeting = models.ForeignKey('Meeting')
#     attendee = models.ForeignKey(User)
#     closed_privy = models.BooleanField(default=False)
#
#     class Meta:
#         unique_together = ('meeting', 'attendee')
#         db_table = 'meetings_meeting_attendance'


def notice_events(events):
    """
    The events a meeting notice may list, soonest first: only Public events, since a notice has a web page anyone can open, and never a test (#732). Used both
    for the events offered when writing a notice and for the events shown in one already sent.
    """
    return public(events).filter(kind__counts_in_stats=True).order_by('datetime_start')


class Meeting(models.Model):
    """A meeting: its type, place, start and length, who came, the agenda, and the open and closed minutes.

    Closed minutes and closed attachments need ``meetings.view_mtg_closed``.
    """
    icon = 'briefcase'
    datetime = models.DateTimeField(verbose_name="Start Time")
    duration = models.DurationField(default=timedelta(hours=1), null=False, blank=False)
    attendance = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True)
    meeting_type = models.ForeignKey('MeetingType', on_delete=models.PROTECT, default=1)
    location = models.ForeignKey('events.Location', on_delete=models.PROTECT, null=True, blank=True)
    agenda = models.TextField(null=True, blank=True)
    minutes = models.TextField(null=True, blank=True)
    minutes_private = models.TextField(verbose_name="Closed Minutes", null=True, blank=True)

    @property
    def name(self):
        """For example "General Meeting on 2026-09-14"."""
        return "%s Meeting on %s" % (self.meeting_type.name, self.datetime.astimezone(timezone.get_current_timezone()).date())

    @property
    def endtime(self):
        """Start plus duration."""
        return self.datetime + self.duration

    cal_kind = 'meeting'  # which of events.cal.KINDS

    def cal_name(self):
        """Title on calendars."""
        return "LNL Meeting - " + self.meeting_type.name

    def cal_desc(self):
        """Meetings have no calendar description."""
        return ""

    def cal_location(self):
        """The room, or nothing."""
        if self.location:
            return self.location.name
        else:
            return ""

    def cal_start(self):
        """Start time on calendars."""
        return self.datetime

    def cal_end(self):
        """End time on calendars."""
        return self.datetime + self.duration

    def cal_link(self):
        """Link to the meeting's page."""
        return get_host() + reverse('meetings:detail', args=[self.id])

    def cal_guid(self):
        """Calendar ID, so an updated invite replaces the old entry."""
        return "mtg" + str(self.id) + "@lnldb"

    def get_absolute_url(self):
        return reverse('meetings:detail', args=[self.id])

    def __str__(self):
        return "Meeting for %s" % self.datetime.astimezone(timezone.get_current_timezone()).date()

    class Meta:
        ordering = ('-datetime',)
        permissions = (("view_mtg", "See all meeting info"),
                       ("edit_mtg", "Edit all meeting info"),
                       ("view_mtg_attendance", "See meeting attendance"),
                       ("list_mtgs", "List all meetings"),
                       ("create_mtg", "Create a meeting"),
                       ("send_mtg_notice", "Send meeting notices manually"),
                       ("view_mtg_closed", "See closed meeting info"))


def mtg_attachment_file_name(instance, filename):
    """Where an attachment is stored: ``meeting_uploads/<meeting id>/<random name>``. The name it was uploaded under
    is kept in ``original_name``."""
    return '/'.join(['meeting_uploads', str(instance.meeting.pk), random_file_name(filename)])


class MtgAttachment(TimeStampedModel):
    """A file on a meeting. ``private`` files are closed: only people who may see closed minutes can open them.

    Every meeting file, open or closed, is sent by ``meetings:att-dl``, which checks who is asking. ``name`` is the
    title the meeting page shows."""
    icon = 'paperclip'
    name = models.CharField(max_length=64, null=False, blank=False)
    file = PrivateFileField(upload_to=mtg_attachment_file_name, blank=False, null=False)
    original_name = models.CharField(max_length=255, blank=True, default="", editable=False,
                                     help_text="The file's name when it was uploaded. Empty on older files, which are "
                                               "stored under that name.")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, editable=False, null=False)
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name='attachments', null=True)
    private = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        """Remember a new file's name before it is stored under a random one."""
        if self.file and not self.file._committed:
            self.original_name = os.path.basename(self.file.name)[:255]
        super().save(*args, **kwargs)

    @property
    def file_name(self):
        """The name the file downloads as."""
        return self.original_name or os.path.basename(self.file.name)

    def private_file_url(self):
        return reverse('meetings:att-dl', args=[self.meeting_id, self.pk]) if self.meeting_id else ''


delete_files_with_rows(MtgAttachment, 'file')


class MeetingAnnounce(models.Model):
    """A meeting notice as sent: the subject, message, mailing list and the events it lists."""
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE)
    events = models.ManyToManyField(BaseEvent, related_name="meetingannouncements", blank=True)
    subject = models.CharField(max_length=128)
    message = models.TextField()
    email_to = models.ForeignKey('TargetEmailList', on_delete=models.PROTECT)

    added = models.DateTimeField(auto_now_add=True)
    uuid = models.UUIDField(editable=False, default=uuid.uuid4, blank=True)

    @property
    def reverse_ordered_events(self):
        """The events this notice lists, soonest first. Sensitive and test events are never listed (#732), even
        on notices saved before the pickers left them out: a notice goes to a mailing list and has a public web
        version."""
        return notice_events(self.events)


class TargetEmailList(models.Model):
    """A mailing list a notice can go to, such as LNL News."""
    name = models.CharField(max_length=16)
    email = models.EmailField()

    def __str__(self):
        return "%s (%s)" % (self.name, self.email)


class AnnounceSend(models.Model):
    """A log of each time a meeting notice was sent, and whether sending worked."""
    announce = models.ForeignKey(MeetingAnnounce, on_delete=models.CASCADE)
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_success = models.BooleanField(default=False)


class MeetingType(models.Model):
    """A kind of meeting, such as General or Exec. Archived types are no longer offered. People choose which types
    send them calendar invites."""
    name = models.CharField(max_length=32)
    archived = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class CCNoticeSend(models.Model):
    """A crew list notice as sent: the events coming up and their crew chiefs, with an extra message."""
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="meetingccnotices")
    events = models.ManyToManyField(BaseEvent, related_name="meetingccnoticeevents", blank=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_success = models.BooleanField(default=False)
    uuid = models.UUIDField(editable=False, default=uuid.uuid4, blank=True)

    email_to = models.ForeignKey('TargetEmailList', on_delete=models.PROTECT, default=get_default_email)

    addtl_message = models.TextField(null=True, blank=True, verbose_name="Additional Message")

    @property
    def subject(self):
        """The crew list email's subject."""
        return "Lens and Lights Crew List for %s" % self.meeting.datetime.date()

    @property
    def reverse_ordered_events(self):
        """The events this notice lists, soonest first. Sensitive and test events are never listed (#732), even
        on notices saved before the pickers left them out: a notice goes to a mailing list and has a public web
        version."""
        return notice_events(self.events)
