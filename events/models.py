"""Events: what LNL is asked to do, and everything recorded about doing it.

An event is a ``BaseEvent`` row with one of two subclasses, through django-polymorphic:

- ``Event2019`` is every event made since the 2019 price list. Its services are ``ServiceInstance`` rows, and it is
  priced from a ``Pricelist`` with extras, fees, discounts and rentals.
- ``Event`` (shown as "2012 Event") is the model before that. It is kept only so old events still open; nothing makes
  new ones. Its services are three fixed foreign keys (``lighting``, ``sound``, ``projection``) plus ``otherservices``.

``BaseEvent.objects`` returns the subclass, so code that reads an event usually doesn't need to know which one it has.
Code that only works for one (pricing, the Workday fields, check-in) checks ``isinstance(event, Event2019)``.

Around the event: clients (``Organization``), places (``Building``, ``Location``), crew (``Position``),
hours (``Hours``), check-in (``CrewAttendanceRecord``), crew chief reports (``CCReport``), attachments, quotes,
the post-event survey, and officers' office hours. Bills are in ``finance`` (``finance.models``), which reads these
models; see ``docs/plans/events-overhaul-dependencies.md`` before changing them.
"""
import datetime
import decimal
import hashlib
import os
from urllib.parse import urlsplit

from django import forms
# noinspection PyUnresolvedReferences
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinLengthValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Count, Q, prefetch_related_objects
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format, time_format
from polymorphic.models import PolymorphicManager, PolymorphicModel
import reversion

from data.phones import tidy
from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from events.states import AGREED, LOCKED, OFF, PATH, SETTLED, UNDECIDED, State
from events.visibility import LISTED, Visibility
from helpers.settings_row import SettingsRow

AGREEMENT_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Strongly disagree'),
    (1, 'Disagree'),
    (2, 'Neither agree nor disagree'),
    (3, 'Agree'),
    (4, 'Strongly agree'),
)

EXCELLENCE_CHOICES = (
    (-1, 'Not applicable'),
    (0, 'Poor'),
    (1, 'Fair'),
    (2, 'Good'),
    (3, 'Very good'),
    (4, 'Excellent'),
)


def fund_name(record):
    """The Workday fund an event or a client pays from, in words. The funds are rows in the admin (``finance.WorkdayFund``),
    and records keep the number."""
    from finance.models import workday_fund_name
    return workday_fund_name(record.workday_fund)


def get_host():
    """The site's address, for links in calendar files and emails: what ``get_base_url`` gives an email's template."""
    from data.templatetags.lnldb_tags import get_base_url
    return get_base_url({})


def rows_of(relation, *related):
    """A relation's rows, such as ``event.positions``: those the page loaded with it (a prefetch), else one query that
    loads ``related`` too. For a property read both on one event and on a page of them."""
    return relation.all() if loaded(relation) is not None else relation.select_related(*related)


def loaded(relation):
    """The rows of a relation, such as ``event.positions``, that the page loaded with it (a prefetch), as a list. None
    when it didn't, so the caller can ask the database for just what it needs."""
    # Django keeps a prefetch here and offers no public way to ask, so this line is the only one that reads it
    return relation.all()._result_cache


def keep_last_purpose(row):
    """For ``clean`` on a row the site finds by its ``purpose``, whatever it is called: the last row with a purpose keeps
    it. Several may have the same one."""
    others = type(row).objects.exclude(pk=row.pk)
    had = type(row).objects.filter(pk=row.pk).values_list('purpose', flat=True).first()
    if had and had != row.purpose and not others.filter(purpose=had).exists():
        raise ValidationError({'purpose': 'One %s has to have "%s". Give it to another %s first.' % (
            row._meta.verbose_name, row.Purpose(had).label, row._meta.verbose_name)})


def has_row(relation, **values):
    """Whether a relation, such as ``event.positions``, has a row with these values (``person_id=user.pk``): answered
    from the rows the page loaded with it, else by asking the database for just that. A value of None matches nothing:
    it is somebody with no account, who must never be taken for a wanted row's missing person."""
    if None in values.values():
        return False
    rows = loaded(relation)
    if rows is None:
        return relation.filter(**values).exists()
    return any(all(getattr(row, name) == value for name, value in values.items()) for row in rows)


class OptimizedEventManager(PolymorphicManager):
    """``Event.objects``: loads the three 2012 service levels in the same query."""

    def get_queryset(self):
        return super().get_queryset()\
                                                 .select_related('lighting')\
                                                 .select_related('sound')\
                                                 .select_related('projection')


class EventKind(models.Model):
    """What sort of calendar item an event is: Event, Film, Rental, Internal, Placeholder, Test / Joke.

    The list is edited in the admin, so code reads the boxes and never a kind's name. Where code has to pick a kind
    itself, it asks for the one with the right ``purpose``.
    """
    class Purpose(models.TextChoices):
        DEFAULT = 'default', 'New events start as this kind'
        FILM = 'film', "The bulk film form makes these, and they count as films shown"
        NOT_OURS = 'not-ours', "Events LNL turned out not to be doing become this kind"
        TEST = 'test', "Tests and jokes. Editing one notifies nobody"

    name = models.CharField(max_length=32, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered for new events. Untick a kind instead of deleting it.")
    purpose = models.CharField(max_length=16, choices=Purpose.choices, blank=True,
                               help_text="What the site itself uses this kind for, if anything. One kind for each.")

    billable = models.BooleanField(default=True, help_text="Can have charges, quotes and invoices.")
    needs_crew = models.BooleanField(default=True, help_text="Listed where crew chiefs are found and assigned.")
    client_facing = models.BooleanField(default=True, help_text="The client gets the survey after it.")
    checkin_allowed = models.BooleanField("Check-in allowed", default=True, help_text="Crew can check in to it.")
    counts_for_activity = models.BooleanField(default=True, help_text="Its hours count toward member activation.")
    times_required = models.BooleanField(default=True, help_text="Confirming one without its times warns.")
    counts_in_stats = models.BooleanField(default=True, help_text="Counts in finance's figures and the club's stats.")
    needs_cc_report = models.BooleanField("Needs a crew chief report", default=True, help_text="Its crew chiefs owe a report.")
    priced_by_gear = models.BooleanField(
        default=False, verbose_name="Rents out LNL's gear",
        help_text="No services: each line of its pull list has a price, which is what it is quoted and billed for, and "
                  "is ticked Out and Back. Its page has no Crew, Reports, Resources or Survey tabs, and no survey is "
                  "sent.")
    subtype_required = models.BooleanField(
        default=False, verbose_name="Needs a sub-type",
        help_text="A new event of this kind, or one changed to it, must choose one of its sub-types, so something that "
                  "fits none of them (a film shown for members) goes under another kind. Events saved before keep "
                  "saving without one.")
    quote_terms = models.TextField(
        blank=True, verbose_name="terms on quotes and bills",
        help_text="Printed under the total on every estimate, quote and bill for this kind, such as who answers for "
                  "lost or damaged gear.")
    default_visibility = models.CharField(
        max_length=10, choices=Visibility.choices, default=Visibility.MEMBERS,
        help_text="Who can see one of these once it is confirmed, unless an officer chooses otherwise.")

    default_location = models.ForeignKey('Location', on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='+', help_text="Filled in on a new event of this kind.")
    default_start = models.TimeField(null=True, blank=True, help_text="Filled in on a new event of this kind.")
    default_end = models.TimeField(null=True, blank=True, help_text="Filled in on a new event of this kind.")
    default_payer = models.ForeignKey('Organization', on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+', help_text="Filled in on a new event of this kind.")
    default_lnl_own = models.BooleanField(
        default=False, verbose_name="Starts as LNL's own event",
        help_text="New events of this kind start with \"LNL's own event\" ticked.")
    default_lnl_contact_position = models.ForeignKey(
        'accounts.Officer', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Default LNL contact",
        help_text="Whoever holds this position, or stands in for it, becomes the LNL contact on a new event of this "
                  "kind.")

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    def clean(self):
        had = EventKind.objects.filter(pk=self.pk).values_list('purpose', flat=True).first()
        if had and had != self.purpose:
            raise ValidationError({'purpose': 'One kind has to have "%s". Choose it on the kind that should have it, '
                                              'and it moves there from this one.' % self.Purpose(had).label})

    def save(self, *args, **kwargs):
        """One kind for each purpose: giving it to this one takes it from whichever had it."""
        with transaction.atomic():
            if self.purpose:
                EventKind.objects.filter(purpose=self.purpose).exclude(pk=self.pk).update(purpose='')
            super().save(*args, **kwargs)

    @classmethod
    def for_purpose(cls, purpose):
        """The kind the site uses for something, or None if the admin has none marked for it."""
        return cls.objects.filter(purpose=purpose).first()

    def default_lnl_contact(self):
        """Who a new event of this kind is given to, or None."""
        return self.default_lnl_contact_position.acting() if self.default_lnl_contact_position else None

    @property
    def stands_out(self):
        """True for any kind but the ordinary one, so lists can name it."""
        return self.purpose != self.Purpose.DEFAULT


class EventSubtype(models.Model):
    """A finer sort within a kind, such as training, setup or strike for an internal event. Edited in the admin."""
    kind = models.ForeignKey(EventKind, on_delete=models.CASCADE, related_name='subtypes')
    name = models.CharField(max_length=32)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered for new events.")
    default_visibility = models.CharField(
        max_length=10, choices=Visibility.choices, blank=True,
        help_text="Who can see one of these once it is confirmed. Empty follows the kind.")

    class Meta:
        ordering = ['kind__order', 'order', 'name']
        constraints = [models.UniqueConstraint(fields=['kind', 'name'], name='unique_subtype_name_per_kind')]

    def __str__(self):
        return self.name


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


@reversion.register()
class Program(models.Model):
    """A set of groups and events that belong together, such as New Student Orientation or a term's films. It only holds
    them: it is never staffed, billed, reviewed or checked in to, and has no status of its own (``events/groups.py``)."""
    name = models.CharField(max_length=128)
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    verbose_name="LNL contact", related_name='programs')
    default_payer = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='+', help_text='Filled in on new events under it.')
    notes = models.TextField(blank=True)
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_on', 'name']
        verbose_name = 'event program'  # beside "event group" in the admin

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('events:program', args=[self.pk])


def picture_name(instance, filename):
    """Where an event's or a group's picture is stored, for crew chief calls and the GBM slides:
    ``eventuploads/pictures/<random name>``, among the private folders ``manage.py private_files`` moves."""
    return '/'.join(['eventuploads', 'pictures', random_file_name(filename)])


@reversion.register()
class EventGroup(models.Model):
    """Events that share a payer, and usually a place, rig and crew: the shows of one weekend, with their setup and
    strike. They are reviewed together and billed on one multi-bill. Shared costs go on one of its events, because a
    group has no charges of its own. ``events/groups.py`` has the rules."""
    name = models.CharField(max_length=128)
    program = models.ForeignKey(Program, on_delete=models.PROTECT, null=True, blank=True, related_name='groups')
    payer = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                              help_text="Pays for every event in the group. A show with another payer goes elsewhere.")
    lnl_own = models.BooleanField("LNL's own events", default=False, help_text="Nobody is billed for any of them.")
    location = models.ForeignKey('Location', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                 help_text="Where its events are, unless one says otherwise.")
    notes = models.TextField(blank=True)
    reviewed_on = models.DateTimeField(null=True, blank=True, editable=False)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    editable=False, related_name='+')
    created_on = models.DateTimeField(auto_now_add=True)
    picture = PrivateFileField(upload_to=picture_name, blank=True,
                               help_text="Shown on its crew chief call card and its GBM slide.")
    one_survey = models.BooleanField(
        "One survey for the whole group", default=True,
        help_text="Each requester gets one survey about all its events, once the last is over, instead of one for each.")
    survey_sent = models.BooleanField(default=False, editable=False,
                                      help_text="The group's one survey has been sent (events.surveys).")

    class Meta:
        ordering = ['-created_on', 'name']

    def __str__(self):
        return self.name

    @property
    def full_name(self):
        """"Program: Group", or only the group's name when it has no program, for where a group is named away from its
        program. Load ``program`` with a list of them."""
        return f"{self.program}: {self.name}" if self.program_id else self.name

    def get_absolute_url(self):
        return reverse('events:group', args=[self.pk])

    def private_file_url(self):
        return reverse('events:group-picture', args=[self.pk])

    @property
    def is_billed(self):
        """Whether a multi-bill covers any of its events."""
        return self.events.filter(multibillings__isnull=False).exists()

    def forget_review(self):
        """It has to be reviewed again, because an event's review was undone or an event joined. Returns whether it had
        been."""
        had = self.reviewed_on is not None
        if had:
            self.reviewed_on = self.reviewed_by = None
            self.save()
        return had


