"""Meetings: the meetings themselves, their types and attachments, each term's weekly meetings, and the notices and crew
lists emailed from them."""
import os
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format

import reversion
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django_extensions.db.models import TimeStampedModel

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from events.models import DAYS_OF_WEEK, BaseEvent, get_host, with_2012
from events.visibility import public


def get_default_email():
    """The mailing list ticked *Default* in the admin, where a new meeting notice or crew list goes unless changed,
    or None if no list is ticked."""
    return TargetEmailList.objects.filter(is_default=True).order_by('pk').values_list('pk', flat=True).first()


def notice_events(events):
    """
    The events a meeting notice may list, soonest first: only Public events, since a notice has a web page anyone can
    open, and never a test (#732) or one called off, even one called off whose costs were billed. An event with a bill
    out, or closed, still passes. Used both for the events offered when writing a notice and for the events shown in
    one already sent.
    """
    return public(events).filter(kind__counts_in_stats=True).order_by('datetime_start')


class Meeting(models.Model):
    """A meeting: its type, place, start and length, who came, the agenda, and the open and closed minutes.

    Closed minutes and closed attachments need ``meetings.view_mtg_closed``. One made in bulk from a term's weekly
    meeting remembers it (``term_meeting``), so a change to that row can move the ones not changed by hand.
    """
    icon = 'briefcase'
    datetime = models.DateTimeField(verbose_name="Start time")
    duration = models.DurationField(default=timedelta(hours=1), null=False, blank=False)
    attendance = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True)
    meeting_type = models.ForeignKey('MeetingType', on_delete=models.PROTECT, default=1)
    location = models.ForeignKey('events.Location', on_delete=models.PROTECT, null=True, blank=True)
    agenda = models.TextField(null=True, blank=True)
    minutes = models.TextField(null=True, blank=True)
    minutes_private = models.TextField(verbose_name="Closed minutes", null=True, blank=True)
    term_meeting = models.ForeignKey(
        'TermMeeting', on_delete=models.SET_NULL, null=True, blank=True, related_name='made', editable=False,
        help_text="The term's weekly meeting this was made from, if it was made in bulk (meetings/terms.py).")
    notice_nudged = models.BooleanField(
        default=False, editable=False,
        help_text="The Secretary was told this meeting had no notice (meetings/jobs.py).")

    @property
    def name(self):
        """For example "General Meeting on 2026-09-14"."""
        return "%s Meeting on %s" % (self.meeting_type.name, self.datetime.astimezone(timezone.get_current_timezone()).date())

    @property
    def endtime(self):
        """Start plus duration."""
        return self.datetime + self.duration

    @property
    def has_closed(self):
        """Whether it has closed minutes or closed files. Deleting it then needs ``view_mtg_closed`` too."""
        return bool((self.minutes_private or '').strip()) or self.attachments.filter(private=True).exists()

    cal_kind = 'meeting'  # which of events.cal.KINDS

    def cal_name(self):
        """Title on calendars."""
        return "LNL Meeting - " + self.meeting_type.name

    def cal_desc(self):
        """Meetings have no calendar description."""
        return ""

    def cal_location(self):
        """The room, or nothing."""
        return self.location.name if self.location else ""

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
        return self.name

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

    class Meta:
        verbose_name = 'meeting file'

    def save(self, *args, **kwargs):
        """Remember a new file's name before it is stored under a random one, and cut a title too long for its
        column, keeping the extension."""
        if self.file and not self.file._committed:
            self.original_name = os.path.basename(self.file.name)[:255]
        if len(self.name) > 64:
            stem, ext = os.path.splitext(self.name)
            self.name = stem[:54] + ext[:10]
        super().save(*args, **kwargs)

    @property
    def file_name(self):
        """The name the file downloads as."""
        return self.original_name or os.path.basename(self.file.name)

    def __str__(self):
        return self.name

    def private_file_url(self):
        return reverse('meetings:att-dl', args=[self.meeting_id, self.pk]) if self.meeting_id else ''


