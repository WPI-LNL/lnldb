"""What analytics keeps in the database: its two permissions, the days marked on its charts, what charges are for, what
an hour of a volunteer's work is valued at, how many members each group had on a day, and the reports somebody chose to keep as they stood.

A **charge** is anything on an event or a bill that isn't a service or an extra: a sub-rental, a one-off charge, a charge on
a multi-bill, a priced line of a pull list. ``ChargeRule`` rows say what each is for, worked out whenever a page needs it
(``analytics/charges.py``) and never saved. A ``ChargeChoice`` is what a person said instead, and no rule changes it.
"""
import re

import reversion
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from finance.kept import KeptCopy
from helpers.challenges import MEMBER_ROLES, still_here, with_role


class Analytics(models.Model):
    """No table and no rows: it holds the app's permissions, as ``data.GlobalPerms`` holds ``data.search``."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ('view_analytics', 'See analytics'),
            ('edit_analytics', 'Say what charges on events were for'),
            ('view_people', 'See analytics by person'),
        )


@reversion.register()
class Milestone(models.Model):
    """A day that explains a change in the figures, such as a new price list. Every chart of terms or years has a line
    on it. The list starts empty and is edited in the admin."""
    day = models.DateField(help_text="The day it took effect.")
    label = models.CharField(max_length=60, help_text="A few words, such as New price list. Everyone who can see "
                                                      "analytics reads them.")
    notes = models.TextField(blank=True, help_text="Anything worth keeping about it. Shown only here.")

    class Meta:
        ordering = ('day', 'pk')

    def __str__(self):
        return self.label


def _only_one(row):
    """Each purpose is one row's: code asks for the row with it."""
    if row.purpose and type(row).objects.filter(purpose=row.purpose).exclude(pk=row.pk).exists():
        raise ValidationError({'purpose': 'Another one already has this.'})


@reversion.register()
class ChargeKind(models.Model):
    """What a charge was for: gear hired in, its transport, LNL's own gear rented out, a fee, a credit, film rights."""
    class Purpose(models.TextChoices):
        HIRED = 'hired', 'Sub-rentals, which buy or rent weighs'
        OWN_GEAR = 'own-gear', "LNL's own gear rented out"
        RENTAL_FEE = 'rental-fee', "LNL's fee on sub-rentals"
        UNKNOWN = 'unknown', 'Charges no rule places'

    name = models.CharField(max_length=48, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where it comes in lists. Lowest first.")
    takes_equipment = models.BooleanField(default=False, verbose_name="is gear",
                                          help_text="A charge of this kind has an equipment type.")
    purpose = models.CharField(max_length=12, choices=Purpose.choices, blank=True,
                               help_text="What the site itself uses it for, if anything. One kind for each.")

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.name

    def clean(self):
        _only_one(self)


@reversion.register()
class EquipmentType(models.Model):
    """A sort of gear LNL hires in, and what buying it would take."""
    class Purpose(models.TextChoices):
        MIXED = 'mixed', 'Several sorts in one charge, which needs a split'
        UNKNOWN = 'unknown', 'Gear no rule places'

    name = models.CharField(max_length=48, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where it comes in lists. Lowest first.")
    purpose = models.CharField(max_length=12, choices=Purpose.choices, blank=True,
                               help_text="What the site itself uses it for, if anything. One type for each.")
    goes_with = models.ManyToManyField('self', symmetrical=False, blank=True, related_name='+',
                                       help_text="Named in one charge with this, these don't make it mixed: lighting with "
                                                 "its own power cable is lighting.")
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                         help_text="What buying it would cost.")
    yearly_upkeep = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                        help_text="What owning it would cost a year: repairs, storage, insurance.")
    replace_percent = models.PositiveSmallIntegerField(
        default=100, help_text="How much of the renting a purchase would replace, in percent.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.name

    def clean(self):
        _only_one(self)
        if self.replace_percent is not None and self.replace_percent > 100:
            raise ValidationError({'replace_percent': 'No more than 100.'})


@reversion.register()
class ChargeRule(models.Model):
    """What a charge is, going by its name, its amount or where it is. ``analytics/charges.py`` says how rules are read."""
    class Source(models.TextChoices):
        ANY = '', 'Any charge'
        RENTAL = 'rental', 'Sub-rentals'
        ONEOFF = 'oneoff', 'One-off charges'

    order = models.PositiveIntegerField(default=100, help_text="Lowest first.")
    active = models.BooleanField(default=True)
    pattern = models.CharField(max_length=255, blank=True, verbose_name="name has",
                               help_text="A regular expression, found anywhere in the charge's name, capitals or not. "
                                         "Empty is any name.")
    event_pattern = models.CharField(max_length=255, blank=True, verbose_name="event's name has",
                                     help_text="The same, for the event's name.")
    source = models.CharField(max_length=8, choices=Source.choices, blank=True, verbose_name="only on")
    credit = models.BooleanField(default=False, verbose_name="only below zero")
    kind = models.ForeignKey(ChargeKind, on_delete=models.PROTECT, null=True, blank=True, related_name='rules',
                             help_text="The kind it decides, if it does.")
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, null=True, blank=True, related_name='rules',
                                  help_text="The equipment type it decides, if it does.")
    is_word = models.BooleanField(default=False, verbose_name="one word of several",
                                  help_text="Gathered with the other words a charge has, so one naming several sorts of "
                                            "gear is mixed. Unticked, it decides alone.")
    notes = models.CharField(max_length=200, blank=True, help_text="The sort of charge it was written for.")

    class Meta:
        ordering = ('order', 'pk')

    def __str__(self):
        return '%s: %s' % (self.pattern or self.event_pattern or 'any name', self.equipment or self.kind)

    def clean(self):
        if not self.kind_id and not self.equipment_id:
            raise ValidationError('It has to decide a kind, an equipment type or both.')
        for name in ('pattern', 'event_pattern'):
            try:
                re.compile(getattr(self, name))
            except re.error as error:
                raise ValidationError({name: "That isn't a regular expression: %s." % error})


