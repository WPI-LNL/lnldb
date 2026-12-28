"""
What is filed on an event or a group: documents, quotes, attachments and the pull list.
"""
import datetime
import decimal
import os
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls.base import reverse
from django.utils import timezone

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from events.models.event import BaseEvent, EventGroup
from events.models.places import Location
from events.models.services import Service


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
