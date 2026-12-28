"""People: the user model, notification preferences, officer positions and photos, and radios, LNL's own and members'.

There is one ``User`` for everyone, members and clients alike. What someone is comes from their groups: Active,
Officer, Associate, Away, Inactive and Alumni make someone an LNL member (``User.is_lnl``); anyone in none of them is a
client or an unaffiliated account. Which group is which is ``GroupRole``, never its name. Permissions come from the
groups in the admin, plus the object rules in
``accounts/perms.py`` and ``events/perms.py``.
"""
# noinspection PyProtectedMember
from django.contrib.auth.models import AbstractUser, Group, _user_has_perm
from django.db.models import (Manager, Model, BooleanField, CharField, IntegerField, PositiveIntegerField, Q,
                              TextField, DateField, OneToOneField, ForeignKey, ManyToManyField,
                              PositiveSmallIntegerField, CASCADE, PROTECT, SET_NULL, DateTimeField, QuerySet,
                              signals)
from multiselectfield import MultiSelectField
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.conf import settings
from django.dispatch import receiver

from data.images import CompressedImageField
from data.phones import tidy
from data.storage import OverwriteStorage
from events.models import Organization
from helpers.challenges import MEMBER_ROLES, SHARED_ROLES, Role, any_has_role, has_role, is_officer
from meetings.models import MeetingType

import os

import reversion

# Mobile carriers' email-to-text gateways (User.carrier). Unused: nothing sends texts any more.
carrier_choices = (
    ('', 'Opt-out'),
    ('txt.att.net', 'AT&T'),
    ('myboostmobile.com', 'Boost Mobile'),
    ('mms.cricketwireless.net', 'Cricket'),
    ('msg.fi.google.com', 'Google Fi'),
    ('mymetropcs.com', 'Metro PCS'),
    ('mmst5.tracfone.com', 'Simple Mobile'),
    ('messaging.sprintpcs.com', 'Sprint'),
    ('tmomail.net', 'T-Mobile'),
    ('vtext.com', 'Verizon'),
    ('vmobl.com', 'Virgin Mobile'),
    ('vmobile.ca', 'Virgin Mobile Canada'),
    ('vtext.com', 'Xfinity Mobile')
)