@reversion.register(follow=['extrainstance_set', 'arbitraryfees'])
class BaseEvent(PolymorphicModel):
    """What every event has, whichever model it is: name, client, contact, place, times, flags and status.

    ``Event2019`` and the 2012 ``Event`` both inherit it. It holds the parts of the 2012 model that the 2019 model
    kept; what the 2019 model dropped stays on ``Event``. Everything that points at an event (crew chiefs, hours,
    reports, attachments, bills) points at ``BaseEvent``, so it works for both.

    ``state`` is where the event stands (``events/states.py``), and only ``events.workflow.move`` changes it.
    ``approved``, ``reviewed``, ``closed`` and ``cancelled`` answer from it, and ``status`` is the word pages show, which
    also says where the bill is. Who changed it and when is in the status log (``StatusChange``). Subclasses must
    implement ``eventservices``, ``categories`` and ``eventcount``.

    ``kind`` and ``visibility`` say what it is and who can see it (``events/visibility.py``).
    """
    kind = models.ForeignKey(EventKind, on_delete=models.PROTECT, related_name='events')
    subtype = models.ForeignKey(EventSubtype, on_delete=models.PROTECT, null=True, blank=True, related_name='events')
    visibility = models.CharField(max_length=10, choices=Visibility.choices, default=Visibility.OFFICERS, db_index=True,
                                  help_text="Who can see the event, besides the people working on it and its client.")
    visibility_by_hand = models.BooleanField(
        default=False, editable=False,
        help_text="An officer chose the visibility, so confirming the event doesn't change it.")

    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='submitter')
    submitted_ip = models.GenericIPAddressField(max_length=16)
    submitted_on = models.DateTimeField(auto_now_add=True, db_index=True)

    event_name = models.CharField(max_length=128, db_index=True)
    group = models.ForeignKey(EventGroup, on_delete=models.PROTECT, null=True, blank=True, related_name='events')
    program = models.ForeignKey(Program, on_delete=models.PROTECT, null=True, blank=True, related_name='events',
                                help_text="For an event in a group, the group's.")
    copied_from = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                    related_name='copies')
    rescheduled = models.BooleanField(default=False, editable=False,
                                      help_text="It replaces the event it was copied from, which was called off.")
    description = models.TextField(null=True, blank=True)
    location = models.ForeignKey('Location', on_delete=models.PROTECT)
    # Pages call these three the requester (a person), the clients and the payer.
    contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="Requester", related_name="contact")
    lnl_contact = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, verbose_name="LNL contact", related_name="lnl_contact")
    org = models.ManyToManyField('Organization', blank=True, verbose_name="Client", related_name='events')
    billing_org = models.ForeignKey('Organization', on_delete=models.PROTECT, null=True, blank=True, verbose_name="Payer", related_name="billedevents")
    category_override = models.ForeignKey(
        'ClientCategory', on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name='+',
        verbose_name='counts as', help_text="The category this one event counts under, over its client's.")
    category_reason = models.CharField(max_length=200, blank=True, editable=False, verbose_name='why it counts as that')
    lnl_own = models.BooleanField(
        "LNL's own event", default=False,
        help_text="LNL is putting this on itself, so nobody is billed, whatever client it is on.")

    datetime_setup_complete = models.DateTimeField(
        "setup complete by", null=True, blank=True, help_text="Only when the client gave a real deadline.")
    datetime_start = models.DateTimeField(db_index=True)
    datetime_end = models.DateTimeField()
    time_unknown = models.BooleanField(
        "time not known yet", default=False,
        help_text="The date is known but the times aren't. The start and end are then the whole day.")
    # Posting for stagehands is never needed: anyone can sign up on any event (docs/plans/crew-posting.md, P7)
    wants_stagehands = models.BooleanField(
        "post for stagehands", default=False,
        help_text="Lists the event under Stagehands wanted on Crew wanted.")
    stagehands_wanted = models.PositiveSmallIntegerField(
        "how many", null=True, blank=True,
        help_text="It comes off Crew wanted once this many have signed up. Leave it empty for any number.")

    internal_notes = models.TextField(null=True, blank=True, help_text="Notes that the client and general body should never see.")
    billed_in_bulk = models.BooleanField(default=False, db_index=True,
            help_text='Billed later with other events, on one invoice.')

    state = models.CharField("status", max_length=10, choices=State.choices, default=State.REQUESTED, db_index=True,
                             editable=False)
    costs_billed = models.BooleanField(
        default=False, editable=False,
        help_text="Canceled, but some costs are still owed, so it was reviewed and billed. It still counts as "
                  "canceled everywhere but in billing.")

    cancelled_reason = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.event_name

    def get_absolute_url(self):
        return reverse('events:detail', args=[self.pk])

    @property
    def default_visibility(self):
        """Who can see the event once it is confirmed, unless an officer chooses: its sub-type's setting, or its
        kind's."""
        return (self.subtype.default_visibility if self.subtype else '') or self.kind.default_visibility

    def set_visibility(self, visibility):
        """An officer choosing who can see the event. It stays that way when the event is confirmed."""
        self.visibility = visibility
        self.visibility_by_hand = True

    def publish(self):
        """Move to the default visibility, as confirming does, unless an officer chose one."""
        if not self.visibility_by_hand:
            self.visibility = self.default_visibility

    def follow_kind(self, was=None):
        """Who can see it after its kind or sub-type changed, unless an officer chose. One LNL isn't doing shows to whoever
        its kind says whatever its status, so that it reaches the calendar. Any other waits until it is confirmed, and so
        does one that turns out to be LNL's after all (``was`` is the kind it had)."""
        if self.approved or self.kind.purpose == EventKind.Purpose.NOT_OURS:
            self.publish()
        elif was is not None and was.purpose == EventKind.Purpose.NOT_OURS and not self.visibility_by_hand:
            self.visibility = Visibility.OFFICERS

    def _settle_times(self):
        """While the times aren't known, the stored ones are the whole day, so the date and the times can't disagree and
        every filter by date still finds the event."""
        if self.time_unknown:
            start, end = timezone.localtime(self.datetime_start), timezone.localtime(self.datetime_end)
            self.datetime_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
            self.datetime_end = end.replace(hour=23, minute=59, second=0, microsecond=0)

    def _settle_group(self):
        """An event in a group always has the group's program and payer. One that is closed or called off keeps the payer it
        had then."""
        if self.group_id:
            self.program_id = self.group.program_id
            if self.state not in SETTLED and (self.group.payer_id or self.group.lnl_own):
                self.billing_org_id = self.group.payer_id

    def save(self, *args, **kwargs):
        self._settle_times()
        self._settle_group()
        if self.kind_id is None:
            self.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = {*kwargs['update_fields'], 'program', 'billing_org'}
        super().save(*args, **kwargs)

    # The status in the words pages ask for. They can't be set: ``events.workflow.move`` changes the status.
    @property
    def approved(self):
        """LNL has agreed to do it, or did."""
        return self.state in AGREED

    @property
    def reviewed(self):
        """Reviewed for billing, whether or not it has closed since."""
        return self.state in (State.REVIEWED, State.CLOSED)

    @property
    def closed(self):
        """Takes no more changes, except hours and reports."""
        return self.state in LOCKED

    @property
    def cancelled(self):
        """Called off, including one whose costs were billed anyway."""
        return self.state in OFF or self.costs_billed

    def change_to(self, *states):
        """The status log's latest entry that brought the event forward to one of these statuses, for who did it and when,
        or None. Going back to one, such as reopening a closed event, isn't it. Prefetch ``status_changes`` to ask many
        events."""
        def forward(change):
            if change.to_state in OFF:
                # Undoing the review of a canceled event's costs puts it back, and isn't calling it off
                return change.from_state != State.REVIEWED
            return not (change.from_state in PATH and change.to_state in PATH
                        and PATH.index(change.from_state) >= PATH.index(change.to_state))
        return next((change for change in self.status_changes.all()
                     if change.to_state in states and change.from_state != change.to_state and forward(change)), None)

    @property
    def confirmed_change(self):
        return self.change_to(State.CONFIRMED)

    @property
    def reviewed_change(self):
        return self.change_to(State.REVIEWED)

    @property
    def closed_change(self):
        return self.change_to(State.CLOSED)

    @property
    def called_off_change(self):
        return self.change_to(*OFF)

    @property
    def not_ours(self):
        """LNL turned out not to be doing it, and it is only kept for the calendar (``workflow.not_ours``)."""
        return self.kind.purpose == EventKind.Purpose.NOT_OURS and self.state in UNDECIDED

    @property
    def is_test(self):
        """True for a test or a joke."""
        return self.kind.purpose == EventKind.Purpose.TEST

    # The cal_* methods are what events/cal.py reads to write a calendar entry. EventOccurrence (one part of a
    # multi-part event) has the same set, so the feed treats both alike. ``cal_kind`` is which of cal.KINDS it is.
    cal_kind = 'event'

    def cal_name(self):
        """Title on calendars. One that is off says so, since it stays on members' calendars."""
        return 'Canceled: %s' % self.event_name if self.cancelled else self.event_name

    def cal_desc(self):
        """Calendar description: the clients, the crew chiefs and their departments, and the first 50 characters of
        the description."""
        desc = ""
        orgs = self.org.all()
        if orgs:
            desc += "Requested by %s.\n" % ", ".join(org.name for org in orgs)
        chiefs = self.chiefs
        if chiefs:
            if loaded(self.positions) is None:
                # One event's invite or file: the chiefs' departments at once, not twice for each chief
                models.prefetch_related_objects(chiefs, 'areas__category')
            desc += "Crew Chiefs: %s.\n" % ", ".join(
                chief.person.get_full_name() + (" [%s]" % chief.departments if chief.areas.all() else "")
                for chief in chiefs)
        if self.description:
            desc += self.description[0:50] + "..." if (len(self.description) > 50) else self.description
            desc += "\n"
        return desc

    def cal_location(self):
        """Place name on calendars."""
        return self.location.name

    def cal_start(self):
        """Start time on calendars, or only the date while the times aren't known, which makes an all-day entry."""
        return timezone.localdate(self.datetime_start) if self.time_unknown else self.datetime_start

    def cal_end(self):
        """End time on calendars. An all-day entry ends on the day after its last one."""
        if self.time_unknown:
            return timezone.localdate(self.datetime_end) + datetime.timedelta(days=1)
        return self.datetime_end

    def cal_link(self):
        """Link back to the event's page."""
        return get_host() + self.get_absolute_url()

    def cal_guid(self):
        """Calendar ID, so a calendar app updates the entry instead of adding a second one."""
        return "event" + str(self.id) + "@lnldb"

    @property
    def chiefs(self):
        """The event's crew chiefs: the chief rows that have a person. Prefetch ``positions__person`` and
        ``positions__areas__category`` to show them for many events."""
        return [position for position in rows_of(self.positions, 'person') if position.person_id and position.is_chief]

    @property
    def crew_needing_reports(self):
        """The crew chiefs who still owe this event a report."""
        from events.reports import missing_on
        return missing_on(self)

    @property
    def submitted_reports(self):
        """The reports that have been handed in, and its group's. Drafts are only for their authors."""
        return CCReport.objects.filter(
            models.Q(event=self) | models.Q(group=self.group_id, group__isnull=False), draft=False) \
            .select_related('crew_chief', 'group')

    @property
    def num_crew_needing_reports(self):
        """How many crew chief reports are still missing."""
        return len(self.crew_needing_reports)

    @property
    def status(self):
        """The one word pages and calendars show for where the event stands: its status, and once it is reviewed, where
        its bill is (To be billed, Awaiting payment, Paid or No bill needed). A page that shows it for many events loads
        their bills first (``with_bills``), or each reviewed one asks for its own."""
        if self.state == State.REVIEWED and self.kind.billable:
            if self.billings.all() or self.multibillings.all():
                return "Paid" if self.paid else "Awaiting payment"
            return "No bill needed" if hasattr(self, 'no_bill_needed') else "To be billed"
        return self.get_state_display()

    @property
    def paid(self):
        """True if the bill that stands for this event is marked paid: its latest one, by the rule finance measures
        payment against (``finance.calculators.latest_bill``). A correction billed after a payment is unpaid until it is
        paid too."""
        from finance.calculators import latest_bill  # finance imports the events models
        bill = latest_bill(self)
        return bill is not None and bill.date_paid is not None

    @property
    def over(self):
        """True once the event has ended."""
        return self.datetime_end < datetime.datetime.now(datetime.timezone.utc)

    @property
    def late(self):
        """True if the request came in less than two weeks before it starts."""
        return self.datetime_start - self.submitted_on < datetime.timedelta(weeks=2)

    @property
    def oneoffs(self):
        """The event's one-off charges (``EventArbitrary``)."""
        return self.arbitraryfees.all()

    @property
    def oneoff_total(self):
        """The one-off charges added up. Credits are negative, so they come off."""
        return sum([x.totalcost for x in self.oneoffs])

    @property
    def org_to_be_billed(self):
        """The client the bill goes to: ``billing_org`` if set, otherwise the first client on the event."""
        return self.billing_org or next(iter(self.org.all()), None)

    @property
    def last_bill(self):
        """The newest bill of the event's own (multi-bills not included)."""
        return max(self.billings.all(), key=lambda bill: (bill.date_billed, bill.pk), default=None)

    @property
    def term(self):
        """The WPI term it counts in, from its start (``events/terms.py``): a ``Period``, shown as its code, such as B26,
        or None when no term typed in covers it."""
        from events.terms import term_for
        return term_for(self.datetime_start)

    @property
    def term_note(self):
        """"before classes" or "after classes" when it falls in a break its term takes in, else ''."""
        term = self.term
        return term.break_label(timezone.localtime(self.datetime_start).date()) if term else ''

    @property
    def datetime_nice(self):
        """Start to end as one short range, the way the rest of the site writes dates. Only the day, and "time TBD",
        while the times aren't known."""
        from data.templatetags.lnldb_tags import format_range, when
        if not self.time_unknown:
            return format_range(self.datetime_start, self.datetime_end)
        first, last = timezone.localdate(self.datetime_start), timezone.localdate(self.datetime_end)
        return '%s · time TBD' % (when(first) if first == last else '%s – %s' % (when(first), when(last)))

    @property
    def is_film(self):
        """Whether its kind is a film. Every film is projection, whether or not a service is booked (one with no title
        yet may book none), and nothing else is."""
        return self.kind.purpose == EventKind.Purpose.FILM

    @property
    def has_projection(self):
        """Whether it is on Projection's side: a film, whatever services it books (``HAS_PROJECTION``)."""
        return self.is_film

    @property
    def eventservices(self):
        raise NotImplementedError('You did not implement eventservices in your subclass!')

    @property
    def categories(self):
        raise NotImplementedError('You did not implement categories in your subclass!')

    @property
    def service_categories(self):
        """The kinds of service booked, in the categories' own order, for example ``Lighting, Sound``. This is what
        pages and emails show; a service's short name is never shown."""
        return ", ".join(category.name for category in sorted(self.categories, key=lambda c: (c.order, c.name)))

    @property
    def eventcount(self):
        raise NotImplementedError('You did not implement eventcount in your subclass!')

    class Meta:
        verbose_name = 'event'
        permissions = (
            ("view_events", "Show an event that isn't hidden"),
            ("add_raw_event", "Use the editor to create an event"),
            ("event_images", "Upload images to an event"),
            ("view_hidden_event", "Show hidden events"),
            ("edit_event_visibility", "Choose who can see an event"),
            ("cancel_event", "Declare an event to be canceled"),
            ("event_attachments", "Add files to an event"),
            ("edit_event_times", "Modify the dates for an event"),
            ("add_event_report", "Add reports about the event"),
            ("edit_event_fund", "Change where money for an event comes from"),
            ("view_event_billing", "See financial info for event"),
            ("view_event_reports", "See reports for event"),
            ("edit_event_text", "Update any event descriptions"),
            ("edit_event_status", "Change the status for an event"),
            ("adjust_event_owner", "Change the event contact and organization"),
            ("edit_event_hours", "Modify the time sheets"),
            ("edit_event_flags", "Add flags to an event"),
            ("edit_event_lnl_contact", "Change the LNL contact for an event"),
            ("event_view_sensitive", "Show internal notes and other metadata marked as not public"),
            ("approve_event", "Confirm an event"),
            ("accept_event", "Accept an event: say LNL will do it"),
            ("call_rain_plan", "Move an event to its rain location, and back"),
            ("edit_event_groups", "Make programs and groups, and put events in them"),
            ("assign_positions", "Assign crew chiefs and other crew positions"),
            ("see_crew_interest", "See who is interested in open positions"),
            ("decline_event", "Decline an event"),
            ("can_chief_event", "Can crew chief an event"),
            ("review_event", "Review an event for billing"),
            ("send_event_documents", "Send quotes and estimates, and record that a quote was accepted"),
            ("adjust_event_charges", "Add charges and change event type"),
            ("bill_event", "Send bills and mark event paid"),
            ("close_event", "Lock an event after everything is done."),
            ("view_test_event", "Show events for testing"),
            ("event_view_granular", "See debug data like ip addresses"),
            ("event_view_debug", "See debug events"),
            ("reopen_event", "Reopen a closed, declined, or canceled event"),
        )
        ordering = ['-datetime_start']


