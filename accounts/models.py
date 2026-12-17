"""People: the user model, notification preferences, officer positions and photos, and LNL's own radios.

There is one ``User`` for everyone, members and clients alike. What someone is comes from their groups: Active,
Officer, Associate, Away, Inactive and Alumni make someone an LNL member (``User.is_lnl``); anyone in none of them is a
client or an unaffiliated account. Permissions come from the groups in the admin, plus the object rules in
``accounts/perms.py`` and ``events/perms.py``.
"""
# noinspection PyProtectedMember
from django.contrib.auth.models import AbstractUser, _user_has_perm
from django.db.models import (Model, BooleanField, CharField, IntegerField, BigIntegerField, PositiveIntegerField, Q,
                              TextField, DateField, DateTimeField, OneToOneField, ForeignKey, ManyToManyField,
                              PositiveSmallIntegerField, CASCADE, SET_NULL, signals)
from multiselectfield import MultiSelectField
from django.core.validators import MinValueValidator,MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.conf import settings
from django.dispatch import receiver

from data.images import CompressedImageField
from data.storage import OverwriteStorage
from events.models import Organization
from meetings.models import MeetingType

import os

import reversion

# Mobile carriers' email-to-text gateways (User.carrier). Onboarding still asks for one and texts a code to check
# the number, but since the Messages page was removed nothing else sends texts.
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
    """
    def save(self, *args, **kwargs):
        """Save; a new account with no email gets ``<username>@wpi.edu``."""
        if not self.pk and not self.email:
            self.email = "%s@wpi.edu" % self.username
        super(User, self).save(*args, **kwargs)
    
    def clean(self):
        """A class year can be at most six years ahead."""
        if self.class_year is not None and self.class_year > timezone.now().year + 6:
            raise ValidationError("Class year must be no greater than 6 years in the future", code="yearerror")

    wpibox = IntegerField(null=True, blank=True, verbose_name="WPI Box Number")
    phone = CharField(max_length=24, null=True, blank=True, verbose_name="Phone Number")
    carrier = CharField(choices=carrier_choices, max_length=25, verbose_name="Cellular Carrier",
                        help_text="Only used to text you a code that checks this number.",
                        null=True, blank=True, default='')
    addr = TextField(null=True, blank=True, verbose_name="Address / Office Location")
    mdc = CharField(max_length=32, null=True, blank=True, verbose_name="MDC")
    nickname = CharField(max_length=32, null=True, blank=True, verbose_name="Nickname")
    student_id = PositiveIntegerField(null=True, blank=True, verbose_name="Student ID")
    class_year = PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1962)])
    locked = BooleanField(default=False)
    away_exp = DateField(verbose_name="Away Status Expiration", null=True, blank=True)
    onboarded = BooleanField(default=False, verbose_name="Onboarding Complete")

    pronouns = CharField(max_length=32, null=True, blank=True, verbose_name="Pronouns")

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
        helps with typos in permission strings.
        """
        has_perm = _user_has_perm(self, perm, obj)
        if self.is_active and self.is_superuser:
            return True
        else:
            return has_perm

    @property
    def name(self):
        """User's full name"""
        return self.first_name + " " + self.last_name

    @property
    def is_lnl(self):
        """True for anyone in an LNL member group: Alumni, Active, Officer, Associate, Away or Inactive."""
        return self.groups.filter(Q(name="Alumni") | Q(name="Active") | Q(name="Officer") | Q(name="Associate") | Q(
            name="Away") | Q(name="Inactive")).exists()

    @property
    def is_complete(self):
        """
        False until the person has a first name, last name and email. Until then every page asks them to finish
        their profile. Class year doesn't count.
        """
        return self.first_name and self.last_name and self.email

    @property
    def group_str(self):
        """The person's standing in one word: Officer, Active, Associate, Away or Inactive, with "Alum" in front for
        alumni, or Unclassified."""
        groups = [g.name for g in self.groups.all()]
        out_str = ""
        if "Alumni" in groups:
            out_str += 'Alum '
        if "Officer" in groups:
            out_str += 'Officer'
        elif "Active" in groups:
            out_str += 'Active'
        elif "Associate" in groups:
            out_str += 'Associate'
        elif "Away" in groups:
            out_str += 'Away'
        elif "Inactive" in groups:
            out_str += 'Inactive'
        else:
            out_str += "Unclassified"
        return out_str

    @property
    def owns(self):
        """Organizations the user owns"""
        return ', '.join(map(str, self.orgowner.all()))

    @property
    def orgs(self):
        """Organizations the user belongs to"""
        return ', '.join(map(str, self.orgusers.all()))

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
    """
    Determine path for storing officer headshots. Will rename with officer's username.

    :param instance: A ProfilePhoto instance
    :param filename: The original name of the uploaded file
    :returns: New path to save file to
    """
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
    """
    When an instance of ProfilePhoto is deleted, delete the respective files as well.

    :param instance: A ProfilePhoto instance
    """
    instance.img.delete(False)