class User(AbstractUser):
    """Everyone with an account: members, officers and clients.

    ``locked`` stops a person from editing their own profile. ``away_exp`` is when an Away member's away status
    ends. ``onboarded`` is set once a new member has been through the onboarding screens. ``mdc`` is their radio ID.
    ``repeater_agreement`` says whether they agreed to the LNL Repeater Guidelines (``docs/plans/radios.md``, R10), or
    that the Repeater Manager revoked their access, which only the Repeater Manager can undo.
    """
    AGREED, ON_PAPER, NOT_NOW, REVOKED = 'agreed', 'paper', 'not-now', 'revoked'
    REPEATER_AGREEMENT = (('', 'Not asked'), (NOT_NOW, 'Not now'), (AGREED, 'Agreed'), (ON_PAPER, 'Agreed on paper'),
                          (REVOKED, 'Revoked'))

    def clean(self):
        """A class year can be at most six years ahead."""
        if self.class_year is not None and self.class_year > timezone.localdate().year + 6:
            raise ValidationError("Class year must be no greater than 6 years in the future", code="yearerror")

    wpibox = IntegerField(null=True, blank=True, verbose_name="WPI box number")
    phone = CharField(max_length=24, null=True, blank=True, verbose_name="Phone number")
    carrier = CharField(choices=carrier_choices, max_length=25, verbose_name="Cellular carrier",
                        help_text="Unused: nothing sends texts any more.",
                        null=True, blank=True, default='')
    addr = TextField(null=True, blank=True, verbose_name="Address or office location")
    mdc = CharField(max_length=32, null=True, blank=True, verbose_name="MDC")
    nickname = CharField(max_length=32, null=True, blank=True, verbose_name="Nickname")
    student_id = PositiveIntegerField(null=True, blank=True, verbose_name="WPI ID")
    class_year = PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1962)])
    locked = BooleanField(default=False)
    away_exp = DateField(verbose_name="Away until", null=True, blank=True)
    onboarded = BooleanField(default=False, verbose_name="Onboarding complete")
    repeater_agreement = CharField(max_length=10, choices=REPEATER_AGREEMENT, blank=True, default='',
                                   verbose_name="Repeater guidelines",
                                   help_text="Agreed on paper is for the paper forms signed before this was asked here.")
    repeater_agreed_on = DateField(null=True, blank=True, verbose_name="Agreed to the repeater guidelines on")

    pronouns = CharField(max_length=32, null=True, blank=True, verbose_name="Pronouns")

    def save(self, *args, **kwargs):
        """A US phone number is stored as (508) 555-0100 (``data.phones``), and a new account with no email gets
        ``<username>@wpi.edu``."""
        if not self.pk and not self.email:
            self.email = '%s@wpi.edu' % self.username
        self.phone = tidy(self.phone)
        super().save(*args, **kwargs)

    def __str__(self):
        """How the site prints a person: First "Nickname" Last, the nickname left out when it only repeats the first
        name, the last name or the whole name; their username in brackets when they have no name. Public pages, client
        documents and what is copied out to Workday use ``get_full_name`` instead, so a nickname stays in the club."""
        first, last, nick = (self.first_name or '').strip(), (self.last_name or '').strip(), (self.nickname or '').strip()
        if not (first or last):
            return "[%s]" % self.username
        repeats = {first.lower(), last.lower(), ('%s %s' % (first, last)).strip().lower()}
        shown = ' "%s" ' % nick if nick and nick.lower() not in repeats else ' '
        return (first + shown + last).strip()

    def has_perm(self, perm, obj=None):
        """
        Returns True if the user has the specified permission. This method
        queries all available auth backends, but returns immediately if any
        backend returns True. Thus, a user who has permission from a single
        auth backend is assumed to have permission in general. If an object is
        provided, permissions for this specific object are checked.

        This differs from the default in that superusers, while still having
        every permission, will be allowed after the logic has executed. This
        helps with typos in permission strings. The logic only looks for
        typos where permission names are checked (with DEBUG on), so
        elsewhere a superuser is allowed without asking the backends, which
        would load the whole permission table for an answer nobody reads.
        """
        if self.is_active and self.is_superuser and not settings.PERMISSION_CHECK_PERMISSION_PRESENCE:
            return True
        has_perm = _user_has_perm(self, perm, obj)
        if self.is_active and self.is_superuser:
            return True
        else:
            return has_perm

    def may_change_login(self, person):
        """Whether this user may change someone's email, which *Forgot password?* writes to: their own, or that of
        anyone who isn't a superuser, an officer or another staff account and has no LNLDB password. A superuser may
        change anyone's. The profile form and the admin both ask this. Only a superuser changes a username, and a
        password has ``may_set_password``."""
        return self.is_superuser or self == person or not (
            person.is_superuser or person.is_staff or person.has_usable_password() or is_officer(person))

    def may_set_password(self, person):
        """Whether this user may set someone's password: their own, or anyone's for a superuser. The password page and
        the admin both ask this."""
        return self.is_superuser or self == person

    @property
    def name(self):
        """User's full name"""
        return self.first_name + " " + self.last_name

    @property
    def is_lnl(self):
        """True for anyone in an LNL member group: Alumni, Active, Officer, Associate, Away or Inactive."""
        return has_role(self, *MEMBER_ROLES)

    @property
    def repeater_ok(self):
        """Whether they have agreed to the LNL Repeater Guidelines, here or on paper."""
        return self.repeater_agreement in (self.AGREED, self.ON_PAPER)

    @property
    def is_complete(self):
        """
        False until the person has a first name, last name and email. Until then every page asks them to finish
        their profile. Class year doesn't count.
        """
        return bool(self.first_name and self.last_name and self.email)

    @property
    def group_str(self):
        """The person's standing in one word: Officer, Active, Associate, Away or Inactive, with "Alum" in front for
        alumni, or Unaffiliated."""
        groups = list(self.groups.all())
        # The first of these they are in, highest standing first
        standing = next((role.label for role in (Role.OFFICER, Role.ACTIVE, Role.ASSOCIATE, Role.AWAY, Role.INACTIVE)
                         if any_has_role(groups, role)), 'Unaffiliated')
        out_str = ('Alum ' if any_has_role(groups, Role.ALUMNI) else '') + standing
        return out_str

    @property
    def all_orgs(self):
        """All organizations the user is associated with"""
        return Organization.objects.complex_filter(
            Q(user_in_charge=self) | Q(associated_users=self)
        ).distinct()

    @property
    def mdc_name(self):
        """The name a Motorola radio shows for this person: ``LAST,FIRST`` in capitals, 12 characters at most.

        Only letters, digits, spaces and hyphens are kept, because the radios take nothing else.
        """
        clean_first, clean_last = radio_chars(self.first_name), radio_chars(self.last_name)
        outstr = clean_last[:MDC_NAME_LENGTH - 2] + ","  # leave room for at least an initial
        outstr += clean_first[:MDC_NAME_LENGTH - len(outstr)]  # fill whatever's left with the first name
        return outstr

    class Meta:
        ordering = 'last_name', 'first_name', 'class_year'
        permissions = (
            ('change_membership', 'Change the group membership of a user'),
            ('edit_mdc', 'Change the MDC of a user'),
            ('view_member', 'View LNL members'),
        )