@reversion.register(follow=['splits'])
class ChargeChoice(models.Model):
    """What a person said one charge was for, in place of the rules. On exactly one of the three sorts of charge."""
    rental = models.OneToOneField('events.Rental', on_delete=models.CASCADE, null=True, blank=True, related_name='+')
    oneoff = models.OneToOneField('events.EventArbitrary', on_delete=models.CASCADE, null=True, blank=True,
                                  related_name='+')
    multibill = models.OneToOneField('finance.MultiBillingCharge', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='+')
    kind = models.ForeignKey(ChargeKind, on_delete=models.PROTECT, related_name='+')
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                                  verbose_name="equipment type")
    split_note = models.CharField(max_length=200, blank=True, verbose_name="why the parts don't add up")
    chosen_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    chosen_on = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=(Q(rental__isnull=False, oneoff__isnull=True, multibill__isnull=True)
                       | Q(rental__isnull=True, oneoff__isnull=False, multibill__isnull=True)
                       | Q(rental__isnull=True, oneoff__isnull=True, multibill__isnull=False)),
            name='analytics_choice_on_one_charge')]

    def __str__(self):
        return '%s: %s' % (self.rental or self.oneoff or self.multibill, self.equipment or self.kind)


@reversion.register()
class ChargeSplit(models.Model):
    """A part of a mixed charge: how much of it was one sort of gear."""
    choice = models.ForeignKey(ChargeChoice, on_delete=models.CASCADE, related_name='splits')
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, related_name='+',
                                  verbose_name="equipment type")
    amount = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        ordering = ('pk',)

    def __str__(self):
        return '%s: %s' % (self.equipment, self.amount)


@reversion.register()
class KeptReport(KeptCopy):
    """A report as it stood when somebody kept it: its figures as the CSV it downloaded as that day, so a later change to
    an event, a price or a client's category doesn't change them. Nothing reads these to work anything out.

    A report shows more to a reader who may see hidden events or billing, and a copy is what its keeper saw. So it is
    opened by its keeper, or by somebody who may see both (``may_read``)."""
    #: The permissions that change what a report shows its reader.
    SHAPED_BY = ('events.view_hidden_event', 'events.view_event_billing')

    kept_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta(KeptCopy.Meta):
        abstract = False


@reversion.register()
class HourValue(models.Model):
    """What an hour of a volunteer's work is worth, from a day on. The Crew tab and the Crew hours and reports report multiply the crew's
    hours by it. The list starts empty and is edited in the admin, and with nothing in it neither shows the figure."""
    day = models.DateField(unique=True, help_text="The first day it applies to. It holds until the next one, and hours "
                                                  "from before the first one take the first.")
    hourly = models.DecimalField(max_digits=7, decimal_places=2, help_text="Dollars for one hour.")
    source = models.CharField(max_length=120, blank=True, help_text="Where the figure is from. Shown only here.")

    class Meta:
        ordering = ('day',)
        verbose_name = 'volunteer hour value'

    def __str__(self):
        return '%s from %s' % (self.hourly, self.day)


@reversion.register()
class MemberCount(models.Model):
    """How many people were in a membership group on a day, for the Crew tab's Members chart. Nothing else keeps who
    was Active in a past term. A scheduled job adds a day's rows each Monday (``analytics/jobs.py``), and an earlier term
    can be typed in the admin from the club's own records."""
    ROLES = tuple((role.value, role.label) for role in MEMBER_ROLES)

    day = models.DateField(help_text="The day they were counted. A term shows the last count in it.")
    role = models.CharField(max_length=30, choices=ROLES, verbose_name="group")
    people = models.PositiveIntegerField()

    class Meta:
        ordering = ('day', 'role')
        unique_together = ('day', 'role')

    def __str__(self):
        return '%d %s on %s' % (self.people, self.get_role_display(), self.day)

    @staticmethod
    def now():
        """How many people are in each membership group today, by role. A deactivated account counts in none."""
        return dict(get_user_model().objects.filter(still_here(), with_role(*MEMBER_ROLES)).order_by()
                    .values_list('groups__roles__role').annotate(models.Count('pk', distinct=True)))

    @classmethod
    def keep(cls, day):
        """Keep today's counts as ``day``'s, over any already kept for it."""
        counts = cls.now()
        for role in MEMBER_ROLES:
            cls.objects.update_or_create(day=day, role=role, defaults={'people': counts.get(role, 0)})