#: Projection's side of the partition: the films. Every film is projection and nothing else is, whatever services an
#: event books (docs/plans/projection-by-kind.md). The kind's purpose is set in the admin.
HAS_PROJECTION = Q(kind__purpose=EventKind.Purpose.FILM)
#: Events that book a projection service. Not a side of the partition: what the admin's "Looks like another kind" and
#: the cleanup after the deploy look through for events that may be films.
BOOKS_PROJECTION = Q(serviceinstance__service__category__is_projection=True) | Q(Event___projection__isnull=False)


def projection_filter(events, choice):
    """The partition switch on event lists and calendars: ``only`` (Projection) keeps the films and ``hide`` (Event
    Production) everything else, so every event is on one side. Anything else keeps all."""
    side = projection_q(choice)
    return events if side is None else events.filter(side)


def projection_q(choice):
    """The side of the partition a choice of the switch keeps, as a filter on events, or None when it keeps all."""
    return {'only': HAS_PROJECTION, 'hide': ~HAS_PROJECTION}.get(choice)


def with_bills(events):
    """The events with what ``BaseEvent.status`` reads loaded with them: their kind, bills, multi-bills and *No bill
    needed* record. A page that shows many events' statuses (a list, a calendar, search) asks for them this way, so
    finding out where each one's bill is takes three queries for the page rather than up to five for each event."""
    return events.select_related('kind', 'no_bill_needed').prefetch_related('billings', 'multibillings')


def with_2012(events):
    """A page of events as a list, with what a 2012 event keeps on itself loaded for all of them at once: its services
    and its crew chiefs. A queryset can't be told to prefetch these, because 2019 events don't have them."""
    events = list(events)
    prefetch_related_objects([event for event in events if isinstance(event, Event)], 'lighting__category',
                             'sound__category', 'projection__category', 'otherservices__category', 'crew_chief')
    return events


def events_with_projection(event_ids):
    """Of these events, the ids of those on Projection's side, the films (``HAS_PROJECTION``). One query for a whole
    list, where ``has_projection`` asks about one event at a time."""
    if not event_ids:
        return set()
    return set(BaseEvent.objects.filter(pk__in=event_ids).filter(HAS_PROJECTION).values_list('pk', flat=True))


# do not use ignore_duplicates=True because it does not follow relations
@reversion.register(follow=['baseevent_ptr'])
class Event(BaseEvent):
    """A 2012 event: the model before the 2019 price list, kept so old events still open.

    Nothing makes new ones. Its services are three fixed levels (``lighting``, ``sound``, ``projection``) plus
    ``otherservices``, and it is priced from each service's ``base_cost`` with a flat 15% off lighting and sound when
    both are booked. Fields marked DEPRECATED are no longer shown or written.
    """
    icon = 'megaphone'
    objects = OptimizedEventManager()

    # Dates & Times
    datetime_setup_start = models.DateTimeField(null=True, blank=True, db_index=True)  # DEPRECATED

    # service levels
    lighting = models.ForeignKey('Lighting', on_delete=models.PROTECT, null=True, blank=True, related_name='lighting')
    sound = models.ForeignKey('Sound', on_delete=models.PROTECT, null=True, blank=True, related_name='sound')
    projection = models.ForeignKey('Projection', on_delete=models.PROTECT, null=True, blank=True, related_name='projection')

    lighting_reqs = models.TextField(null=True, blank=True)
    sound_reqs = models.TextField(null=True, blank=True)
    proj_reqs = models.TextField(null=True, blank=True)

    # Any other services, and what the client asked for: listed under Services on the event's page.
    otherservices = models.ManyToManyField('Service', blank=True)
    otherservice_reqs = models.TextField(null=True, blank=True)
    setup_location = models.ForeignKey('Location', on_delete=models.PROTECT, related_name="setuplocation", null=True, blank=True)  # DEPRECATED

    payment_amount = models.IntegerField(blank=True, null=True, default=None)

    # Crew, before positions and Hours took over.
    crew_chief = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewchiefx')
    crew = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='crewx')
    # How many services the event has, stored on save. Unused: nothing reads it any more.
    ccs_needed = models.PositiveIntegerField(default=0, db_index=True)

    def save(self, force_insert=False, force_update=False, using=None,
             update_fields=None):
        """Store ``ccs_needed`` (the number of services) before saving."""
        self.ccs_needed = self.eventcount
        if update_fields is not None:
            update_fields = {*update_fields, 'ccs_needed'}
        super().save(force_insert=force_insert, force_update=force_update, using=using,
                                update_fields=update_fields)

    @property
    def allservices(self):
        """A name for each kind of service booked, for templates."""
        foo = []
        if self.lighting_id:
            foo.append({"title": "lighting"})
        if self.sound_id:
            foo.append({"title": "sound"})
        if self.projection_id:
            foo.append({"title": "projection"})
        if self.otherservices.all():
            foo.append({"title": "other services"})
        return foo

    @property
    def eventcount(self):
        """How many services are booked."""
        return len(self.eventservices)

    @property
    def eventservices(self):
        """The booked services: the three levels that are set, then the other services."""
        foo = []
        if self.lighting:
            foo.append(self.lighting)
        if self.sound:
            foo.append(self.sound)
        if self.projection:
            foo.append(self.projection)
        try:
            if self.otherservices:
                foo.extend([s for s in self.otherservices.all()])
        except ValueError:
            pass
        return foo

    # Pricing. Each service has extras (by their category's purpose) and a total of base cost plus extras.
    def _extras_in(self, purpose):
        return [line for line in rows_of(self.extrainstance_set, 'extra__category')
                if line.extra.category.purpose == purpose]

    @property
    def extras_lighting(self):
        return self._extras_in(Category.Purpose.LIGHTING)

    @property
    def cost_lighting_extras(self):
        return sum([x.totalcost for x in self.extras_lighting])

    @property
    def cost_lighting_total(self):
        extras = self.cost_lighting_extras
        if self.lighting:
            servicecost = self.lighting.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def extras_sound(self):
        return self._extras_in(Category.Purpose.SOUND)

    @property
    def cost_sound_extras(self):
        return sum([x.totalcost for x in self.extras_sound])

    @property
    def cost_sound_total(self):
        extras = self.cost_sound_extras
        if self.sound:
            servicecost = self.sound.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def extras_projection(self):
        return self._extras_in(Category.Purpose.PROJECTION)

    @property
    def cost_projection_extras(self):
        return sum([x.totalcost for x in self.extras_projection])

    @property
    def cost_projection_total(self):
        extras = self.cost_projection_extras
        if self.projection:
            servicecost = self.projection.base_cost
        else:
            servicecost = 0

        return extras + servicecost

    @property
    def services_other(self):
        return self.otherservices.all()

    @property
    def cost_other_services(self):
        return sum([x.base_cost for x in self.services_other])

    @property
    def extras_other(self):
        return self._extras_in(Category.Purpose.MISC)

    @property
    def cost_other_extras(self):
        return sum([x.totalcost for x in self.extras_other])

    @property
    def extras_total(self):
        if self.services_other:
            servicecost = self.cost_other_services
        else:
            servicecost = decimal.Decimal("0.00")
        extrascost = self.cost_other_extras
        return extrascost + servicecost

    @property
    def discount_applied(self):
        """True when both lighting and sound are booked, which takes 15% off their base costs."""
        services = (self.sound, self.lighting)
        service_count = sum([1 for s in services if s])
        if service_count > 1:
            return True
        else:
            return False

    @property
    def cost_total_pre_discount(self):
        return self.cost_projection_total + self.cost_lighting_total + \
            self.cost_sound_total + self.extras_total + self.oneoff_total

    @property
    def discount_value(self):
        if self.discount_applied:
            return decimal.Decimal(self.sound.base_cost + self.lighting.base_cost) * decimal.Decimal(".15")
        else:
            return decimal.Decimal("0.0")

    @property
    def cost_total(self):
        return self.cost_projection_total + self.cost_lighting_total \
            - self.discount_value + self.cost_sound_total + self.extras_total + self.oneoff_total

    # Whether an attachment is tagged for each service, so a page can mark that service "file available".
    @property
    def attachment_for_lighting(self):
        if self.lighting:
            for a in self.attachments.all():
                if self.lighting.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def attachment_for_sound(self):
        if self.sound:
            for a in self.attachments.all():
                if self.sound.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def attachment_for_projection(self):
        if self.projection:
            for a in self.attachments.all():
                if self.projection.service_ptr in a.for_service.all():
                    return True
        return False

    @property
    def categories(self):
        return {service.category for service in self.eventservices}

    class Meta:
        verbose_name = '2012 event'