def path_and_rename(instance, filename):
    """Where an officer's headshot is stored: a file named after their username."""
    upload_to = 'officers'
    ext = filename.split('.')[-1]
    if instance.officer.get_username():
        filename = "{}.{}".format(instance.officer.get_username(), ext)
    return os.path.join(upload_to, filename)


class ProfilePhoto(Model):
    """An officer's headshot, stored as ``officers/<username>.<ext>``; a new upload replaces the old file."""
    officer = OneToOneField(User, on_delete=CASCADE, related_name="img")
    img = CompressedImageField(upload_to=path_and_rename, storage=OverwriteStorage(), max_size=(1000, 1000),
                             verbose_name="Image")

    def __str__(self):
        return self.officer.name


@receiver(signals.post_delete, sender=ProfilePhoto)
def officer_img_cleanup(sender, instance, **kwargs):
    """Delete a profile photo's files when the photo is deleted."""
    instance.img.delete(False)


#: The longest name an XTS or APX radio shows for an MDC.
MDC_NAME_LENGTH = 12


def radio_chars(text):
    """``text`` in capitals with only letters, digits, spaces and hyphens, the characters Motorola radios take."""
    return ''.join(char for char in (text or '').upper().strip() if char in ' -' or '0' <= char <= '9' or 'A' <= char <= 'Z')


def mdc_key(mdc):
    """The part of an MDC the radios use, its first four characters, for comparing two."""
    return (mdc or '').strip()[:4].upper()


class RadioQuerySet(QuerySet):
    """LNL's radios and members' share one table; these tell them apart."""

    def lnl(self):
        """LNL's own radios: the ones with no owner."""
        return self.filter(owner__isnull=True)

    def members(self):
        """Members' own radios."""
        return self.filter(owner__isnull=False)


