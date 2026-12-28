"""
Services, extras, fees, discounts and the price lists that price them, and the lines an event books: services,
extras, rentals and one-off charges.
"""
from django import forms
from django.db import models, transaction
import reversion

from events.models.basics import keep_last_purpose, loaded
from events.models.event import BaseEvent, Event2019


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


def categories_covered(row):
    """The categories an event's fee or discount is a percentage of, their names by their ids: the frozen ones, else the
    ones it names today."""
    if row.frozen_categories is not None:
        return {int(pk): name for pk, name in row.frozen_categories.items()}
    return {category.pk: category.name for category in row.item.categories.all()}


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

    covers = property(categories_covered)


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

    covers = property(categories_covered)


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

    Code reads ``purpose``, never the name: the old 15% discount, what a 2012 event's extras are for, and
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
    enabled_event2019 = models.BooleanField(default=True, verbose_name='offered',
                                            help_text="Untick to retire it. Events that have it keep it.")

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