delete_files_with_rows(MtgAttachment, 'file')


class MeetingAnnounce(models.Model):
    """A meeting notice: the subject, message, mailing list and the events it lists. One waiting to be sent has
    ``send_at``, and ``added`` is when it was first saved; ``AnnounceSend`` records each time it went out."""
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE)
    events = models.ManyToManyField(BaseEvent, related_name="meetingannouncements", blank=True)
    subject = models.CharField(max_length=128)
    message = models.TextField()
    email_to = models.ForeignKey('TargetEmailList', on_delete=models.PROTECT)
    send_at = models.DateTimeField(
        null=True, blank=True, editable=False,
        help_text="When it is to go out, while it waits. Empty once it is sent.")

    added = models.DateTimeField(auto_now_add=True)
    uuid = models.UUIDField(editable=False, default=uuid.uuid4, blank=True)

    class Meta:
        verbose_name = 'meeting notice'

    @property
    def reverse_ordered_events(self):
        """The events this notice lists, soonest first: only those ``notice_events`` lets through (#732), even on
        notices saved before the pickers left the rest out, since a notice goes to a mailing list and has a public
        web version."""
        return with_2012(notice_events(self.events).select_related('location').prefetch_related(
            'serviceinstance_set__service__category'))

    def __str__(self):
        return self.subject


@reversion.register()
class TargetEmailList(models.Model):
    """A mailing list a notice can go to, such as LNL General Body."""
    name = models.CharField(max_length=16)
    email = models.EmailField()
    is_default = models.BooleanField(
        default=False, verbose_name="Default",
        help_text="New meeting notices and crew lists go to this list unless changed. Ticking one unticks the "
                  "rest.")

    class Meta:
        verbose_name = 'mailing list'

    def __str__(self):
        return "%s (%s)" % (self.name, self.email)

    def save(self, *args, **kwargs):
        """One default: ticking this one takes it from whichever had it."""
        with transaction.atomic():
            if self.is_default:
                for other in TargetEmailList.objects.filter(is_default=True).exclude(pk=self.pk):
                    other.is_default = False
                    other.save()  # one by one, so it is in the history
            super().save(*args, **kwargs)


class AnnounceSend(models.Model):
    """A log of each time a meeting notice was sent, and whether sending worked."""
    announce = models.ForeignKey(MeetingAnnounce, on_delete=models.CASCADE)
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_success = models.BooleanField(default=False, verbose_name="Sent")

    class Meta:
        verbose_name = 'sent meeting notice'

    def __str__(self):
        return str(self.announce)


@reversion.register()
class MeetingType(models.Model):
    """A kind of meeting, such as General or Exec. Archived types are no longer offered. People choose which types
    send them calendar invites. A type with a public name is one the club's website and the welcome email tell people
    about, with its day, time and room from the term's ``TermMeeting``, and has a box of its own in the calendars' Meetings
    menu; the rest share *Other*. Whether its meetings are public on the calendars is ``public_calendar``, apart from
    the public name."""
    name = models.CharField(max_length=32)
    archived = models.BooleanField(default=False)
    public_name = models.CharField(
        max_length=64, blank=True,
        help_text="What the club's website and the welcome email call it, such as General Body Meetings (GBMs). Leave "
                  "it empty for a type only members need to know about.")
    public_order = models.PositiveSmallIntegerField(default=100, help_text="Where it comes in public lists. Lowest first.")
    public_calendar = models.BooleanField(
        default=True, verbose_name="On the public calendar",
        help_text="Its meetings show on the public calendar and in the public calendar feed, with their time and room. "
                  "Untick to keep them to members.")
    notice_hours = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], verbose_name="Hours of notice",
        help_text="How long before each of its meetings the bylaws ask for a notice. The Secretary is reminded a day "
                  "before that. Blank for none.")
    is_gbm = models.BooleanField(
        default=False, verbose_name="The GBM",
        help_text="The general body meeting: a new GBM slide deck is named after the next one. Tick only one type.")

    class Meta:
        ordering = ['public_order', 'name']

    def __str__(self):
        return self.name

    @property
    def notice_words(self):
        """The notice it needs as people say it: 24 hours, 1 hour. Only for a type that needs one."""
        return '%d hour%s' % (self.notice_hours, '' if self.notice_hours == 1 else 's')