@reversion.register()
class Radio(Model):
    """A radio on LNL's repeater: LNL's own, with no owner, or a member's (``docs/plans/radios.md``, R14).

    LNL's radios, such as spares or the shop's, send their own ID (MDC). They go on the Radio IDs page and in both radio
    files after the members (``accounts/mdc.py``), and are edited on *Edit radios* with ``accounts.edit_mdc``. No two
    radios, or a radio and a member, should share an MDC: the form refuses one and the Radio IDs page warns of any. One
    ticked *Can be checked out* is taken from the charger and brought back on the Checkout page
    (``accounts/radios.py``); nobody holding it means it is in the charger.

    A member's radio sends its owner's MDC and has none of its own. Members add theirs on *My radios*, and the Repeater
    Manager approves each, and each transfer to another member (``transfer_to`` while one waits). Each step is a
    ``RadioChange``. Code that means LNL's radios asks for ``Radio.objects.lnl()``."""
    ASKED, ACTIVE, TURNED_DOWN, RETIRED = 'asked', 'active', 'turned-down', 'retired'
    STATUSES = ((ASKED, 'Waiting for approval'), (ACTIVE, 'In use'), (TURNED_DOWN, 'Declined'), (RETIRED, 'Retired'))

    name = CharField(max_length=40, blank=True, help_text="What LNL calls it, such as Spare 3 or Shop.")
    mdc = CharField(max_length=32, unique=True, null=True, blank=True, verbose_name="MDC",
                    help_text="LNL's radios only: a member's radio sends its owner's.")
    notes = CharField(max_length=200, blank=True)
    checkout = BooleanField(default=False, verbose_name="Can be checked out")
    holder = ForeignKey(User, on_delete=PROTECT, null=True, blank=True, related_name='radios_held')
    since = DateField(null=True, blank=True, help_text="When it left the charger.")
    owner = ForeignKey(User, on_delete=PROTECT, null=True, blank=True, related_name='radios_owned',
                       help_text="Blank for LNL's own radios.")
    manufacturer = CharField(max_length=40, blank=True)
    radio_model = CharField(max_length=40, blank=True, verbose_name="Model")
    serial = CharField(max_length=60, blank=True, verbose_name="Serial number")
    needs_help = BooleanField(default=False, verbose_name="Needs help programming it")
    status = CharField(max_length=12, choices=STATUSES, default=ACTIVE)
    transfer_to = ForeignKey(User, on_delete=PROTECT, null=True, blank=True, related_name='+',
                             help_text="Who the owner asked to transfer it to, until the Repeater Manager decides.")

    objects = RadioQuerySet.as_manager()

    class Meta:
        ordering = ['name', 'manufacturer', 'radio_model', 'pk']
        permissions = (('use_radio', "Take LNL's radios out of the charger and bring them back"),)

    def __str__(self):
        return self.name or ' '.join(part for part in (self.manufacturer, self.radio_model) if part) or 'Radio %s' % self.pk

    @property
    def mdc_name(self):
        """The name a Motorola radio shows for it: its name in capitals, 12 characters at most."""
        return radio_chars(self.name)[:MDC_NAME_LENGTH]


@reversion.register()
class RadioChange(Model):
    """One step in a member's radio's life, with the note left on it: added, approved or declined, retired, or a
    transfer asked for, approved or declined (R15). Never edited."""
    ADDED, APPROVED, TURNED_DOWN, RETIRED = 'added', 'approved', 'turned-down', 'retired'
    TRANSFER_ASKED, TRANSFERRED, TRANSFER_TURNED_DOWN = 'transfer-asked', 'transferred', 'transfer-turned-down'
    KINDS = ((ADDED, 'Added'), (APPROVED, 'Approved'), (TURNED_DOWN, 'Declined'), (RETIRED, 'Retired'),
             (TRANSFER_ASKED, 'Asked to transfer'), (TRANSFERRED, 'Transferred'),
             (TRANSFER_TURNED_DOWN, 'Declined transfer'))

    kind = CharField(max_length=24, choices=KINDS)
    radio = ForeignKey(Radio, on_delete=CASCADE, related_name='changes')  # deleted with it only in the admin
    by = ForeignKey(User, on_delete=PROTECT, related_name='+')
    to = ForeignKey(User, on_delete=PROTECT, null=True, blank=True, related_name='+',
                    help_text="Who a transfer is to.")
    note = TextField(blank=True)
    on = DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-on', '-pk')
        verbose_name = "member radio log entry"
        verbose_name_plural = "member radio log"

    def __str__(self):
        return '%s: %s' % (self.radio, self.get_kind_display())


@reversion.register()
class RadioMove(Model):
    """One radio checked out, checked in or handed off, with the radios ticked as in the charger at that moment (not
    for a hand-off, which happens away from it). Never edited."""
    OUT, IN, HAND_OFF = 'out', 'in', 'hand-off'
    KINDS = ((OUT, "Checked out"), (IN, "Checked in"), (HAND_OFF, "Handed off"))

    kind = CharField(max_length=10, choices=KINDS)
    radio = ForeignKey(Radio, on_delete=CASCADE, related_name='moves')  # deleted with it only in the admin
    by = ForeignKey(User, on_delete=PROTECT, related_name='+')
    to = ForeignKey(User, on_delete=PROTECT, null=True, blank=True, related_name='+',
                    help_text="Who has the radio after; blank when it went back in the charger.")
    on = DateTimeField(auto_now_add=True)
    in_charger = ManyToManyField(Radio, blank=True, related_name='+', verbose_name="Radios in the charger")
    missing = ManyToManyField(Radio, blank=True, related_name='+',
                              help_text="Radios that should have been in the charger and weren't ticked.")

    class Meta:
        ordering = ('-on', '-pk')
        verbose_name = 'radio log entry'
        verbose_name_plural = 'radio log'

    def __str__(self):
        return '%s: %s' % (self.radio, self.get_kind_display())

    @property
    def item(self):
        """The radio, by the name the log table reads (``partials/_move_log.html``, shared with the lockbox log)."""
        return self.radio