# do not use ignore_duplicates=True because it does not follow relations (and is slow)
@reversion.register(follow=['baseevent_ptr'])
class Event2019(BaseEvent):
    """An event under the 2019 price list: every event made since then.

    Services are ``ServiceInstance`` rows (each with the client's notes for it). The price comes from:

    - each service and extra at the event's ``pricelist`` price, or the item's own price if the list has none. Once
      prices are frozen (``events/pricing.py``), a line keeps its own price and the list no longer matters to it;
    - discounts and fees: the old rule (15% off lighting, sound, rigging and power plus extras when lighting and sound
      are both booked) unless ``uses_new_discounts`` is set, in which case ``applied_discounts`` and
      ``applied_fees`` apply at the price list's percentages to the categories each one names;
    - rentals, with the price list's rental fee on those marked for it;
    - one-off charges (``EventArbitrary``);
    - LNL's gear rented out, on a kind priced item by item: the pull list's lines that have a price.

    ``is_sga_funded`` charges the client only for rentals and one-offs: LNL's own services and gear come to $0. Finance's
    billing reads ``cost_total`` and its parts, so a change to any of these changes bills.
    """

    is_event2019 = True  # for a template, which can't ask the class

    # Where the client pays from in Workday. Billing confirms these with the client for every event.
    workday_fund = models.IntegerField(null=True, blank=True)
    get_workday_fund_display = fund_name
    worktag = models.CharField(max_length=10, null=True, blank=True)
    workday_form_comments = models.TextField(null=True, blank=True)
    workday_entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                           related_name="workdayentries", null=True, blank=True)
    entered_into_workday = models.BooleanField(
        "Entered into Workday", default=False,
        help_text='The Treasurer has created an ISD in Workday for this event.'
    )

    # Post-event survey
    send_survey = models.BooleanField(
        default=True, help_text='Email the requester the survey after the event.'
    )
    survey_sent = models.BooleanField(default=False, help_text='The survey has been sent to the client.')

    # The event's booking in 25Live, the university's room scheduler.
    reference_code = models.CharField(max_length=12, null=True, blank=True,
                                      help_text="From the event's 25Live page.")
    event_id = models.IntegerField(null=True, blank=True,
                                   help_text='The 25Live event ID. Worked out from the reference code if left empty.')

    # With no price list, each service and extra is charged at its own base price.
    pricelist = models.ForeignKey("Pricelist", null=True, blank=True, on_delete=models.PROTECT,
            help_text='The price list it is billed from.')

    uses_new_discounts = models.BooleanField(default=False, help_text='Uses the new discount system.')
    applied_fees = models.ManyToManyField("Fee", through='EventFee', blank=True, help_text='Fees applied to it.')
    applied_discounts = models.ManyToManyField("Discount", through='EventDiscount', blank=True,
            help_text='Discounts applied to it.')

    # Set when a quote is made or the event is billed (events/pricing.py).
    prices_frozen_on = models.DateTimeField(null=True, blank=True, editable=False)
    frozen_rental_fee_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                                    editable=False)

    is_sga_funded = models.BooleanField(default=False, verbose_name="Is SGA-funded",
            help_text="SGA pays for LNL's services and gear. The client still pays sub-rentals, without the fee, "
                      "and one-off charges.")
    picture = PrivateFileField(upload_to=picture_name, blank=True,
                               help_text="Shown on its crew chief call card and its GBM slide. Duplicate copies it.")

    def private_file_url(self):
        return reverse('events:picture', args=[self.pk])

    # The price below is worked out from these rows. A page that shows it calls ``pricing.load`` first, which loads them
    # and the price list once, or each part asks for its own again.
    @property
    def _service_lines(self):
        return rows_of(self.serviceinstance_set, 'service__category')

    @property
    def _extra_lines(self):
        return rows_of(self.extrainstance_set, 'extra__category')

    @property
    def eventservices(self):
        """The booked services, as ``Service`` rows."""
        return Service.objects.filter(serviceinstance__in=self.serviceinstance_set.order_by())

    @property
    def categories(self):
        """The service categories booked. A list that shows them prefetches
        ``serviceinstance_set__service__category``."""
        return {instance.service.category for instance in self._service_lines}

    @property
    def eventcount(self):
        """How many service categories are booked (lighting and sound is 2, however many services each has)."""
        return self.serviceinstance_set.aggregate(Count('service__category', distinct=True))['service__category__count']

    @property
    def services_total(self):
        """The booked services at this event's prices."""
        return sum(si.cost for si in self._service_lines)

    @property
    def extras_total(self):
        """The extras at this event's prices, times their quantities."""
        return sum(ei.totalcost for ei in self._extra_lines)

    @property
    def rental_fee_percent(self):
        """The rental fee: the frozen one, else the price list's, else 15%."""
        if self.frozen_rental_fee_percent is not None:
            return self.frozen_rental_fee_percent
        return self.pricelist.rental_fee_percentage if self.pricelist else decimal.Decimal(15)

    @property
    def rental_fee_total(self):
        """The rental fee on the rentals marked for it, rounded down to the cent."""
        percent = self.rental_fee_percent
        applicable_total = sum(decimal.Decimal(rental.totalcost) for rental in self.rentals.all()
                               if rental.rental_fee_applied)
        total = applicable_total * decimal.Decimal(percent) / decimal.Decimal("100")
        return total.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)

    @property
    def rentals_total(self):
        """Rentals plus the rental fee."""
        return sum(rental.totalcost for rental in self.rentals.all()) + self.rental_fee_total

    @property
    def gear_lines(self):
        """The priced lines of its pull list: LNL's own gear rented out (``PullItem.charged``)."""
        return [line for line in self.pull_list.all() if line.charged]

    @property
    def gear_total(self):
        """LNL's own gear rented out, added up. It takes no discount or fee, and like LNL's services an SGA-funded event
        doesn't pay it."""
        return sum((line.totalcost for line in self.gear_lines), decimal.Decimal('0.00'))

    @property
    def cost_total_pre_discount(self):
        """Services, extras, one-offs and LNL's gear rented out, before discounts and fees. Sub-rentals are not
        included."""
        return self.services_total + self.extras_total + self.oneoff_total + self.gear_total

    def category_subtotal(self, category):
        """One category's services and extras, less its discounts and plus its fees (new discount system only)."""
        return sum(si.cost for si in self._service_lines if si.priced_category.pk == category.pk) + \
               sum(ei.totalcost for ei in self._extra_lines if ei.priced_category.pk == category.pk) - \
               sum(self.get_discount_values(category=category).values()) + \
               sum(self.get_fee_values(category=category).values())

    @property
    def discount_applied(self):
        """True when the old 15% discount applies: old discount system, and lighting and sound both booked."""
        if self.uses_new_discounts:
            return False

        return {Category.Purpose.LIGHTING, Category.Purpose.SOUND} <= {
            line.priced_category.purpose for line in self._service_lines}

    @property
    def discount_value(self):
        """The old discount: 15% of lighting, sound, rigging and power services plus all extras, rounded down."""
        if self.discount_applied:
            discountable_total = sum(decimal.Decimal(si.cost) for si in self._service_lines
                                     if si.priced_category.purpose in Category.OLD_DISCOUNT) + self.extras_total
            discount = discountable_total * decimal.Decimal(".15")
            return discount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)
        else:
            return decimal.Decimal("0.0")

    def _amounts_of(self, rows, category=None):
        """What each of the event's discounts or fees comes to, as ``(row, percent, amount)``, optionally for one category
        only. ``rows`` are its ``EventDiscount`` or ``EventFee`` rows. One with no percentage, or that comes to $0, is
        left out; ``pricing.problems`` is what says a percentage is missing."""
        if not self.uses_new_discounts:
            return []
        amounts, services, extras = [], self._service_lines, self._extra_lines
        for row in rows:
            percent = row.percent
            if percent is None:
                continue
            covered = set(row.covers)
            if category:
                covered &= {category.pk}
            total = sum(decimal.Decimal(line.cost) for line in services if line.priced_category.pk in covered) \
                + sum(decimal.Decimal(line.totalcost) for line in extras if line.priced_category.pk in covered)
            if total:
                amount = total * decimal.Decimal(percent) / decimal.Decimal("100")
                amounts.append((row, percent, amount.quantize(decimal.Decimal('.01'), rounding=decimal.ROUND_DOWN)))
        return amounts

    def _percentages_of(self, rows, category=None):
        """The amounts of ``_amounts_of``, keyed by ``(item, percent)``."""
        return {(row.item, percent): amount for row, percent, amount in self._amounts_of(rows, category)}

    @property
    def discounts_listed(self):
        """Each applied discount's ``(row, percent, amount)``, for a page that says what it covers (``row.covers``)."""
        return self._amounts_of(rows_of(self.discount_rows, 'discount'))

    @property
    def fees_listed(self):
        """Each applied fee's ``(row, percent, amount)``, as ``discounts_listed``."""
        return self._amounts_of(rows_of(self.fee_rows, 'fee'))

    def get_discount_values(self, category=None):
        """Each applied discount's amount, keyed by ``(discount, percent)``. Empty under the old discount system."""
        return self._percentages_of(rows_of(self.discount_rows, 'discount'), category)
    discount_values = property(get_discount_values)

    def get_fee_values(self, category=None):
        """Each applied fee's amount, keyed by ``(fee, percent)``."""
        return self._percentages_of(rows_of(self.fee_rows, 'fee'), category)
    fee_values = property(get_fee_values)

    @property
    def lnl_services_subtotal(self):
        """What LNL's own work comes to: services and extras after discounts and fees. Rentals and one-offs are not
        included. An SGA-funded event takes this off the total."""
        if self.uses_new_discounts:
            return self.services_total + self.extras_total - sum(self.discount_values.values()) + sum(self.fee_values.values())
        else:
            return self.services_total + self.extras_total - self.discount_value

    @property
    def cost_total_pre_sga(self):
        """The full price before the SGA-funded rule.

        Under the old discount system rentals are not included here; under the new one they are.
        """
        if self.uses_new_discounts:
            return self.cost_total_pre_discount - sum(self.discount_values.values()) + sum(self.fee_values.values()) + self.rentals_total
        else:
            return self.cost_total_pre_discount - self.discount_value

    @property
    def cost_total(self):
        """What the client is charged.

        An SGA-funded event pays only for rentals (without the fee) and one-offs: neither LNL's services nor its own gear
        rented out. On the old discount system rentals and their fee were never in the total, so it pays only for
        one-offs.
        """
        if not self.is_sga_funded:
            return self.cost_total_pre_sga
        total = self.cost_total_pre_sga - self.lnl_services_subtotal - self.gear_total
        if self.uses_new_discounts:
            total -= self.rental_fee_total
        return total

    @property
    def workday_form_hash(self):
        """The token in the client's Workday form link. It changes when the client, fund or worktag changes, so an
        old link stops working."""
        return hashlib.sha1((
            settings.SECRET_KEY +
            type(self).__name__ +
            'workday_form' +
            str(self.pk) +
            str(self.org_to_be_billed.pk if self.org_to_be_billed is not None else None) +
            str(self.workday_fund) +
            str(self.worktag)
        ).encode('utf-8')).hexdigest()

    @property
    def allservices(self):
        """A name for each kind of service booked, for templates."""
        return [{'title': category.name.lower()}
                for category in sorted(self.categories, key=lambda c: (c.order, c.name))]

    class Meta:
        verbose_name = '2019 event'


class StatusChange(models.Model):
    """One change of an event's status: who, when, from what, to what, and why. ``events.workflow.move`` writes them, and
    Reopen and Unreview read them to know what to go back to. ``by`` is empty for a scheduled job. ``from_state`` is
    empty on the entry the migration to statuses gave each event, unless it was called off: then it is the status it
    had before."""
    CLIENT, LNL = 'client', 'lnl'
    #: How the note of an entry starts when the upgrade to statuses gave the event its status and no day was on record.
    GIVEN = 'Set by migration'

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='status_changes')
    at = models.DateTimeField(default=timezone.now)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                           related_name='+')
    from_state = models.CharField(max_length=10, choices=State.choices, blank=True)
    to_state = models.CharField(max_length=10, choices=State.choices)
    note = models.TextField(blank=True)
    called_off_by = models.CharField(max_length=6, blank=True, choices=((CLIENT, 'The client'), (LNL, 'LNL')))

    class Meta:
        ordering = ['-at', '-pk']

    @property
    def known(self):
        """Whether ``at`` is when it really happened. Events from before statuses have an entry for the one they were given,
        and where nothing recorded the day it has only the day of the upgrade."""
        return not self.note.startswith(self.GIVEN)

    def __str__(self):
        return '%s: %s to %s' % (self.event, self.get_from_state_display() or 'nothing', self.get_to_state_display())


class Building(models.Model):
    """A campus building. Groups locations in pickers."""

    name = models.CharField(max_length=128)
    shortname = models.CharField("Short name", max_length=4)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']


class Location(models.Model):
    """A room or space where an event, a setup or a meeting happens.

    The flags decide which pickers offer it: ``show_in_wo_form`` for event locations, ``setup_only`` for LNL's own
    rooms (a part of an event, and office hours), ``available_for_meetings`` for meetings, and ``holds_equipment`` for
    where gear is kept.
    """
    name = models.CharField(max_length=64)
    setup_only = models.BooleanField("LNL's own", default=False, help_text="Offered for office hours and setups.")
    show_in_wo_form = models.BooleanField(default=True, verbose_name="for events", help_text="Offered for events.")
    available_for_meetings = models.BooleanField("for meetings", default=False, help_text="Offered for meetings.")
    holds_equipment = models.BooleanField(default=False)

    building = models.ForeignKey(Building, on_delete=models.CASCADE)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['building', 'name']


class LocationRole(models.Model):
    """What a place is to an event: the main one, the rain one, an alternate, load-in or storage. Edited in the admin.
    Code reads ``purpose``, never the name."""
    class Purpose(models.TextChoices):
        MAIN = 'main', 'Where the event happens'
        RAIN = 'rain', 'Where it moves when the rain plan is called'

    name = models.CharField(max_length=32, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    purpose = models.CharField(max_length=8, choices=Purpose.choices, blank=True,
                               help_text="What the site itself does with it, if anything.")

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    def clean(self):
        """Calling the rain plan needs a role for each purpose."""
        keep_last_purpose(self)


@reversion.register()
class EventLocation(models.Model):
    """Another place an event uses, and what for. ``BaseEvent.location`` is always where the event is now: calling the rain
    plan (``events/places.py``) moves it there, and ``active`` says which of the main and rain places that is."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='places')
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='event_places')
    role = models.ForeignKey(LocationRole, on_delete=models.PROTECT, related_name='+')
    active = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['role__order', 'pk']

    def __str__(self):
        return '%s: %s' % (self.role, self.location)


def _on_list(event, prices, **item):
    """What an event's price list says for one thing, or None: the first of its rows in ``prices`` (``serviceprice_set``,
    say) for ``item``, a field and its value. Reads the rows loaded with the list (``pricing.load``), else asks for this
    one."""
    (field, pk), = item.items()
    if not isinstance(event, Event2019) or event.pricelist is None:
        return None
    rows = loaded(getattr(event.pricelist, prices))
    if rows is None:
        return getattr(event.pricelist, prices).filter(**item).first()
    return next((row for row in rows if getattr(row, field) == pk), None)


class EventFee(models.Model):
    """A fee on an event, with its percentage and what it covers once the event's prices are frozen."""
    event = models.ForeignKey(Event2019, on_delete=models.CASCADE, db_column='event2019_id', related_name='fee_rows')
    fee = models.ForeignKey('Fee', on_delete=models.PROTECT)
    frozen_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)
    frozen_categories = models.JSONField(null=True, blank=True, editable=False,
                                         help_text="The categories it covered then, their names by their ids.")

    class Meta:
        db_table = 'events_event2019_applied_fees'
        unique_together = ('event', 'fee')

    def __str__(self):
        return '%s on %s' % (self.fee, self.event)

    @property
    def item(self):
        return self.fee

    @property
    def percent(self):
        """The percentage that applies: the frozen one, else the event's price list's, else None."""
        return self.frozen_percent if self.frozen_percent is not None else getattr(
            _on_list(self.event, 'feeprice_set', fee_id=self.fee_id), 'percent', None)

    @property
    def covers(self):
        """The categories it is a percentage of, their names by their ids: the frozen ones, else the ones it names today."""
        if self.frozen_categories is not None:
            return {int(pk): name for pk, name in self.frozen_categories.items()}
        return {category.pk: category.name for category in self.fee.categories.all()}


class EventDiscount(models.Model):
    """A discount on an event, with its percentage and what it covers once the event's prices are frozen. ``automatic``
    ones came from what is booked, and go when it no longer earns them (``pricing.apply_automatic_discounts``)."""
    event = models.ForeignKey(Event2019, on_delete=models.CASCADE, db_column='event2019_id',
                              related_name='discount_rows')
    discount = models.ForeignKey('Discount', on_delete=models.PROTECT)
    frozen_percent = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)
    frozen_categories = models.JSONField(null=True, blank=True, editable=False,
                                         help_text="The categories it covered then, their names by their ids.")
    automatic = models.BooleanField(default=False, editable=False)

    class Meta:
        db_table = 'events_event2019_applied_discounts'
        unique_together = ('event', 'discount')

    def __str__(self):
        return '%s on %s' % (self.discount, self.event)

    @property
    def item(self):
        return self.discount

    @property
    def percent(self):
        """The percentage that applies: the frozen one, else the event's price list's, else None."""
        return self.frozen_percent if self.frozen_percent is not None else getattr(
            _on_list(self.event, 'discountprice_set', discount_id=self.discount_id), 'percent', None)

    @property
    def covers(self):
        """The categories it is a percentage of, their names by their ids: the frozen ones, else the ones it names today."""
        if self.frozen_categories is not None:
            return {int(pk): name for pk, name in self.frozen_categories.items()}
        return {category.pk: category.name for category in self.discount.categories.all()}


