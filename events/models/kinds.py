"""
Kinds of event and their subtypes, and the numbers events go by (``EventRules``).
"""
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction

from events.visibility import Visibility
from helpers.settings_row import SettingsRow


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
        blank=True, verbose_name='On quotes',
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
    estimate_note = models.TextField(
        blank=True, verbose_name='On estimates',
        help_text="Under the total, after the kind's own terms. One already made keeps its words.",
        default='This is an estimate of the charges based on the current information from the client. It is not a quote: '
                'charges may change based on a variety of factors, including additional requests or information from the '
                'client, even those received day-of at the event. We will do our best to inform the listed contact of any '
                'charges in advance, but this is not guaranteed.')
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