class GroupRoleManager(Manager):
    """``GroupRole.objects``."""

    def get_by_natural_key(self, role, *group):
        """For loading fixtures: a role only one group has is moved to the fixture's group, not given to both."""
        return self.get(role=role) if role not in SHARED_ROLES else self.get(role=role, group__name=group[0])


@reversion.register()
class GroupRole(Model):
    """The group the site means by a role such as Officer (``helpers.challenges.Role``), set in the admin, so that a
    group's name is only a name. A group with a role can't be deleted. Ask through ``helpers.challenges``."""
    role = CharField(max_length=30, choices=Role.choices)
    group = ForeignKey(Group, on_delete=PROTECT, related_name='roles')

    objects = GroupRoleManager()

    class Meta:
        ordering = 'pk',
        unique_together = ('role', 'group')

    def __str__(self):
        return self.get_role_display()

    def clean(self):
        """Only the two Campus Police lists take several groups."""
        if self.role and self.role not in SHARED_ROLES and \
                GroupRole.objects.filter(role=self.role).exclude(pk=self.pk).exists():
            raise ValidationError("%s has a group already. Change that one." % self.get_role_display())

    def natural_key(self):
        return self.role, self.group.name
    natural_key.dependencies = ['auth.group']

    @classmethod
    def take_up(cls, instance, created, raw=False, **kwargs):
        """A signal handler: a group just made takes the role it is named after, if no group has it, so a database set up
        by hand works. Never on a rename, and never from a fixture, which brings its own roles."""
        if created and not raw and instance.name in Role.labels:
            role = next(role for role in Role if role.label == instance.name)
            if not cls.objects.filter(role=role).exists():
                cls.objects.create(role=role, group=instance)


@reversion.register()
class MembershipSettings(Model):
    """What makes someone due a change of membership (``membership.py``), set in the admin. One row (``load``)."""
    activation_events = PositiveSmallIntegerField(
        default=5, validators=[MinValueValidator(1)], verbose_name="Events to activate",
        help_text="How many different events an associate works to be suggested for Active.")
    activation_meetings = PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(1)], verbose_name="Meetings to activate",
        help_text="How many meetings of any kind they come to.")
    activation_weeks = PositiveSmallIntegerField(
        default=17, validators=[MinValueValidator(1)], verbose_name="Weeks to activate",
        help_text="How many weeks back those events and meetings count.")
    activation_level = ForeignKey(
        'projection.PITLevel', on_delete=PROTECT, null=True, blank=True, related_name='+',
        verbose_name="PIT to activate",
        help_text="The PIT they hold, or any above it. Blank when none is needed.")
    inactive_hours = PositiveSmallIntegerField(
        default=4, validators=[MinValueValidator(1)], verbose_name="Hour entries to stay Active",
        help_text="An Active member with fewer entries of hours than this, and fewer meetings than below, is "
                  "suggested for Inactive.")
    inactive_meetings = PositiveSmallIntegerField(
        default=4, validators=[MinValueValidator(1)], verbose_name="Meetings to stay Active")
    meeting_type = ForeignKey(
        MeetingType, on_delete=PROTECT, null=True, blank=True, related_name='+',
        verbose_name="Kind of meeting to stay Active",
        help_text="The kind of meeting that counts, which Home counts for each member too. Blank for every kind.")
    inactive_weeks = PositiveSmallIntegerField(
        default=8, validators=[MinValueValidator(1)], verbose_name="Weeks to stay Active",
        help_text="How many weeks back those hours and meetings count. Someone in no group with any hours or meeting "
                  "in them is suggested for Associate.")

    class Meta:
        verbose_name = verbose_name_plural = 'membership settings'

    def __str__(self):
        return 'Membership settings'

    @classmethod
    def load(cls):
        """The one row, made the first time it is asked for."""
        return cls.objects.select_related('activation_level', 'meeting_type').get_or_create(pk=1)[0]