@reversion.register()
class ExtraInstance(models.Model):
    """An extra booked on an event, with how many. On a 2019 event whose prices are frozen it keeps its own price."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE)
    extra = models.ForeignKey('Extra', on_delete=models.PROTECT)
    quant = models.PositiveIntegerField("Quantity")
    order = models.PositiveIntegerField(default=0, editable=False)
    frozen_unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)
    frozen_category = models.ForeignKey('Category', on_delete=models.PROTECT, null=True, blank=True, editable=False,
                                        related_name='+')

    class Meta:
        verbose_name = 'extra on an event'
        verbose_name_plural = 'extras on events'
        ordering = ['order', 'pk']

    def save(self, *args, **kwargs):
        """Changing the extra or how many reads its price again."""
        if self.pk and self.frozen_unit_price is not None and not ExtraInstance.objects.filter(
                pk=self.pk, extra=self.extra_id, quant=self.quant).exists():
            self.frozen_unit_price = self.frozen_category = None
        super().save(*args, **kwargs)

    @property
    def priced_category(self):
        """The category its discounts and fees go by: the frozen one, else its extra's today."""
        if self.frozen_category_id in (None, self.extra.category_id):
            return self.extra.category
        return self.frozen_category

    @property
    def totalcost(self):
        """Price times quantity."""
        return self.quant * self.cost

    @property
    def cost(self):
        """The price for one: the frozen price, else the event's price list's, else the extra's own."""
        if self.frozen_unit_price is not None:
            return self.frozen_unit_price
        return (_on_list(self.event, 'extraprice_set', extra_id=self.extra_id) or self.extra).cost

    def __str__(self):
        return "%s ($%s)" % (self.extra.name, self.cost)


#: What a price kept on the service or extra itself is for.
NO_LIST = "Only used when an event's price list doesn't price it."


class Extra(models.Model):
    """Something a client can add to a service at a price, for example a mirror ball or an extra microphone.

    ``disappear`` hides a retired extra from forms instead of showing it disabled. ``checkbox`` asks yes or no
    instead of a quantity.
    """
    name = models.CharField(max_length=64)
    cost = models.DecimalField("price with no price list", max_digits=8, decimal_places=2, help_text=NO_LIST)
    desc = models.TextField("description")
    services = models.ManyToManyField('Service')
    category = models.ForeignKey('Category', on_delete=models.PROTECT)
    disappear = models.BooleanField("retired", default=False, help_text="No longer offered. Events that have it keep it.")
    checkbox = models.BooleanField("yes or no", default=False, help_text='A tick box instead of a number.')

    def __str__(self):
        return self.name

    @property
    def formfield(self):
        """Unused: the form field to ask for this extra with (a tuple of one field). The services page makes its own
        (``forms.ServicesForm``)."""
        if self.checkbox:
            return forms.BooleanField(),
        else:
            return forms.IntegerField(min_value=0, ),


class Rental(models.Model):
    """Gear LNL hires from outside for an event and passes on to the client. ``rental_fee_applied`` adds the price
    list's rental fee to it."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="rentals")
    name = models.CharField(max_length=64)
    cost = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveSmallIntegerField(default=1)
    rental_fee_applied = models.BooleanField(default=True)

    @property
    def totalcost(self):
        return self.cost * self.quantity

    def __str__(self):
        return f'{self.name} rental for {self.event}'


class Category(models.Model):
    """A kind of service: Lighting, Sound, Projection, Rigging, Power, Misc. Edited in the admin.

    Code reads ``purpose``, never the name: the old 15% discount, what a 2012 event's extras are for, the workorder, and
    search on old events. Several may have the same one, so a category can be split without changing what an old event
    came to.
    """
    class Purpose(models.TextChoices):
        LIGHTING = 'lighting', 'Lighting'
        SOUND = 'sound', 'Sound'
        PROJECTION = 'projection', 'Projection'
        RIGGING = 'rigging', 'Rigging'
        POWER = 'power', 'Power'
        MISC = 'misc', 'Misc'

    #: What the old discount covers: 15% off these services and every extra, on an event with both lighting and sound.
    #: The rule stays in code, since it only prices events from before price lists had discounts.
    OLD_DISCOUNT = (Purpose.LIGHTING, Purpose.SOUND, Purpose.RIGGING, Purpose.POWER)

    name = models.CharField(max_length=16)
    purpose = models.CharField(
        max_length=16, choices=Purpose.choices, blank=True,
        help_text="What this category is to old events, whatever it is called now. Their 15% discount and their extras "
                  "go by it, so changing it can change what one came to. Leave it empty for a new kind of service.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists of categories. "
                                                                    "Lowest first.")
    required_for_activation = models.BooleanField(
        default=False, help_text="Someone needs hours on at least one event in this category, in the term, to be "
                                 "suggested for activation.")
    is_projection = models.BooleanField(
        default=False, help_text="Its services are offered as film formats. An event has the purple mark, and the Head "
                                 "Projectionist hears about it, because its kind is a film, not because of these.")

    class Meta:
        verbose_name = 'service category'
        verbose_name_plural = 'service categories'
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    def clean(self):
        keep_last_purpose(self)


class Service(models.Model):
    """Something LNL charges for, at a level: for example lighting, level 2.

    ``base_cost`` is the price when the event has no price list, or its list has no price for this service.
    """
    longname = models.CharField("name", max_length=64)
    base_cost = models.DecimalField("price with no price list", max_digits=8, decimal_places=2, default=0, help_text=NO_LIST)
    #: Unused.
    addtl_cost = models.DecimalField("Additional cost", max_digits=8, decimal_places=2, default=0)
    category = models.ForeignKey('Category', models.PROTECT)

    # What the service includes, shown under it on the services page and the event's page.
    help_desc = models.TextField("What it includes", null=True, blank=True, help_text="For clients, in plain words.")

    # Which event models can book it.
    enabled_event2012 = models.BooleanField(default=False, verbose_name='offered on 2012 events')
    enabled_event2019 = models.BooleanField(default=True, verbose_name='offered', help_text="Untick to retire it. Events that have it keep it.")

    def __str__(self):
        return self.longname


class ServicePrompt(models.Model):
    """A question to ask whoever books a service, such as "How many microphones?". Edited on the service in the admin."""
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='prompts')
    question = models.CharField(max_length=128)
    order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True, help_text="Untick to stop asking. Answers already given stay.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.question


class Fee(models.Model):
    """A percentage added to some categories' services and extras, for example a short-notice fee. Its percentage
    comes from the price list (``FeePrice``). New discount system only."""
    name = models.CharField(max_length=64)
    categories = models.ManyToManyField(Category, help_text='Service categories this fee applies to.')

    def __str__(self):
        return self.name


class Discount(models.Model):
    """A percentage taken off some categories' services and extras. Its percentage comes from the price list
    (``DiscountPrice``). When an event on the new system is saved with every one of ``required_categories``
    booked, the discount is added to it, and it goes again when they no longer are
    (``events.pricing.apply_automatic_discounts``)."""
    name = models.CharField(max_length=64)
    categories = models.ManyToManyField(Category, related_name="possible_discounts",
            help_text='Categories this discount applies to.')
    required_categories = models.ManyToManyField(Category, blank=True, related_name="discounts_that_require_this_category",
            help_text='Categories an event needs for this discount to apply by itself.')

    def __str__(self):
        return self.name


class Pricelist(models.Model):
    """A set of prices for services, extras, fees and discounts, chosen per event.

    Only one list is the default (``is_default_pricelist``); saving a new default turns the old one off.
    """
    name = models.CharField(max_length=20)
    services = models.ManyToManyField(Service, through="ServicePrice", related_name="pricelists")
    fees = models.ManyToManyField(Fee, through="FeePrice", related_name="pricelists")
    discounts = models.ManyToManyField(Discount, through="DiscountPrice", related_name="pricelists")
    extras = models.ManyToManyField(Extra, through="ExtraPrice", related_name="pricelists")
    rental_fee_percentage = models.DecimalField(
        "rental fee (%)", default=15, max_digits=8, decimal_places=2,
        help_text="Added to gear hired from outside, on lines ticked for it.")
    is_default_pricelist = models.BooleanField(
        "used for new events", default=False, help_text="One list at a time: ticking this takes it from the other.")

    class Meta:
        verbose_name = 'price list'

    def save(self, *args, **kwargs):
        """Save, and if this list is the default, turn the default off on every other list first."""
        if self.is_default_pricelist:
            with transaction.atomic():
                Pricelist.objects.filter(is_default_pricelist=True).update(is_default_pricelist=False)
                return super().save(*args, **kwargs)
        else:
            return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ServicePrice(models.Model):
    """A service's price on one price list."""
    service = models.ForeignKey("Service", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    cost = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["service", "pricelist"], name="unique_service_pricelist"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.service}'


class ExtraPrice(models.Model):
    """An extra's price on one price list."""
    extra = models.ForeignKey("Extra", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    cost = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["extra", "pricelist"], name="unique_extra_pricelist"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.extra}'


class FeePrice(models.Model):
    """A fee's percentage on one price list."""
    fee = models.ForeignKey("Fee", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    percent = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["fee", "pricelist"], name="unique_service_fee"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.fee}'


class DiscountPrice(models.Model):
    """A discount's percentage on one price list."""
    discount = models.ForeignKey("Discount", on_delete=models.CASCADE)
    pricelist = models.ForeignKey("Pricelist", on_delete=models.CASCADE)
    percent = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["discount", "pricelist"], name="unique_service_discount"
            )
        ]

    def __str__(self):
        return f'{self.pricelist} price for {self.discount}'


class Lighting(Service):
    """A 2012 lighting level. 2019 events book any ``Service`` instead."""

    class Meta:
        verbose_name = 'lighting service from 2012'
        verbose_name_plural = 'lighting services from 2012'


class Sound(Service):
    """A 2012 sound level. 2019 events book any ``Service`` instead."""

    class Meta:
        verbose_name = 'sound service from 2012'
        verbose_name_plural = 'sound services from 2012'


class Projection(Service):
    """A 2012 projection level. 2019 events book any ``Service`` instead."""

    class Meta:
        verbose_name = 'projection service from 2012'
        verbose_name_plural = 'projection services from 2012'


class ServiceInstance(models.Model):
    """A service booked on a 2019 event: the client's answers to the service's questions (``ServiceAnswer``), and
    anything else they asked for (``detail``). Once the event's prices are frozen it keeps its own."""
    service = models.ForeignKey('Service', on_delete=models.PROTECT)
    event = models.ForeignKey('BaseEvent', on_delete=models.CASCADE)
    detail = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0, editable=False)
    frozen_unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, editable=False)
    frozen_category = models.ForeignKey('Category', on_delete=models.PROTECT, null=True, blank=True, editable=False,
                                        related_name='+')

    class Meta:
        ordering = ['order', 'pk']

    def save(self, *args, **kwargs):
        """Changing the service reads its price again."""
        if self.pk and self.frozen_unit_price is not None and not ServiceInstance.objects.filter(
                pk=self.pk, service=self.service_id).exists():
            self.frozen_unit_price = self.frozen_category = None
        super().save(*args, **kwargs)

    @property
    def priced_category(self):
        """The category its discounts and fees go by: the frozen one, else its service's today."""
        if self.frozen_category_id in (None, self.service.category_id):
            return self.service.category
        return self.frozen_category

    @property
    def cost(self):
        """The frozen price, else the event's price list's, else the service's base cost."""
        if self.frozen_unit_price is not None:
            return self.frozen_unit_price
        listed = _on_list(self.event, 'serviceprice_set', service_id=self.service_id)
        return listed.cost if listed else self.service.base_cost

    def __str__(self):
        return '{} for {}'.format(str(self.service), str(self.event))


class ServiceAnswer(models.Model):
    """What the client said to one of a booked service's questions."""
    line = models.ForeignKey(ServiceInstance, on_delete=models.CASCADE, related_name='answers')
    prompt = models.ForeignKey(ServicePrompt, on_delete=models.PROTECT, related_name='answers')
    text = models.CharField(max_length=255)

    class Meta:
        ordering = ['prompt__order', 'prompt']
        unique_together = ('line', 'prompt')

    def __str__(self):
        return '%s: %s' % (self.prompt, self.text)


def document_file_name(instance, filename):
    """Where a document is stored: a name nobody can guess."""
    return 'eventdocuments/' + random_file_name(filename)


class Document(models.Model):
    """An estimate or quote as it was made, or an invoice as it was sent, for an event or a whole group (whose invoice is
    its multi-bill). Never changes once made: a revision is a new version, and the latest of its kind is the one that
    counts. ``events/documents.py`` makes them."""
    class Kind(models.TextChoices):
        ESTIMATE = 'estimate', 'Estimate'
        QUOTE = 'quote', 'Quote'
        INVOICE = 'invoice', 'Invoice'

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='documents')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='documents')
    kind = models.CharField(max_length=8, choices=Kind.choices)
    version = models.PositiveIntegerField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    file = PrivateFileField(upload_to=document_file_name)
    lines = models.JSONField(default=list, blank=True, editable=False,
                             help_text="What it says, for showing it on a page (documents.snapshot). Empty on invoices.")
    sent_on = models.DateTimeField(default=timezone.now)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name='+')
    sent_to = models.TextField(blank=True, help_text="The addresses it was emailed to. Empty if it was handed over.")

    # When the client said yes to a quote, and who recorded it.
    accepted_on = models.DateTimeField(null=True, blank=True)
    accepted_by = models.CharField(max_length=128, blank=True, help_text="Who said yes for the client.")
    accepted_note = models.CharField(max_length=255, blank=True)
    accepted_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                             related_name='+')

    class Meta:
        ordering = ['-sent_on', '-pk']

    def __str__(self):
        return '%s %d for %s' % (self.get_kind_display(), self.version, self.about)

    @property
    def about(self):
        """The event or group it is for."""
        return self.event or self.group

    @property
    def is_latest(self):
        return not Document.objects.filter(event=self.event_id, group=self.group_id, kind=self.kind,
                                           version__gt=self.version).exists()

    def private_file_url(self):
        return reverse('events:document', args=[self.pk])


delete_files_with_rows(Document, 'file')


