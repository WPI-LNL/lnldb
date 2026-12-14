"""
What event analytics stores: its two permissions, the lists a charge line is classified by, the rules that classify
it, what was decided for each line, how a mixed package splits, the events left out, and the days marked on charts.

Every list here is edited in the admin and on analytics' pages, so a change to one needs no code push. Code reads a row's
boxes (``pass_through``, ``takes_equipment_type``) and its ``purpose``, never its name.
"""
import re
from decimal import Decimal

import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

ZERO = Decimal('0.00')


class Access(models.Model):
    """No table and no rows: it holds the two analytics permissions, which belong to no one model."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ('view_analytics', 'See event analytics'),
            ('edit_analytics', 'Classify clients, charges and rental equipment'),
        )


def _one_for_each_purpose(row):
    if row.purpose and type(row).objects.filter(purpose=row.purpose).exclude(pk=row.pk).exists():
        raise ValidationError({'purpose': 'Another one is already used for this.'})


@reversion.register()
class ChargeKind(models.Model):
    """What a charge line was for: rented in, its transport, LNL's rental fee, LNL's own gear rented out, a fee, a
    credit, film rights, or something else."""
    RENTED_IN, GEAR_OUT, RENTAL_FEE, FALLBACK = 'rented-in', 'gear-out', 'rental-fee', 'fallback'
    PURPOSES = ((RENTED_IN, "Gear hired in: what buy or rent weighs"),
                (GEAR_OUT, "LNL's own gear rented out"),
                (RENTAL_FEE, "LNL's fee on rentals, worked out and never stored"),
                (FALLBACK, "Lines no rule matches"))

    name = models.CharField(max_length=48, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered when classifying. Untick instead of deleting.")
    pass_through = models.BooleanField(
        default=False, help_text="Money passed on to someone else at cost (hired gear, its transport, film rights), "
                                 "so not LNL's own work.")
    takes_equipment_type = models.BooleanField(default=False, help_text="A line of this kind is gear, with a type.")
    purpose = models.CharField(max_length=16, choices=PURPOSES, blank=True,
                               help_text="What the site itself uses this kind for, if anything. One kind for each.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = "Charge kind"

    def __str__(self):
        return self.name

    def clean(self):
        _one_for_each_purpose(self)


@reversion.register()
class EquipmentType(models.Model):
    """A sort of gear LNL hires in or rents out, with what buying it instead would take."""
    MIXED, FALLBACK = 'mixed', 'fallback'
    PURPOSES = ((MIXED, "A line of several sorts of gear, which needs a split"),
                (FALLBACK, "Gear no rule matches"))

    name = models.CharField(max_length=48, unique=True)
    order = models.PositiveSmallIntegerField(default=100, help_text="Where this comes in lists. Lowest first.")
    active = models.BooleanField(default=True, help_text="Offered when classifying. Untick instead of deleting.")
    purpose = models.CharField(max_length=16, choices=PURPOSES, blank=True,
                               help_text="What the site itself uses this type for, if anything. One type for each.")
    goes_with = models.ManyToManyField(
        'self', symmetrical=False, blank=True, related_name='+',
        help_text="Found in one line with this type, these don't make it a mixed package: a lighting package with its "
                  "own power cable is lighting.")
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                         help_text="What buying this gear would cost, for buy or rent.")
    yearly_upkeep = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                        help_text="What owning it would cost each year: repairs, storage, insurance.")
    replace_share = models.DecimalField(
        max_digits=4, decimal_places=2, default=Decimal('1.00'),
        help_text="How much of this hiring a purchase would replace, from 0 to 1. 1 is all of it.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = "Equipment type"

    def __str__(self):
        return self.name

    def clean(self):
        _one_for_each_purpose(self)
        if self.replace_share is not None and not (0 <= self.replace_share <= 1):
            raise ValidationError({'replace_share': 'Give a share from 0 to 1.'})


@reversion.register()
class ClassificationRule(models.Model):
    """
    One rule for classifying charge lines: what it matches and what it decides. ``analytics/classify.py`` explains the
    order they are read in. A rule decides a kind, an equipment type, or both.
    """
    ITEM, EVENT_NAME = 'item', 'event'
    MATCH_ON = ((ITEM, "The line's name"), (EVENT_NAME, "The event's name"))
    ANY, RENTAL, ONEOFF, MULTIBILL = 'any', 'rental', 'oneoff', 'multibill'
    APPLIES_TO = ((ANY, 'Any line'), (RENTAL, "Rentals, an event's or a multi-bill's"), (ONEOFF, 'One-off charges'),
                  (MULTIBILL, 'Multi-bill charges'))

    priority = models.PositiveIntegerField(default=100, help_text="Lowest first.")
    active = models.BooleanField(default=True)
    match_on = models.CharField(max_length=8, choices=MATCH_ON, default=ITEM)
    pattern = models.CharField(
        max_length=255, blank=True,
        help_text="A regular expression, matched anywhere in the name, capitals or not. Empty matches every line.")
    min_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                    help_text="Only lines that come to at least this.")
    max_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                    help_text="Only lines that come to at most this.")
    applies_to = models.CharField(max_length=10, choices=APPLIES_TO, default=ANY)
    event_kind = models.ForeignKey('events.EventKind', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='+', help_text="Only lines on events of this kind.")
    kind = models.ForeignKey(ChargeKind, on_delete=models.PROTECT, null=True, blank=True, related_name='rules',
                             help_text="The kind it decides, if it decides one.")
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='rules', help_text="The equipment type it decides, if any.")
    collect = models.BooleanField(
        default=False, verbose_name="A word for a sort of gear",
        help_text="Gathered with the other words a line matches, so a line naming several sorts of gear is a mixed "
                  "package. Unticked, a match decides the type outright.")
    notes = models.TextField(blank=True, help_text="What it is for: the kind of line it was written for.")

    class Meta:
        ordering = ['priority', 'pk']
        verbose_name = "Classification rule"

    def __str__(self):
        decides = ' and '.join(str(x) for x in (self.kind, self.equipment_type) if x is not None)
        return '%s: %s' % (self.pattern or 'every line', decides)

    def clean(self):
        if not (self.kind_id or self.equipment_type_id):
            raise ValidationError('A rule has to decide a kind, an equipment type, or both.')
        try:
            re.compile(self.pattern or '', re.IGNORECASE)
        except re.error as problem:
            raise ValidationError({'pattern': "That isn't a regular expression: %s." % problem})
        if self.min_value is not None and self.max_value is not None and self.min_value > self.max_value:
            raise ValidationError({'max_value': 'The most is less than the least.'})

    @property
    def regex(self):
        if not hasattr(self, 'compiled'):
            self.compiled = re.compile(self.pattern, re.IGNORECASE) if self.pattern else None
        return self.compiled

    def matches(self, line):
        """Whether the rule applies to a :class:`analytics.classify.ChargeLine`."""
        if self.applies_to == self.RENTAL and not line.is_rental:
            return False
        if self.applies_to == self.ONEOFF and line.source != ChargeClassification.ONEOFF:
            return False
        if self.applies_to == self.MULTIBILL and line.source != ChargeClassification.MULTIBILL:
            return False
        if self.event_kind_id and self.event_kind_id != line.event_kind_id:
            return False
        if self.min_value is not None and line.amount < self.min_value:
            return False
        if self.max_value is not None and line.amount > self.max_value:
            return False
        if self.regex is None:
            return True
        return bool(self.regex.search((line.item if self.match_on == self.ITEM else line.event_name) or ''))


@reversion.register(follow=['splits'])
class ChargeClassification(models.Model):
    """
    What one stored charge line is: its kind, equipment type and vendor. Exactly one of ``rental``, ``oneoff`` and
    ``multibill_charge`` is set. ``auto`` rows are a rule's and are kept in step with the rules; a row a person saved is
    ``hand`` and no rule touches it again, and nor does one they accepted as it was (``reviewed``).
    """
    RENTAL, ONEOFF, MULTIBILL = 'rental', 'oneoff', 'multibill_charge'
    AUTO, HAND = 'auto', 'hand'
    SOURCES = ((AUTO, 'Decided by a rule'), (HAND, 'Set by a person'))

    rental = models.OneToOneField('events.Rental', on_delete=models.CASCADE, null=True, blank=True,
                                  related_name='classification')
    oneoff = models.OneToOneField('events.EventArbitrary', on_delete=models.CASCADE, null=True, blank=True,
                                  related_name='classification')
    multibill_charge = models.OneToOneField('finance.MultiBillingCharge', on_delete=models.CASCADE, null=True,
                                            blank=True, related_name='classification')
    kind = models.ForeignKey(ChargeKind, on_delete=models.PROTECT, related_name='lines')
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='lines')
    vendor = models.ForeignKey('events.Vendor', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                               help_text="For a line with no vendor of its own. A rental's own vendor wins.")
    source = models.CharField(max_length=4, choices=SOURCES, default=AUTO)
    rule = models.ForeignKey(ClassificationRule, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='lines', help_text="The rule that decided the kind, for a rule's row.")
    reviewed = models.BooleanField(default=False, help_text="A person accepted the rule's answer as it is.")
    split_note = models.TextField(blank=True, verbose_name="Why the splits don't add up",
                                  help_text="Needed when the splits don't come to the line's amount.")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    updated_on = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Charge classification"
        constraints = [
            models.CheckConstraint(
                condition=(Q(rental__isnull=False, oneoff__isnull=True, multibill_charge__isnull=True)
                           | Q(rental__isnull=True, oneoff__isnull=False, multibill_charge__isnull=True)
                           | Q(rental__isnull=True, oneoff__isnull=True, multibill_charge__isnull=False)),
                name='analytics_classification_exactly_one_line'),
        ]

    def __str__(self):
        return '%s: %s' % (self.line_row, self.kind)

    @property
    def line_row(self):
        return self.rental or self.oneoff or self.multibill_charge

    def line_amount(self):
        """What the line comes to."""
        from analytics.classify import multibill_charge_amount
        if self.rental_id:
            return ZERO + self.rental.totalcost
        if self.oneoff_id:
            return ZERO + self.oneoff.totalcost
        return multibill_charge_amount(self.multibill_charge)

    def split_gap(self, splits=None):
        """The line's amount less its splits, or ``None`` with no splits."""
        splits = list(self.splits.all()) if splits is None else splits
        if not splits:
            return None
        return self.line_amount() - sum((split.amount for split in splits), ZERO)

    def clean(self):
        """Splits that don't add up to the line warn: they save only with a reason (rule 5 of the plan)."""
        if self.pk and self.split_gap() not in (None, ZERO) and not self.split_note.strip():
            raise ValidationError({'split_note': "The splits don't add up to the line. Say why to save them anyway."})