@reversion.register()
class Officer(Model):
    """An officer position, such as Treasurer, and who holds it. The club's website reads these through the API."""
    user = OneToOneField(User, on_delete=SET_NULL, blank=True, null=True, related_name="exec_position")
    title = CharField(max_length=60, verbose_name="Position")
    img = OneToOneField(ProfilePhoto, on_delete=SET_NULL, blank=True, null=True, related_name="officer_img",
                        verbose_name="Photo")
    stands_in_for = ForeignKey(
        'self', on_delete=SET_NULL, blank=True, null=True, related_name='stand_ins',
        help_text="For an interim or incoming officer: the position they act for. New events go to whoever holds this "
                  "one before the holder of the position itself.")
    order = PositiveSmallIntegerField(
        default=100, help_text="Lowest first. If two people stand in for one position, the first wins.")

    class Meta:
        verbose_name = 'officer position'

    def __str__(self):
        return self.title

    def acting(self):
        """Who does this job now: the first person standing in for it, or whoever holds it. None if nobody does. Someone
        whose account is deactivated does no job."""
        stand_in = self.stand_ins.filter(user__is_active=True).order_by('order', 'pk').first()
        if stand_in:
            return stand_in.user
        return self.user if self.user and self.user.is_active else None

    def vacate(self):
        """Nobody holds the position now, and it shows no photo."""
        self.user = self.img = None
        self.save()

    def give_to(self, user):
        """``user`` holds the position now, and it shows their photo if they have one."""
        self.user, self.img = user, ProfilePhoto.objects.filter(officer=user).first()
        self.save()


event_fields = [
    ('event_name', 'Event name'),
    ('event_status', 'Status'),  # told at every status change (events/notices.py)
    ('description', 'Description'),
    ('location', 'Location'),
    ('contact', 'Requester'),
    ('lnl_contact', 'LNL contact'),
    ('billing_org', 'Payer'),
    ('datetime_setup_complete', 'Setup complete by'),
    ('datetime_start', 'Starts'),
    ('datetime_end', 'Ends'),
    ('internal_notes', 'Internal notes'),
    ('billed_in_bulk', 'Billed in bulk'),
    ('org', 'Client'),
    ('services', 'Services'),  # services, their questions and extras, from the services page
]


class UserPreferences(Model):
    """A person's notification settings, edited on the Preferences page (``/my/preferences/``).

    ``docs/reference/accounts.rst`` says how each field maps onto the page. ``theme`` is no longer used.
    """
    user = OneToOneField(settings.AUTH_USER_MODEL, on_delete=CASCADE, related_name="preferences")
    theme = CharField(choices=(("default", "Default"),), default="default", max_length=12)

    cc_add_subscriptions = MultiSelectField(choices=(('email', 'Email'), ('slack', 'Slack Notification')),
                                            default=['email'], blank=True, null=True)

    cc_report_reminders = CharField(choices=(('email', 'Email'), ('slack', 'Slack Notification'), ('all', 'Both')),
                                    default='email', max_length=12)

    event_edited_notification_methods = CharField(
        choices=(('email', 'Email'), ('slack', 'Slack Notification'), ('all', 'Both')),
        default='email',
        max_length=12
    )

    event_edited_field_subscriptions = MultiSelectField(
        choices=event_fields,
        default=['location', 'datetime_setup_complete', 'datetime_start', 'datetime_end']
    )

    ignore_user_action = BooleanField(
        default=False, help_text='Tick to skip notices about changes you make yourself.'
    )

    meeting_invites = BooleanField(
        default=False, help_text='Get calendar invites for meetings.'
    )

    crew_invites = BooleanField(
        default=True, help_text="Get calendar entries for events you're on the crew of (events.invites)."
    )

    meeting_invite_subscriptions = ManyToManyField(MeetingType, blank=True, related_name="invite_subscriptions")

    meeting_invites_all = BooleanField(
        default=False, help_text='Calendar invites for every kind of meeting, new kinds too, whatever is ticked.'
    )

    class Meta:
        verbose_name_plural = 'user preferences'