class Quote(models.Model):
    """A quote or invoice from before ``Document``, kept as HTML. Only read; nothing makes new ones."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="quotes")
    date_generated = models.DateTimeField(default=timezone.now)
    html = models.TextField()
    is_invoice = models.BooleanField(default=False)

    def __str__(self):
        return f'Quote for {self.event}'

    class Meta:
        ordering = ("-date_generated",)


class ReportPrompt(models.Model):
    """One suggestion of what to put in a crew chief report, listed above the box on the page every report is written
    on. Edited in the admin; seeded by migration 0083."""
    text = models.CharField(max_length=200)
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.text


class CCReport(models.Model):
    """A crew chief's report on an event, or on a whole group (then ``event`` is empty). ``events/reports.py`` says who owes
    one. While it is a ``draft`` only its author sees it and it counts as not written. It never locks.
    """
    icon = 'chat'
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True)
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True)
    draft = models.BooleanField(default=False)
    report = models.TextField(validators=[MinLengthValidator(20)])
    created_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)
    for_service_cat = models.ManyToManyField(Category, verbose_name="Services", blank=True)

    class Meta:
        verbose_name = 'crew chief report'

    def __str__(self):
        return u'%s - %s' % (self.about, self.crew_chief)

    def clean(self):
        if (self.event is None) == (self.group is None):
            raise ValidationError('A report is for an event or for a group.')

    @property
    def about(self):
        """The event or group it is for."""
        return self.event or self.group

    @property
    def departments(self):
        """What its author was crew chief of on the event, as words ("Lighting, Sound"), so a reader knows which
        service a report is about. Empty for a group's report, and for an author who is no longer a crew chief on it.
        A page that prints several reports loads them all at once with ``events.reports.with_departments``."""
        if self.event_id is None:
            return ''
        if hasattr(self, 'loaded_departments'):
            return self.loaded_departments
        return ', '.join(dict.fromkeys(
            str(area.category) for area in PositionArea.objects.filter(
                position__event=self.event_id, position__person=self.crew_chief_id, position__tier=Position.CHIEF
            ).select_related('category')))

class CrewNote(models.Model):
    """Something a crew member wants remembered about an event: what broke, what to bring next time. Never required."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='crew_notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='crew_notes')
    text = models.TextField()
    written_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['written_on']

    def __str__(self):
        return '%s on %s' % (self.author, self.event)


class ClientCategory(models.Model):
    """What sort of client one is, such as a WPI student organization or someone from outside WPI. Edited in the admin,
    and seeded by migrations 0072 and 0100.

    Code reads the boxes, never the name. ``counts_as`` is what finance and analytics count its clients' events as
    (``finance.models.client_type_answer``), before any Workday fund: a client can have the student organization fund on
    file and still be a department. It never decides what an event is charged, which is ``is_sga_funded``'s.
    """
    class CountsAs(models.TextChoices):
        STUDENT_ORG = 'student_org', 'Student organization'
        DEPARTMENT = 'department', 'Department'
        EXTERNAL = 'external', 'Outside client'
        INTERNAL = 'internal', "LNL's own"

    name = models.CharField(max_length=64, unique=True)
    order = models.PositiveSmallIntegerField(default=0, help_text="Where it comes in lists; lowest first.")
    expects_sga_funding = models.BooleanField(
        default=False, verbose_name="expects SGA funding",
        help_text="Warn when an event it pays for isn't ticked SGA-funded, as SGA usually pays for these clients.")
    counts_as = models.CharField(
        max_length=16, choices=CountsAs.choices, blank=True,
        help_text="What finance and analytics count its clients' events as. Leave empty to go by the Workday fund.")

    class Meta:
        ordering = ['order', 'name']
        verbose_name = "client category"
        verbose_name_plural = "client categories"

    def __str__(self):
        return self.name


class Organization(models.Model):
    """A client: a student group, department or person LNL works for. Pages call it a client; the code says
    organization (or org).

    ``user_in_charge`` owns it and ``associated_users`` can act for it. ``workday_fund`` and ``worktag`` are where
    it pays from; finance's billing confirms them with the client for every event. ``category`` says what sort of
    client it is, and ``delinquent`` marks one that owes LNL money (approving its events warns). ``archived`` takes it
    off the client pickers and the Clients page, where officers can switch to the archived ones. ``locked`` makes the
    name and owner read-only on the client form.
    """
    icon = 'mortarboard'
    name = models.CharField(max_length=128, unique=True)
    shortname = models.CharField("Short name", max_length=8, null=True, blank=True)
    email = models.EmailField(null=True, blank=True, verbose_name="normal_email_unused")
    exec_email = models.EmailField(null=True, verbose_name="Email")

    email_exec = models.BooleanField(default=True)
    email_normal = models.BooleanField(default=False)
    address = models.TextField(null=True, blank=True)
    phone = models.CharField(max_length=32)

    workday_fund = models.IntegerField(null=True, blank=True)
    get_workday_fund_display = fund_name
    worktag = models.CharField(max_length=10, null=True, blank=True)

    user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='orgowner')
    associated_users = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='orgusers')

    associated_orgs = models.ManyToManyField("self", blank=True, verbose_name="Associated clients")

    notes = models.TextField(null=True, blank=True)
    category = models.ForeignKey(ClientCategory, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='clients')
    delinquent = models.BooleanField(default=False)

    last_updated = models.DateTimeField(auto_now=True)
    archived = models.BooleanField(default=False)

    locked = models.BooleanField(default=False, blank=True)

    def save(self, *args, **kwargs):
        """A US phone number is stored as (508) 555-0100 (``data.phones``)."""
        self.phone = tidy(self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    @property
    def eventcount(self):
        """How many events list this client. Unused."""
        return self.events.count()

    @property
    def retname(self):
        """The short name if there is one, otherwise the full name."""
        return self.shortname or self.name

    def get_absolute_url(self):
        return reverse('orgs:detail', args=[self.id])

    class Meta:
        ordering = ['name']
        verbose_name = "client"
        permissions = (('view_org', 'See an Organization\'s basic properties'),
                       ('list_org_events', 'View an Org\'s non-hidden events'),
                       ('list_org_hidden_events', 'View an Org\'s hidden events'),
                       ('edit_org', 'Edit an Org\'s name and description'),
                       ('show_org_billing', 'See an Org\'s account and billing info'),
                       ('edit_org_billing', 'Modify an Org\'s account and billing info'),
                       ('list_org_members', 'View who is in an Org'),
                       ('edit_org_members', 'Edit who is in an Org'),
                       ('create_org_event', 'Create an event in an Org\'s name'),
                       ('view_verifications', 'Show proofs of Org account ownership'),
                       ('create_verifications', 'Create proofs of Org account ownership'),
                       ('transfer_org_ownership', 'Give an Org a new owner'),
                       ('add_org', 'Create an Organization'),
                       ('deprecate_org', 'Mark an Organization as defunct'),
                       ('view_org_notes', 'View internal notes for an org'))


class OrganizationTransfer(models.Model):
    """A request to hand a client to a new owner. The link (``uuid``) is emailed to the current owner and the client's exec
    address. Until ``expiry`` the page it opens has an Accept button that completes the transfer, for whoever may
    (``views.orgs.org_acceptxfer``)."""
    initiator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_initiated")
    new_user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_new")
    old_user_in_charge = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="xfer_old")
    org = models.ForeignKey(Organization, on_delete=models.CASCADE)
    uuid = models.UUIDField()  # the ID in the emailed link
    created = models.DateTimeField(auto_now=True)
    completed_on = models.DateTimeField(null=True, blank=True)
    expiry = models.DateTimeField(null=True, blank=True)
    completed = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'client transfer'

    def __str__(self):
        return '%s to %s' % (self.org, self.new_user_in_charge)

    @property
    def is_expired(self):
        """True once the transfer is done or its link has run out."""
        if self.completed:
            return True
        # No expiry, which the admin allows, counts as run out, never as a link that works for good
        elif self.expiry is None or datetime.datetime.now(datetime.timezone.utc) > self.expiry:
            return True
        return False


class OrgBillingVerificationEvent(models.Model):
    """A note that someone checked a client's billing details (fund and worktag) on a date."""
    org = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="verifications")
    date = models.DateField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name="verification_events")
    note = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ['-date', '-id']
        get_latest_by = 'id'


class Hours(models.Model):
    """The hours one person worked on an event in one category, or in none ("General"). One row per person, event and
    category (or service, on older rows), which ``events.crew.file_hours`` and the hours form see to."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="hours")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, null=True, blank=True, related_name='hours')
    service = models.ForeignKey('Service', on_delete=models.PROTECT, related_name="hours", null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hours")
    hours = models.DecimalField(null=True, max_digits=7, decimal_places=2, blank=True)
    position = models.ForeignKey('Position', on_delete=models.SET_NULL, null=True, blank=True, related_name='hours',
                                 editable=False)
    typed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='+', editable=False,
                                 help_text="Who typed them, when they didn't come from the person's own check-out.")

    def __str__(self):
        return u'%s (%s)' % (self.event, self.user)

    class Meta:
        verbose_name = 'hours'
        verbose_name_plural = 'hours'
        unique_together = ('event', 'user', 'service')
        ordering = ('event',)


@reversion.register(follow=['areas'])
class Position(models.Model):
    """One person in one department of an event's crew, or one still wanted (``events/crew.py``). A **crew chief** is in
    charge: they owe a report and can change the event and its crew, and is usually an active member, alumni or an
    officer (``crew.may_be_chief``): anyone else takes a tick to save. **Assigned crew** are anyone expected to show up for a job.
    Each row covers exactly one department (its one ``PositionArea``), with a role typed as free text, and a chief can
    be marked as the department's lead, which is only a label. Someone in two departments has two rows; one person has
    one row per department, which the form and ``interest.assign`` keep, since the department is in a table of its own.
    Stagehands have no row: they sign up (``CrewSignup``) or just check in.

    On a group instead of an event, it is copied onto each of the group's events, and ``from_group`` is what it was
    copied from."""
    CHIEF = 'chief'
    ASSIGNED = 'assigned'
    TIERS = ((CHIEF, 'Crew chief'), (ASSIGNED, 'Assigned crew'))

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='positions')
    tier = models.CharField(max_length=8, choices=TIERS, default=ASSIGNED)
    role = models.CharField(max_length=64, blank=True,
                            help_text="Their job, if any, such as LD or A1.")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                               related_name='positions', help_text="Leave empty while somebody is still wanted.")
    call_time = models.DateTimeField(null=True, blank=True,
                                     help_text="When to arrive, if they were given a time. Hours don't depend on it.")
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='positions',
                                         help_text="The occurrences they are called for. None means the whole event.")
    from_group = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                   related_name='copies')

    class Meta:
        ordering = ['-tier', 'pk']  # crew chiefs first: 'chief' sorts after 'assigned'

    def __str__(self):
        return '%s: %s' % (self.job, self.person or 'wanted')

    @property
    def is_chief(self):
        return self.tier == self.CHIEF

    @property
    def job(self):
        """What they are, in a few words: "Crew chief", "Crew chief, LD", "A2" or "Assigned crew"."""
        if self.is_chief:
            return ', '.join(part for part in ('Crew chief', self.role) if part)
        return self.role or 'Assigned crew'

    @property
    def department(self):
        """The department the row covers, or None for one saved before it had one. Prefetch ``areas__category``."""
        area = next(iter(self.areas.all()), None)
        return area.category if area else None

    @property
    def is_lead(self):
        """Whether they lead their department. A label only. Prefetch ``areas__category``."""
        return any(area.is_lead for area in self.areas.all())

    @property
    def departments(self):
        """Their departments as words, the leads marked: "Lighting (lead), Sound". Prefetch ``areas__category``."""
        return ', '.join('%s%s' % (area.category, ' (lead)' if area.is_lead else '') for area in self.areas.all())

    @property
    def lead_label(self):
        """The departments they lead, as "Lighting lead", or "" when none. Prefetch ``areas__category``."""
        return ', '.join('%s lead' % area.category for area in self.areas.all() if area.is_lead)

    def save(self, *args, **kwargs):
        """Once somebody has it, nobody is waiting for it. A row made just now has nobody waiting yet."""
        new = self._state.adding
        super().save(*args, **kwargs)
        if self.person_id and not new:
            self.interests.all().delete()


class CrewInvite(models.Model):
    """One calendar entry sent to someone on an event's crew, as it was sent, so the invite job (``events/invites.py``)
    sends only what changed: an update with the next ``sequence``, or a cancellation. It keeps what a cancellation
    needs, so one still goes if the event is deleted. Not in the history: it is a record of emails."""
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crew_invites')
    event = models.ForeignKey(BaseEvent, on_delete=models.SET_NULL, null=True, blank=True, related_name='crew_invites')
    uid = models.CharField(max_length=128, unique=True)
    sequence = models.PositiveIntegerField(default=0)
    summary = models.CharField(max_length=255)
    start = models.DateTimeField()
    end = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    sent = models.CharField(max_length=64, help_text="A digest of what was sent, to tell when it changes.")
    canceled = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return '%s for %s' % (self.summary, self.person)


class CalendarFollow(models.Model):
    """Someone who asked for an event in their calendar (*Add to my calendar*, or the box on a stagehand sign-up). The
    invite job keeps it there while they can see it (``events/invites.py``). Leaving the sign-up removes it."""
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calendar_follows')
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='followers')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['person', 'event'], name='one_follow_per_person_and_event')]


@reversion.register()
class PositionArea(models.Model):
    """The department a crew row covers, and whether they are its lead: one per row (``Position``). Being lead only
    tells people who is in charge of that department; it changes nothing else."""
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name='areas')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='crew_areas')
    is_lead = models.BooleanField(default=False, verbose_name="Lead",
                                  help_text="In charge of this department. A label only.")

    class Meta:
        ordering = ['category__order', 'category__name']
        constraints = [models.UniqueConstraint(fields=['position', 'category'], name='one_area_per_crew_row_and_category')]

    def __str__(self):
        return '%s%s' % (self.category, ' (lead)' if self.is_lead else '')


class PositionInterest(models.Model):
    """A member asking for an open position (``events/interest.py``). Deleted once somebody has it."""
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name='interests')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='position_interests')
    note = models.CharField(max_length=255, blank=True)
    asked_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['asked_on']
        unique_together = ('position', 'person')

    def __str__(self):
        return '%s would like to be %s' % (self.person, self.position)


class CrewSignup(models.Model):
    """Someone who said they are coming to crew an event, so its crew chiefs know who to expect. Not binding. A
    stagehand can say they'll be late (``arrives``) or have to leave early (``leaves``); either left empty means from
    the start, or to the end. Only a plan: hours still come from checking in and out."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name='signups')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crew_signups')
    occurrences = models.ManyToManyField('EventOccurrence', blank=True, related_name='signups')
    note = models.CharField(max_length=128, blank=True)
    arrives = models.DateTimeField(null=True, blank=True, help_text="When they'll get there, if late. Empty: from the start.")
    leaves = models.DateTimeField(null=True, blank=True, help_text="When they have to leave, if early. Empty: to the end.")
    signed_up_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['signed_up_on']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_signup_per_person_and_event')]

    def __str__(self):
        return '%s for %s' % (self.person, self.event)

    @property
    def hours_text(self):
        """Their times in a few words: "from 7:00 PM", "until 9:30 PM", "7:00 PM to 9:30 PM", or "" for the whole
        time."""
        def at(moment):
            return time_format(timezone.localtime(moment), 'TIME_FORMAT')
        if self.arrives and self.leaves:
            return '%s to %s' % (at(self.arrives), at(self.leaves))
        if self.arrives:
            return 'from %s' % at(self.arrives)
        if self.leaves:
            return 'until %s' % at(self.leaves)
        return ''


