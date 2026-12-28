"""
WPI's terms, calendar notes, an event's parts (each with its own calendar entry), and officers' office hours.
"""
import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.formats import date_format
import reversion

from events.models.basics import get_host
from events.models.event import BaseEvent
from events.models.places import Location
from events.visibility import LISTED, Visibility


class Term(models.Model):
    """One WPI term of one year, with the first and last day of classes from WPI's academic calendar. Typed in once a
    year, on the Terms and meetings page or in the admin, or loaded from a file with ``load_terms``. ``events/terms.py``
    says which term any day counts in (breaks included) and draws the terms and breaks on the calendars.

    ``counts_from`` is only for a year that should be split differently: left empty, a term counts from its first day of
    classes, A from the day after the term before it ends, so orientation is A, and C from January 1, so December stays
    B."""
    LETTERS = (('A', 'A-Term'), ('B', 'B-Term'), ('C', 'C-Term'), ('D', 'D-Term'), ('E1', 'E-Term 1'), ('E2', 'E-Term 2'))
    term = models.CharField(max_length=2, choices=LETTERS)
    year = models.PositiveSmallIntegerField(help_text="The year its classes are in, such as 2026 for B26 or 2027 for C27.")
    classes_start = models.DateField(verbose_name="first day of classes")
    classes_end = models.DateField(verbose_name="last day of classes")
    counts_from = models.DateField(
        null=True, blank=True,
        help_text="Leave empty for the usual rule: from its first day of classes, A from the day after the term before "
                  "it ends, C from January 1. Set it only to split a break differently this year.")

    class Meta:
        ordering = ['classes_start']
        constraints = [models.UniqueConstraint(fields=['term', 'year'], name='unique_term_per_year')]

    def __str__(self):
        return self.code

    @property
    def code(self):
        """How LNL writes it: B26, C27, E1-27."""
        from events.terms import code_of
        return code_of(self.term, self.year)

    def clean(self):
        if self.classes_start and self.classes_end and self.classes_end < self.classes_start:
            raise ValidationError({'classes_end': "The last day of classes can't be before the first."})
        if self.classes_start and self.year and self.classes_start.year != self.year:
            raise ValidationError({'year': "Its classes start in %d." % self.classes_start.year})
        if self.counts_from and self.classes_start and self.counts_from > self.classes_start:
            raise ValidationError({'counts_from': "It has to count from its first day of classes or earlier."})
        if self.counts_from and self.classes_start:
            # A day counts in one term only, and a day of classes is its own term's (events/terms.py).
            before = Term.objects.filter(classes_start__lt=self.classes_start).exclude(pk=self.pk) \
                .order_by('-classes_start').first()
            if before is not None and self.counts_from <= before.classes_end:
                raise ValidationError({'counts_from': "%s has classes until %s, so it has to count from a later day."
                                       % (before.code, date_format(before.classes_end, 'F j, Y'))})


@reversion.register()
class CalendarNote(models.Model):
    """Something for calendars that isn't an event, such as a WPI academic day. It is never in an event list, the
    stats or finance. Added from the Calendar page (``views/notes.py``) or the admin, which can copy a year's notes
    forward."""
    title = models.CharField(max_length=128)
    start = models.DateField()
    end = models.DateField(help_text="The last day, the same as the first for a single day.")
    audience = models.CharField(
        max_length=10, default=Visibility.PUBLIC,
        choices=[(value, label) for value, label in Visibility.choices if value != Visibility.INVOLVED])

    class Meta:
        ordering = ['start', 'title']

    def __str__(self):
        return self.title

    def clean(self):
        if self.start and self.end and self.end < self.start:
            raise ValidationError({'end': "The last day can't be before the first."})
        if self.end and self.end.year == datetime.MAXYEAR:  # it has no day after it, for ``cal_end``
            raise ValidationError({'end': "Check the year."})

    @classmethod
    def for_user(cls, user):
        """The notes this person sees on calendars."""
        return cls.objects.all() if user.has_perm('events.view_hidden_event') \
            else cls.objects.filter(audience__in=LISTED)

    # What events/cal.py reads (see BaseEvent's cal_* methods). Plain dates make an all-day entry, whose end is the
    # day after the last one. On calendars a note is an academic date, as WPI's terms are (cal.KINDS).
    cal_kind = 'academic'

    def cal_name(self):
        return self.title

    def cal_desc(self):
        return ''

    def cal_location(self):
        return ''

    def cal_start(self):
        return self.start

    def cal_end(self):
        return self.end + datetime.timedelta(days=1)

    def cal_link(self):
        return get_host()

    def cal_guid(self):
        return 'calendarnote' + str(self.id) + '@lnldb'


class EventOccurrence(models.Model):
    """One part of an event that has several, such as a rehearsal or a second night, with its own times and its own
    calendar entry (unless ``display_on_cal`` is off)."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='occurrences')
    name = models.CharField(max_length=64)
    start = models.DateTimeField()
    end = models.DateTimeField()
    location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                 help_text="Only if it isn't where the event is.")
    display_on_cal = models.BooleanField("On the calendar", default=True)

    # Calendar entry for this part (see BaseEvent's cal_* methods).
    cal_kind = 'part'

    def cal_name(self):
        """Title on calendars: the part's name and the event's."""
        return f'{self.name} for {self.event.cal_name()}'

    def cal_desc(self):
        """The event's calendar description."""
        return self.event.cal_desc()

    def cal_location(self):
        """Its own location, or the event's."""
        return self.location or self.event.location

    def cal_start(self):
        """When this part starts."""
        return self.start

    def cal_end(self):
        """When this part ends."""
        return self.end

    def cal_link(self):
        """Link to the event's page."""
        return self.event.cal_link()

    def cal_guid(self):
        """Calendar ID for this part."""
        return 'eventoccurrence' + str(self.id) + '@lnldb'

    def __str__(self):
        return f'{self.name} for {self.event.event_name}'

    class Meta:
        ordering = ('start',)


DAYS_OF_WEEK = (
    (0, 'Sunday'),
    (1, 'Monday'),
    (2, 'Tuesday'),
    (3, 'Wednesday'),
    (4, 'Thursday'),
    (5, 'Friday'),
    (6, 'Saturday')
)


class OfficeHour(models.Model):
    """One weekly office hours slot for an officer, in one term. It shows on the calendars and the club's website (through
    the API) only on its term's days of classes, and only while its officer is on exec (``events/office_hours.py``). One
    with no term never shows."""
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    term = models.ForeignKey(Term, on_delete=models.PROTECT, null=True, blank=True, related_name='office_hours')
    day = models.IntegerField(choices=DAYS_OF_WEEK)
    hour_start = models.TimeField(auto_now=False, auto_now_add=False, verbose_name="Start time")
    hour_end = models.TimeField(auto_now=False, auto_now_add=False, verbose_name="End time")
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="office_hours")

    def __str__(self):
        return '%s - %s%s' % (self.officer.get_full_name(), self.get_day_display(), ', %s' % self.term if self.term else '')

    @property
    def get_day(self):
        """The day's name, for example Monday."""
        return self.get_day_display()

    class Meta:
        permissions = (
            ('manage_hours', 'Manage Office Hours'),
        )
        verbose_name = "office hour"