#: The longest name an XTS or APX radio shows for an MDC.
MDC_NAME_LENGTH = 12


def radio_chars(text):
    """``text`` in capitals with only letters, digits, spaces and hyphens, the characters Motorola radios take."""
    return ''.join(char for char in (text or '').upper().strip() if char in ' -' or '0' <= char <= '9' or 'A' <= char <= 'Z')


def mdc_key(mdc):
    """The part of an MDC the radios use, its first four characters, for comparing two."""
    return (mdc or '').strip()[:4].upper()


@reversion.register()
class Radio(Model):
    """A radio LNL owns that isn't any one member's, such as a spare or the shop's, with the ID it sends (MDC). Radios
    go on the MDC page and in both radio files after the members (``accounts/views.py``). Edited on the page *LNL
    radios* with ``accounts.edit_mdc``. No two radios, or a radio and a member, should share an MDC: the form refuses
    one and the MDC page warns of any."""
    name = CharField(max_length=40, help_text="What LNL calls it, such as Spare 3 or Shop.")
    mdc = CharField(max_length=32, unique=True, verbose_name="MDC")
    notes = CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def mdc_name(self):
        """The name a Motorola radio shows for it: its name in capitals, 12 characters at most."""
        return radio_chars(self.name)[:MDC_NAME_LENGTH]


class Officer(Model):
    """An officer position, such as Treasurer, and who holds it. The club's website reads these through the API."""
    user = OneToOneField(User, on_delete=SET_NULL, blank=True, null=True, related_name="exec_position")
    title = CharField(max_length=60, verbose_name="Officer Position")
    img = OneToOneField(ProfilePhoto, on_delete=SET_NULL, blank=True, null=True, related_name="officer_img")
    stands_in_for = ForeignKey(
        'self', on_delete=SET_NULL, blank=True, null=True, related_name='stand_ins',
        help_text="For an interim or incoming officer: the position they act for. New events go to whoever holds this "
                  "one before the holder of the position itself.")
    order = PositiveSmallIntegerField(
        default=100, help_text="Lowest first. If two people stand in for one position, the first wins.")

    def __str__(self):
        return self.title

    def acting(self):
        """Who does this job now: the first person standing in for it, or whoever holds it. None if nobody does."""
        stand_in = self.stand_ins.filter(user__isnull=False).order_by('order', 'pk').first()
        return stand_in.user if stand_in else self.user


class PhoneVerificationCode(Model):
    """The last code texted to a person during onboarding to check their phone number. Codes last 30 minutes."""
    user = OneToOneField(settings.AUTH_USER_MODEL, on_delete=CASCADE, related_name="verification_codes")
    code = BigIntegerField()
    timestamp = DateTimeField(auto_now_add=True)


event_fields = [
    ('event_name', 'Event name'),
    ('event_status', 'Status'),  # told at every status change (events/notices.py)
    ('description', 'Description'),
    ('location', 'Location'),
    ('contact', 'Contact'),
    ('lnl_contact', 'LNL contact'),
    ('billing_org', 'Billing org'),
    ('datetime_setup_complete', 'Datetime setup complete'),
    ('datetime_start', 'Datetime start'),
    ('datetime_end', 'Datetime end'),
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
        default=False, help_text="Uncheck this to ignore notifications for actions triggered by the user"
    )

    meeting_invites = BooleanField(
        default=False, help_text="Opt-in to receiving calendar invites for meetings"
    )

    meeting_invite_subscriptions = ManyToManyField(MeetingType, blank=True, related_name="invite_subscriptions")

    # The secret part of the person's own calendar addresses, made the first time they ask for them.
    calendar_key = CharField(max_length=43, blank=True, editable=False)