class ReportReminder(models.Model):
    """A log of the reminders about reports and hours, for an event or a group. The email is built from this row."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True,
                              related_name="ccreportreminders")
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    crew_chief = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ccreportreminders")
    sent = models.DateTimeField(auto_now_add=True)


def attachment_file_name(instance, filename):
    """Where an attachment is stored: ``eventuploads/<event id>/<random name>``, or ``eventuploads/groups/<group id>/``
    for a group's. The name it was uploaded under is kept in ``original_name``."""
    owner = ['groups', str(instance.group_id)] if instance.group_id else [str(instance.event_id)]
    return '/'.join(['eventuploads', *owner, random_file_name(filename)])


class EventAttachment(models.Model):
    """A file on an event, such as a rider, floor plan or audio track, or a link to one kept somewhere else, optionally
    tagged with the services it is for. ``externally_uploaded`` marks files a client added, from either files page. One
    on a group instead (``group``) is for all its events, such as the stage plot of a weekend's shows.

    The file is private: ``events:attachment`` sends it, to those who can see the event, and ``events:group-attachment``
    one on a group, to those who can open the group's page."""
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name="attachments")
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="attachments")
    for_service = models.ManyToManyField(Service, blank=True, related_name="attachments")
    attachment = PrivateFileField("file", upload_to=attachment_file_name, blank=True)
    link = models.URLField(max_length=500, blank=True, help_text="For something kept in SharePoint or Google Drive.")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    editable=False, related_name='+')
    original_name = models.CharField(max_length=255, blank=True, default="", editable=False,
                                     help_text="The file's name when it was uploaded. Empty on older files, which are "
                                               "stored under that name.")
    note = models.TextField(null=True, blank=True, default="")
    externally_uploaded = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        """Remember a new file's name before it is stored under a random one."""
        if self.attachment and not self.attachment._committed:
            self.original_name = os.path.basename(self.attachment.name)[:255]
        super().save(*args, **kwargs)

    @property
    def file_name(self):
        """The name people know the file by."""
        if self.link and not self.attachment:
            return urlsplit(self.link).netloc
        return self.original_name or os.path.basename(self.attachment.name)

    def clean(self):
        if bool(self.attachment) == bool(self.link):
            raise ValidationError('Add a file or a link, one or the other.')

    @property
    def address(self):
        """Where to open it: our own page that sends the file, or the place it is kept."""
        return self.attachment.url if self.attachment else self.link

    def private_file_url(self):
        if self.group_id:
            return reverse('events:group-attachment', args=[self.group_id, self.pk])
        return reverse('events:attachment', args=[self.event_id, self.pk])

    class Meta:
        constraints = [models.CheckConstraint(
            condition=models.Q(event__isnull=False, group__isnull=True) | models.Q(event__isnull=True, group__isnull=False),
            name='attachment_on_an_event_or_a_group')]


delete_files_with_rows(EventAttachment, 'attachment')


class PullItem(models.Model):
    """One line of an event's pull list: gear to bring, and where it is kept. The places to pull from are the locations
    marked ``holds_equipment`` in the admin.

    On an event whose kind is priced item by item (``EventKind.priced_by_gear``, renting LNL's gear out), a line can carry
    a price: ``unit_price`` for each item, for each ``per`` (a week, a day or the whole rental), charged for ``periods``
    of them, which when empty are worked out from the event's start and end. A line with no price is not charged, which
    is every line on any other event. ``pulled`` is ticked when the gear goes out, and on those kinds ``returned`` when it
    comes back, so what went out is never lost (``docs/plans/equipment-rentals.md``).
    """
    WEEK, DAY, RENTAL = 'week', 'day', 'rental'
    # The arithmetic depends on these, so they are fixed here rather than edited in the admin
    PER = ((WEEK, 'week'), (DAY, 'day'), (RENTAL, 'rental'))

    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='pull_list')
    #: A group's own pull list, the gear its shared rig needs. Never priced: a group has no charges of its own.
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='pull_list')
    quantity = models.PositiveSmallIntegerField(default=1)
    item = models.CharField(max_length=128)
    source = models.ForeignKey(Location, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                               verbose_name="pull from")
    note = models.CharField(max_length=128, blank=True)
    pulled = models.BooleanField(default=False)
    returned = models.BooleanField(default=False, verbose_name="back",
                                   help_text="Ticked when the gear comes back. Only a kind priced item by item shows it.")
    unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, verbose_name="price each",
                                     help_text="For each item, for each week, day or the whole rental. Empty: not "
                                               "charged.")
    per = models.CharField(max_length=8, choices=PER, default=WEEK)
    periods = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="how many",
                                               help_text="Weeks or days charged. Empty: from the event's start and end.")

    class Meta:
        ordering = ['pk']
        constraints = [models.CheckConstraint(
            condition=models.Q(event__isnull=False, group__isnull=True) | models.Q(event__isnull=True, group__isnull=False),
            name='pull_item_on_an_event_or_a_group')]

    @property
    def still_out(self):
        """True for a line that went out and hasn't come back."""
        return self.pulled and not self.returned

    @property
    def charged(self):
        """True for a line with a price, which counts in the event's price."""
        return self.unit_price is not None

    @property
    def period_count(self):
        """How many weeks or days the line is charged for: ``periods``, else the event's length in whole weeks or days,
        rounded up and at least one. A line priced for the whole rental is one."""
        if self.per == self.RENTAL:
            return 1
        if self.periods:
            return self.periods
        # By the clock on the wall: a week that has a clock change in it is still a week
        length = timezone.make_naive(self.event.datetime_end) - timezone.make_naive(self.event.datetime_start)
        unit = datetime.timedelta(weeks=1) if self.per == self.WEEK else datetime.timedelta(days=1)
        return max(1, -(-length // unit))

    @property
    def each_total(self):
        """One item for the whole time: the price each times how many weeks or days. Zero for a line with no price."""
        if not self.charged:
            return decimal.Decimal('0.00')
        return self.period_count * self.unit_price

    @property
    def totalcost(self):
        """Quantity times the price each times how many weeks or days. Zero for a line with no price."""
        return self.quantity * self.each_total

    @property
    def terms(self):
        """How the line is charged, in words for quotes and bills: "$10.00 each a week, 2 weeks"."""
        if not self.charged:
            return ''
        if self.per == self.RENTAL:
            return '$%s each for the rental' % self.unit_price
        count = self.period_count
        return '$%s each a %s, %d %s%s' % (self.unit_price, self.per, count, self.per, '' if count == 1 else 's')

    def __str__(self):
        return '%d x %s' % (self.quantity, self.item)


@reversion.register()
class EventArbitrary(models.Model):
    """A one-off charge on an event, with a name, unit price and quantity. A negative price is a credit.

    Finance calls these one-offs. An SGA-funded event still pays them.
    """
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, related_name="arbitraryfees")
    key_name = models.CharField(max_length=64)
    key_value = models.DecimalField(max_digits=8, decimal_places=2)
    key_quantity = models.PositiveSmallIntegerField(default=1)

    class Meta:
        verbose_name = 'one-off charge'

    @property
    def totalcost(self):
        """Unit price times quantity."""
        return self.key_value * self.key_quantity

    @property
    def negative(self):
        """True for a credit (or a $0 line)."""
        if self.totalcost > 0:
            return False
        return True

    @property
    def abs_cost(self):
        """The total without its sign, for showing credits."""
        return abs(self.totalcost)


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


class SurveyQuestion(models.Model):
    """One question on the post-event survey (``events/surveys.py``), edited in the admin.

    Once someone has answered a question its wording is fixed, so old answers keep meaning what they did: untick it and
    add a new one instead."""
    class Type(models.TextChoices):
        RATING = 'rating', 'Rating, Poor to Excellent'
        AGREEMENT = 'agreement', 'Agreement, Strongly disagree to Strongly agree'
        CHOICE = 'choice', 'Pick one from a list'
        TEXT = 'text', 'Written answer'

    class Area(models.TextChoices):
        VP = 'vp', 'VP'
        CREW = 'crew', 'Crew'
        PRICELIST = 'pricelist', 'Price list'
        OVERALL = 'overall', 'LNL'

    text = models.CharField(max_length=255)
    short_label = models.CharField(max_length=40, help_text="What the dashboard's charts call it.")
    type = models.CharField(max_length=10, choices=Type.choices)
    choices = models.TextField(blank=True, help_text="For a list to pick from: one choice on each line.")
    area = models.CharField(max_length=10, choices=Area.choices, blank=True,
                            help_text="Which of the dashboard's scores a rating counts towards.")
    category = models.ForeignKey('Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                 help_text="Only asked when the event has this kind of service.")
    skip_if_free = models.BooleanField(default=False, help_text="Not asked when the client pays nothing.")
    active = models.BooleanField(default=True, help_text="Asked from now on. Untick to retire a question.")
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")
    old_field = models.CharField(max_length=40, blank=True, editable=False,
                                 help_text="The PostEventSurvey column with the earlier answers to this question.")

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return self.text

    @property
    def is_rating(self):
        return self.type in (self.Type.RATING, self.Type.AGREEMENT)

    @property
    def options(self):
        """The answers offered, as a form field wants them."""
        if self.type == self.Type.RATING:
            return EXCELLENCE_CHOICES
        if self.type == self.Type.AGREEMENT:
            return AGREEMENT_CHOICES
        return [(line.strip(), line.strip()) for line in self.choices.splitlines() if line.strip()]

    def clean(self):
        if self.type == self.Type.CHOICE and len(self.options) < 2:
            raise ValidationError({'choices': "List at least two choices, one on each line."})
        if self.area and not self.is_rating:
            raise ValidationError({'area': "Only a rating can count towards a score."})


class SurveyResponse(models.Model):
    """One person's answers about one event, or with ``group`` about all of a group's events: those are kept on the
    group's last event, so whatever counts answers by event counts the group once."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name='survey_responses')
    group = models.ForeignKey(EventGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='survey_responses',
                              help_text="Answered for the whole group, on its one survey.")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='survey_responses')
    submitted_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['event', 'person']
        constraints = [models.UniqueConstraint(fields=['event', 'person'], name='one_survey_per_person_and_event')]

    def __str__(self):
        return '%s by %s' % (self.event, self.person)


class SurveyAnswer(models.Model):
    """One answer. A rating is in ``score``, where -1 is "Not applicable"; anything else is in ``text``."""
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(SurveyQuestion, on_delete=models.PROTECT, related_name='answers')
    score = models.SmallIntegerField(null=True, blank=True)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ['question__order', 'pk']

    def __str__(self):
        return '%s: %s' % (self.question, self.text if self.score is None else self.score)


class PostEventSurvey(models.Model):
    """Answers to the post-event survey from before its questions were rows. Only read now, by ``events/surveys.py``; new
    answers are ``SurveyResponse`` and ``SurveyAnswer``."""
    event = models.ForeignKey(BaseEvent, on_delete=models.PROTECT, related_name="surveys")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='surveys')

    # Rating questions (Poor to Excellent).
    services_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES,
        verbose_name='Please rate the overall quality of the services Lens and Lights provided.'
    )
    lighting_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the lighting?'
    )
    sound_quality = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How satisfied were you with the sound system?'
    )
    work_order_method = models.IntegerField(choices=(
        (None, 'Please select...'),
        (1, 'Via the website at lnl.wpi.edu/workorder'),
        (2, 'Emailed lnl@wpi.edu'),
        (3, 'Emailed an LNL representative directly'),
        (4, 'By phone'),
        (5, 'In person'),
        (0, 'Other'),
        (-1, 'I don\'t know')
    ), verbose_name='How did you submit the workorder?')
    work_order_experience = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate your overall experience using the workorder tool?',
        null=True, blank=True, default=-1
    )
    work_order_ease = models.IntegerField(
        choices=EXCELLENCE_CHOICES, verbose_name='How would you rate the workorder tool\'s clarity and ease of use?',
        null=True, blank=True, default=-1
    )
    work_order_comments = models.TextField(
        blank=True,
        verbose_name="Please provide any additional comments you may have regarding your experience with the workorder "
                     "tool. Is there anything you would like to see us improve?"
    )

    # Agreement questions (Strongly disagree to Strongly agree).
    communication_responsiveness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='Lens and Lights was responsive to my communications.'
    )
    pricelist_ux = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='It was easy to determine which services to request and I had no problem finding what I needed.'
    )
    setup_on_time = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='My event was set up and the crew was ready on time.'
    )
    crew_respectfulness = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='When interacting with the crew, they were helpful and respectful.'
    )
    price_appropriate = models.IntegerField(
        choices=AGREEMENT_CHOICES,
        verbose_name='The price quoted for the event matched my expectations and was appropriate for the services provided.'
    )
    customer_would_return = models.IntegerField(
        choices=AGREEMENT_CHOICES, verbose_name='I would use Lens and Lights in the future.'
    )

    comments = models.TextField(blank=True, verbose_name='Please use this area to provide any additional feedback you '
                                                         'may have about your event.')

    def __str__(self):
        return 'Post-event survey for {} by {}'.format(self.event, self.person)

    class Meta:
        verbose_name = 'old survey response'
        permissions = (
            ("view_posteventsurveyresults", "View post-event survey results"),
        )
        ordering = ['event', 'person']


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


class CrewAttendanceRecord(models.Model):
    """One crew member's check-in to an event, and their check-out once they leave. ``active`` is true while they
    are checked in. ``forgot`` marks one nobody checked out of; until someone says when they left, it has no
    ``checkout`` and gave no hours."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_records")
    event = models.ForeignKey(Event2019, on_delete=models.SET_NULL, null=True, related_name="crew_attendance")
    checkin = models.DateTimeField(default=timezone.now)
    checkout = models.DateTimeField(blank=True, null=True)
    active = models.BooleanField(default=True)
    position = models.ForeignKey('Position', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                 editable=False)
    forgot = models.BooleanField(default=False, editable=False)

    def __str__(self):
        return '%s - %s' % (self.user.name, self.event.event_name if self.event else 'a deleted event')


def days_in_order(value):
    """Refuses anything but days from 1 to 365 with commas between, each later than the one before."""
    days = [int(day) if day.strip().isdecimal() else 0 for day in value.split(',')]
    if not all(1 <= day <= 365 for day in days) or days != sorted(set(days)):
        raise ValidationError('Give days from 1 to 365, soonest first, with commas between: 1, 8, 15, 22.')


class EventRules(SettingsRow):
    """The numbers events go by, and what a quote says, set in the admin. One row (``load``)."""
    survey_send_days = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(1)], verbose_name='Survey sent within (days)',
        help_text='An event that ended longer ago than this gets no survey.')
    survey_open_days = models.PositiveSmallIntegerField(
        default=60, verbose_name='Survey open for (days)', help_text='How long after the event it takes answers.')
    report_reminder_days = models.CharField(
        max_length=100, default='1, 8, 15, 22', validators=[days_in_order], verbose_name='Report reminders',
        help_text='How many days after the event a crew chief is reminded of a missing report or hours, soonest first.')
    check_in_hours = models.PositiveSmallIntegerField(
        default=5, validators=[MaxValueValidator(168)], verbose_name='Check-in stays open (hours)',
        help_text="How long after an event's last occurrence ends crew can still check in or out. The event can't "
                  "close before then.")
    missing_payer_days = models.PositiveSmallIntegerField(
        default=21, validators=[MinValueValidator(1)], verbose_name='Look for a missing payer (days ahead)',
        help_text="For the weekly email and the Treasurer's Home.")
    missing_chief_days = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1)], verbose_name='Look for a missing crew chief (days ahead)',
        help_text="For the daily email and the Vice President's Home.")
    quote_days = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1)], verbose_name='A quote is good for (days)',
        help_text='The day it expires is printed on it.')
    quote_note = models.TextField(
        blank=True, verbose_name='On quotes and estimates',
        help_text="Under the total, after the kind's own terms. One already made keeps its words.",
        default='This is a quote of the expected charges based on the current information from the client. Charges may '
                'change based on a variety of factors, including additional requests or information from the client, even '
                'those received day-of at the event. We will do our best to inform the listed contact of any charges in '
                'advance, but this is not guaranteed.')
    invite_merge_hours = models.PositiveSmallIntegerField(
        default=4, verbose_name='Join calendar entries less apart than (hours)',
        help_text="A crew member's pieces of an event less than this far apart are one calendar entry: a sound check "
                  "and the show that evening.")
    invite_long_hours = models.PositiveSmallIntegerField(
        default=18, validators=[MinValueValidator(1)], verbose_name='Not working time from (hours)',
        help_text="An event this long or longer with no parts inside it, such as a rental or a run of shows, is an "
                  "all-day entry on its first and last days, shown as free, in the crew's calendars.")
    group_quote_note = models.TextField(
        blank=True, verbose_name="On a group's quotes and estimates", help_text='On the page that lists its events.',
        default='These are the expected charges based on what the client has told us so far. They may change if the events '
                'do. We will do our best to tell the listed contact about any change in advance.')

    class Meta:
        verbose_name = verbose_name_plural = 'event rules'

    def __str__(self):
        return 'Event rules'

    def clean(self):
        if self.survey_open_days is not None and self.survey_send_days is not None \
                and self.survey_open_days <= self.survey_send_days:
            raise ValidationError({'survey_open_days': 'Keep it open for longer than it can take to be sent, or some would '
                                                       'arrive closed.'})

    @property
    def remind_after(self):
        """The days of the report reminders, as numbers."""
        return [int(day) for day in self.report_reminder_days.split(',')]