@reversion.register()
class ChargeSplit(models.Model):
    """Part of a mixed package: how much of the line was one sort of gear."""
    classification = models.ForeignKey(ChargeClassification, on_delete=models.CASCADE, related_name='splits')
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, related_name='splits')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['pk']
        verbose_name = "Split"

    def __str__(self):
        return '%s: %s' % (self.equipment_type, self.amount)


@reversion.register()
class EventExclusion(models.Model):
    """An event left out of the analysis, and why: a real event whose charges make its price meaningless. A test, a
    joke or something LNL isn't doing is better given a kind that doesn't count in stats."""
    event = models.OneToOneField('events.BaseEvent', on_delete=models.CASCADE, related_name='analytics_exclusion')
    reason = models.TextField()
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='+')
    added_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Event left out"
        verbose_name_plural = "Events left out"

    def __str__(self):
        return str(self.event)

    def clean(self):
        if not (self.reason or '').strip():
            raise ValidationError({'reason': 'Say why it is left out.'})


@reversion.register()
class Milestone(models.Model):
    """A day that explains a jump or a drop in the figures, such as a new price list or a change in how events are
    funded. Every chart of years or terms draws a line on it. The list is the club's to keep, so nothing is seeded."""
    day = models.DateField()
    label = models.CharField(max_length=48, help_text="A few words, shown on the chart beside the line.")
    notes = models.TextField(blank=True, help_text="What happened, for whoever reads the list later.")

    class Meta:
        ordering = ['day', 'pk']

    def __str__(self):
        return '%s: %s' % (self.day, self.label)