@reversion.register()
class TermMeeting(models.Model):
    """When and where one type of meeting is held each week of one term, such as the GBM on Wednesdays at 5 PM in a
    room booked for that term. Set on the Secretary page as soon as the room is booked; the club's website, the welcome
    email and the meeting form read it (``meetings/terms.py``). A row with no room is one whose time is known and whose
    room isn't booked yet."""
    term = models.ForeignKey('events.Term', on_delete=models.CASCADE, related_name='meetings')
    meeting_type = models.ForeignKey(MeetingType, on_delete=models.PROTECT, related_name='term_meetings',
                                     verbose_name="Meeting")
    day = models.IntegerField(choices=DAYS_OF_WEEK)
    start = models.TimeField()
    end = models.TimeField()
    location = models.ForeignKey('events.Location', on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='term_meetings', verbose_name="Room",
                                 help_text="Leave it empty until the room is booked.")

    class Meta:
        verbose_name = 'weekly meeting'
        ordering = ['term__classes_start', 'meeting_type__public_order', 'meeting_type__name']
        constraints = [models.UniqueConstraint(fields=['term', 'meeting_type'], name='one_slot_per_term_and_type')]

    def __str__(self):
        return '%s %s' % (self.term, self.meeting_type)

    def clean(self):
        if self.start and self.end and self.end <= self.start:
            raise ValidationError({'end': "It has to end after it starts."})

    @property
    def when(self):
        """Its day and times as people say them: "Wednesdays, 5 to 6 PM", "Mondays, 11:30 AM to 12:30 PM"."""
        start, end = clock(self.start), clock(self.end)
        if start[-2:] == end[-2:]:
            start = start[:-3]
        return '%ss, %s to %s' % (self.get_day_display(), start, end)

    @property
    def where(self):
        """Its room, or '' until one is booked."""
        return str(self.location) if self.location_id else ''


def clock(moment):
    """A time as people say it: 5 PM, 5:30 PM."""
    hour = moment.hour % 12 or 12
    return '%d%s %s' % (hour, ':%02d' % moment.minute if moment.minute else '', 'AM' if moment.hour < 12 else 'PM')


def day_words(moment):
    """A day as people say it: Wednesday, January 14. Give it a local time."""
    return date_format(moment, 'l, F j')


class CCNoticeSend(models.Model):
    """A crew list notice: the events coming up and their crew chiefs, with an extra message. ``sent_at`` is when it
    was sent, or while it waits for ``send_at``, when it was first saved."""
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="meetingccnotices")
    events = models.ManyToManyField(BaseEvent, related_name="meetingccnoticeevents", blank=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    send_at = models.DateTimeField(
        null=True, blank=True, editable=False,
        help_text="When it is to go out, while it waits. Empty once it is sent.")
    sent_success = models.BooleanField(default=False, verbose_name="Sent")
    uuid = models.UUIDField(editable=False, default=uuid.uuid4, blank=True)

    email_to = models.ForeignKey('TargetEmailList', on_delete=models.PROTECT, default=get_default_email)

    addtl_message = models.TextField(null=True, blank=True, verbose_name="Additional message")

    class Meta:
        verbose_name = 'crew list notice'

    def __str__(self):
        return self.subject

    @property
    def subject(self):
        """The crew list email's subject."""
        return "Lens and Lights crew list for %s" % day_words(timezone.localtime(self.meeting.datetime))

    @property
    def reverse_ordered_events(self):
        """The events this notice lists, soonest first: only those ``notice_events`` lets through (#732), even on
        notices saved before the pickers left the rest out, since a notice goes to a mailing list and has a public
        web version."""
        return with_2012(notice_events(self.events).select_related('location').prefetch_related(
            'occurrences', 'positions__person', 'positions__areas__category'))
