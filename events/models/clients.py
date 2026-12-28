"""
Clients (``Organization``), their categories, and the records of handing one to a new owner and checking its billing.
"""
import datetime

from django.conf import settings
from django.db import models
from django.urls.base import reverse

from data.phones import tidy
from events.models.basics import fund_name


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