def call_picture_name(instance, filename):
    """Unused: where a card's picture was stored before pictures moved to the event (migration 0097 still names it)."""
    return '/'.join(['eventuploads', 'calls', str(instance.call_id), random_file_name(filename)])


@reversion.register()
class CrewCall(models.Model):
    """A call for crew chief interest: events and groups exec picks, which members say they would chief, answering the
    call's questions (``events/calls.py``, ``docs/plans/cc-interest.md``). The site sends nothing about a call; exec
    announces it."""
    DRAFT, PUBLISHED, OPEN, CLOSED = 'draft', 'published', 'open', 'closed'
    STATUSES = ((DRAFT, 'Draft'), (PUBLISHED, 'Published'), (OPEN, 'Open'), (CLOSED, 'Closed'))
    title = models.CharField(max_length=128)
    intro = models.TextField("Introduction", blank=True, help_text="Shown above the events, for members.")
    status = models.CharField(max_length=16, choices=STATUSES, default=DRAFT, editable=False)
    closes = models.DateTimeField(null=True, blank=True, help_text="Answers stop at this time. Leave it empty to close "
                                                                   "it by hand.")
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                editable=False, related_name='+')
    made_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-made_on']
        permissions = (('make_crew_calls', 'Make calls for crew chief interest'),)

    def __str__(self):
        return self.title

    @property
    def state(self):
        """The status, counting an open call past its closing time as closed."""
        if self.status == self.OPEN and self.closes and self.closes <= timezone.now():
            return self.CLOSED
        return self.status

    def get_state_display(self):
        return dict(self.STATUSES)[self.state]

    def get_absolute_url(self):
        return reverse('events:call', args=[self.pk])


@reversion.register()
class CallOption(models.Model):
    """One event or one group in a call, shown as a card. A group is one option for all its days: its crew chiefs go on
    the group's crew."""
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, related_name='options')
    event = models.ForeignKey(BaseEvent, on_delete=models.CASCADE, null=True, blank=True, related_name='call_options')
    group = models.ForeignKey(EventGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='call_options')
    order = models.PositiveSmallIntegerField(default=100, help_text="Where it comes in the call. Lowest first.")
    services = models.ManyToManyField(Service, blank=True, related_name='+', help_text="The services the card shows.")
    added_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.CheckConstraint(condition=Q(event__isnull=True, group__isnull=False) |
                                   Q(event__isnull=False, group__isnull=True), name='call_option_event_or_group'),
            models.UniqueConstraint(fields=['call', 'event'], name='call_option_event_once'),
            models.UniqueConstraint(fields=['call', 'group'], name='call_option_group_once'),
        ]

    def __str__(self):
        return str(self.event or self.group)


@reversion.register()
class CallChoice(models.Model):
    """What members tick on an option: crew chief of a department, with an optional role ("Sound (Monitors)"). The
    pitch says what is special about it on this event."""
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, related_name='choices')
    department = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='+')
    role = models.CharField(max_length=64, blank=True, help_text="Splits a department, such as FOH or Monitors. It "
                                                                 "fills in the crew chief's role.")
    pitch = models.TextField(blank=True)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return '%s (%s)' % (self.department, self.role) if self.role else str(self.department)


@reversion.register()
class CallQuestion(models.Model):
    """A question in calls. With neither a call nor an option it is a standard question, edited in the admin and
    copied into calls, so changing it never changes a call already made: onto each event put in a call
    (``per_event``), or into the call once. On a call it is asked once in that call; on an option, only about that event
    or group, of those who tick something on it."""
    SHORT, LONG, TICKS, DEPARTMENTS = 'short', 'long', 'ticks', 'departments'
    KINDS = ((SHORT, 'Short answer'), (LONG, 'Long answer'), (TICKS, 'Tick boxes'),
             (DEPARTMENTS, 'Tick boxes of the departments'))
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, null=True, blank=True, related_name='questions')
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, null=True, blank=True, related_name='questions')
    text = models.CharField(max_length=255)
    kind = models.CharField(max_length=16, choices=KINDS, default=SHORT)
    choices = models.TextField(blank=True, help_text="For tick boxes: one per line.")
    required = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=100, help_text="Lowest first.")
    active = models.BooleanField(default=True, help_text="A standard question that is ticked is copied into new calls.")
    per_event = models.BooleanField(
        "Ask about each event", default=True,
        help_text="A standard question: ticked, it is copied onto each event put in a call, and members see it once they "
                  "tick something on that event; unticked, it is asked once in the call.")

    class Meta:
        ordering = ['order', 'pk']
        verbose_name = 'crew chief call question'

    def __str__(self):
        return self.text

    @property
    def choice_list(self):
        """What a tick box question offers."""
        if self.kind == self.DEPARTMENTS:
            return [str(department) for department in Category.objects.all()]
        return [line.strip() for line in self.choices.splitlines() if line.strip()] if self.kind == self.TICKS else []


delete_files_with_rows(Event2019, 'picture')
delete_files_with_rows(EventGroup, 'picture')


@reversion.register()
class CallAnswer(models.Model):
    """One member's answer to a call: their replies to its questions, and what they ticked on each card
    (``OptionAnswer``). They change it until the call closes. Only exec and AVPs read it (``events.see_crew_interest``);
    it is kept for good."""
    call = models.ForeignKey(CrewCall, on_delete=models.CASCADE, related_name='answers')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='call_answers')
    answered_on = models.DateTimeField(auto_now_add=True)
    changed_on = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['answered_on']
        constraints = [models.UniqueConstraint(fields=['call', 'person'], name='call_answer_once')]

    def __str__(self):
        return '%s on %s' % (self.person, self.call)


@reversion.register()
class CallReply(models.Model):
    """A reply to one question, of the call or of a card. Ticked boxes are one per line."""
    answer = models.ForeignKey(CallAnswer, on_delete=models.CASCADE, related_name='replies')
    question = models.ForeignKey(CallQuestion, on_delete=models.CASCADE, related_name='replies')
    text = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['answer', 'question'], name='call_reply_once')]


@reversion.register()
class OptionAnswer(models.Model):
    """What a member ticked on one card. A card they ticked nothing on has none: they aren't interested. Their replies
    to its questions are ``CallReply`` rows."""
    answer = models.ForeignKey(CallAnswer, on_delete=models.CASCADE, related_name='options')
    option = models.ForeignKey(CallOption, on_delete=models.CASCADE, related_name='answers')
    choices = models.ManyToManyField(CallChoice, blank=True, related_name='answers')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['answer', 'option'], name='option_answer_once')]


def slide_picture_name(instance, filename):
    """Where a slide's own picture is stored: ``eventuploads/slides/<deck id>/<random name>``."""
    return '/'.join(['eventuploads', 'slides', str(instance.deck_id), random_file_name(filename)])


@reversion.register()
class SlideDeck(models.Model):
    """The slides for one general body meeting (``docs/plans/gbm-slides.md``): events and groups in an order, each drawn
    from the event every time (``events/decks.py``). Exec makes them (``events.make_slide_decks``); members see them
    once shared. Kept for good."""
    title = models.CharField(max_length=128)
    shared = models.BooleanField(default=False, editable=False)
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                editable=False, related_name='+')
    made_on = models.DateTimeField(auto_now_add=True)
    changed_on = models.DateTimeField(auto_now=True)
    downloaded_on = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['-made_on', '-pk']
        verbose_name = 'GBM slide deck'
        permissions = (('make_slide_decks', 'Make the GBM slide decks'),)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('events:deck', args=[self.pk])


@reversion.register()
class DeckSlide(models.Model):
    """One event's or group's slide in a deck: where it comes, the VP's own line, and the overrides. An override
    replaces what the event says until it is cleared. A slide whose event or group was deleted keeps its row, with
    neither, so the deck can say one went."""
    deck = models.ForeignKey(SlideDeck, on_delete=models.CASCADE, related_name='slides')
    event = models.ForeignKey(BaseEvent, on_delete=models.SET_NULL, null=True, blank=True, related_name='deck_slides')
    group = models.ForeignKey(EventGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='deck_slides')
    order = models.PositiveSmallIntegerField(default=100)
    line = models.CharField("Your line", max_length=200, blank=True,
                            help_text="Shown under the event's details, such as Load-in at 4 PM.")
    list_parts = models.BooleanField("List its parts", default=False,
                                     help_text="Each part on the calendar, or each event of a group, with its time.")
    title = models.CharField(max_length=128, blank=True, help_text="Instead of the event's name.")
    when = models.CharField(max_length=128, blank=True, help_text="Instead of the event's day and time.")
    where = models.CharField(max_length=128, blank=True, help_text="Instead of the event's place and client.")
    picture = PrivateFileField(upload_to=slide_picture_name, blank=True, help_text="Instead of the event's picture.")
    hide_picture = models.BooleanField(default=False)
    hide_pitches = models.BooleanField(default=False)
    hide_services = models.BooleanField(default=False)
    hidden_departments = models.ManyToManyField(Category, blank=True, related_name='+')
    #: A department's chief line written by hand, by the department's id, such as {"3": "Sam and Alex"}.
    chief_lines = models.JSONField(default=dict, blank=True)
    #: What the event said when each override was written (``decks.plain``), to notice an override hiding a change.
    override_basis = models.JSONField(default=dict, blank=True, editable=False)
    #: What the slide said when it was last downloaded (``decks.fingerprint``), to notice it changing since.
    downloaded = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.CheckConstraint(condition=Q(event__isnull=True) | Q(group__isnull=True),
                                   name='deck_slide_event_or_group'),
        ]

    def __str__(self):
        return str(self.event or self.group or 'A deleted event')

    def private_file_url(self):
        return reverse('events:deck-slide-picture', args=[self.pk])


delete_files_with_rows(DeckSlide, 'picture')
