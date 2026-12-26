"""Models the whole site shares: Home's quick links and sections, redirects for old addresses, notices for the
club's website, site-wide permissions and the scheduled jobs' log (``JobRun``). ``StupidCat`` is unused.

``QuickLink`` and ``HomeSection`` are edited in the admin. ``docs/reference/data.rst`` explains both.
"""
from django.conf import settings
from django.db import models

import reversion
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.contrib.sites.models import Site
from django.utils.translation import gettext_lazy as _


NOTIF_TYPE = (
    ('info', 'Info'),
    ('advisory', 'Advisory'),
    ('warning', 'Warning')
)

FORMATS = (
    ('alert', 'Alert'),
    ('notification', 'Notification')
)


class StupidCat(models.Model):
    """A log of people opening pages they weren't allowed to. Nothing writes to it any more."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, blank=True, null=True)
    user_ip = models.GenericIPAddressField(max_length=16)
    requested_uri = models.CharField(max_length=512)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        get_latest_by = "timestamp"


class GlobalPerms(models.Model):
    """No rows: it exists to hold site-wide permissions that belong to no model (``data.search``)."""

    class Meta:
        permissions = (
            ('search', 'Enables search functionality'),
        )


@reversion.register()
class ResizedRedirect(models.Model):
    """An old address and where it now goes, edited in the admin (*Redirects*). A blank new address answers 410
    Gone. Ones marked for the sitemap are listed in the API's sitemap for the club's website."""
    name = models.CharField(max_length=64, help_text='User friendly name', blank=True, null=True)
    site = models.ForeignKey(Site, on_delete=models.CASCADE, verbose_name=_('site'))
    old_path = models.CharField(
        _('redirect from'),
        max_length=190,
        db_index=True,
        help_text=_('A path without the domain name, such as /events/search/.'),
    )
    new_path = models.CharField(
        _('redirect to'),
        max_length=200,
        blank=True,
        help_text=_('A path, as above, or a full URL starting with http://.'),
    )
    sitemap = models.BooleanField(default=False, verbose_name='Include in Sitemap')

    class Meta:
        verbose_name = _('redirect')
        verbose_name_plural = _('redirects')
        db_table = 'django_redirect2'
        unique_together = (('site', 'old_path'),)
        ordering = ('old_path',)

    def __str__(self):
        return "%s ---> %s" % (self.old_path, self.new_path)

    def clean(self):
        if not self.name and self.sitemap:
            raise ValidationError('A name is required to include this redirect in the sitemap')


@reversion.register()
class Notification(models.Model):
    """A notice for the club's website (read through the API): an alert or notification, shown on one page, a
    folder of pages, or every page (``All``), until it expires."""
    title = models.CharField(max_length=128)
    message = models.TextField(max_length=500)
    format = models.CharField(max_length=12, choices=FORMATS)
    type = models.CharField(max_length=8, choices=NOTIF_TYPE)
    dismissible = models.BooleanField(default=False)
    target = models.CharField(max_length=200,
                              help_text="A page's path, such as /services/lighting.html or /events/, or a folder's "
                                        "name, such as events. All for every page.")
    expires = models.DateTimeField()

    def __str__(self):
        return self.title + " - " + self.target

    class Meta:
        unique_together = ("format", "target")


HEX_COLOR = RegexValidator(r'^#[0-9a-fA-F]{6}$', 'Give a color as # and six hex digits, like #31708f.')
ICON_NAME = RegexValidator(r'^[a-z0-9-]+$', 'Give the icon name only, in small letters, like book or box-seam.')


def link_address(value):
    """A quick link's address must be a full ``http(s)://`` link or a path on the LNLDB."""
    if not (value.startswith('https://') or value.startswith('http://') or value.startswith('/')):
        raise ValidationError('Give a full address starting with https:// or a page on the LNLDB starting with /.')


class QuickLinkQuerySet(models.QuerySet):
    """``QuickLink.objects``."""

    def visible_to(self, user):
        """ The links Home shows this person: switched on, and for no group in particular or for one of theirs. """
        if not user.is_authenticated or not user.is_lnl:
            return self.none()
        mine = user.groups.all()
        return self.filter(active=True).filter(models.Q(groups__isnull=True) | models.Q(groups__in=mine))\
            .distinct().order_by('order', 'name')


@reversion.register()
class QuickLink(models.Model):
    """ A link in the row of quick links on Home, edited in the admin. """
    name = models.CharField(max_length=40)
    url = models.CharField('address', max_length=300, validators=[link_address],
                           help_text='A full address (https://...) opens in a new tab; a page on the LNLDB '
                                     '(/db/...) opens in place.')
    icon = models.CharField(max_length=40, default='link-45deg', validators=[ICON_NAME],
                            help_text='A Bootstrap Icons name, without "bi-": see icons.getbootstrap.com.')
    colour = models.CharField(max_length=7, default='#31708f', validators=[HEX_COLOR],
                              help_text="The color of the link's icon.")
    order = models.PositiveSmallIntegerField(default=0, help_text='Smaller numbers come first.')
    active = models.BooleanField('shown', default=True, help_text='Untick to hide the link without deleting it.')
    groups = models.ManyToManyField(Group, blank=True, related_name='quick_links',
                                    help_text='Who sees the link. Leave empty for every LNL member.')

    objects = QuickLinkQuerySet.as_manager()

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.name

    def clean_fields(self, exclude=None):
        # People paste the class name from the icon site: keep only the icon's name.
        self.icon = (self.icon or '').strip().removeprefix('bi ').removeprefix('bi-')
        super().clean_fields(exclude)

    @property
    def external(self):
        # "//host/page" is another site too: a browser reads it as that host, not as a path here.
        return not self.url.startswith('/') or self.url.startswith('//')


#: Every section Home can show: (key, name in the admin, where it sits, default order). Each is drawn by code in
#: events/home.py, so this list is code too; HomeSection rows switch them on and off, order them and limit them.
HOME_SECTIONS = (
    ('checkin', 'Check in (while an event is on)', 'banner', 10),
    ('owed', 'To do after your events', 'main', 10),
    ('next', 'Your next events', 'main', 20),
    ('meeting', 'Next meeting', 'main', 30),
    ('chief', 'Needs a chief', 'main', 40),
    ('approve', 'Waiting for approval', 'main', 50),
    ('requests', 'Your upcoming requests (clients)', 'main', 60),
    ('chief-week', 'Missing a chief this week (the VP)', 'main', 42),
    ('crew', 'Crew wanted (the VP)', 'main', 44),
    ('access', 'Card access to do (the President)', 'side', 30),
    ('payers', 'No payer yet (the Treasurer)', 'main', 46),
    ('unpaid', 'Unpaid bills (the Treasurer)', 'main', 48),
    ('year', 'This fiscal year (the Treasurer)', 'side', 15),
    ('film-details', 'Films needing details (the Head Projectionist)', 'main', 52),
    ('projectionists', 'Projectionists needed (the Head Projectionist)', 'main', 54),
    ('film-week', 'Film nights this week (the Head Projectionist)', 'main', 56),
    ('unadvertised', 'Films not advertised yet (the Head Projectionist)', 'main', 58),
    ('notices', 'Meeting notices to write (the Secretary)', 'main', 62),
    ('attendance', 'Attendance to record (the Secretary)', 'main', 64),
    ('minutes', 'Minutes to write (the Secretary)', 'main', 66),
    ('membership', 'Active status changes (the Secretary)', 'side', 40),
    ('put-in', 'Temp IDs to put in (the Advisor)', 'main', 68),
    ('trainings', 'Trainings expiring (the Technical Director)', 'main', 70),
    ('jobs', 'Scheduled jobs (the Webmaster)', 'main', 72),
    ('member-details', 'Members missing details (the Webmaster)', 'main', 74),
    ('radios', 'Radios (the Repeater Manager)', 'side', 50),
    ('money', 'Billing and money', 'side', 10),
    ('term', 'This term (your events, hours and meetings)', 'side', 20),
    ('soon', 'Happening in the next few days', 'foot', 10),
)
HOME_SECTION_NAMES = {key: name for key, name, place, order in HOME_SECTIONS}
HOME_SECTION_PLACES = {'banner': 'Top of the page', 'main': 'Main column', 'side': 'Side column',
                       'foot': 'Foot of the page'}
#: Where a section tied to officer positions or role groups goes instead: its role's own block, at the top of Home.
HOME_ROLE_PLACE = 'Role block (top)'


@reversion.register()
class HomeSection(models.Model):
    """ Whether a section of Home shows, where in its column, and to whom. Edited in the admin. A section tied to
    officer positions is that role's: it shows only to their holders and stand-ins, in the role block at the top. One
    tied to role groups, for a role that is a group rather than a position (Repeater Manager), shows only to their
    members, in a block of its own at the top headed with the group's name. """
    key = models.CharField('section', max_length=20, unique=True,
                           choices=[(key, name) for key, name, place, order in HOME_SECTIONS])
    active = models.BooleanField('shown', default=True, help_text='Untick to take the section off Home for everyone.')
    order = models.PositiveSmallIntegerField(default=0, help_text='Smaller numbers come first within the same column.')
    groups = models.ManyToManyField(Group, blank=True, related_name='home_sections',
                                    help_text='Only these groups see the section. Leave empty for everyone the '
                                              'section is for. Either way, a section only shows to people allowed '
                                              'to use the page it links to.')
    positions = models.ManyToManyField(
        'accounts.Officer', blank=True, related_name='home_sections',
        help_text="Makes it these officers' own: only their holders and whoever stands in for them see it, in the role "
                  "block at the top of Home. Others don't, even if allowed the page. Leave empty for everyone.")
    role_groups = models.ManyToManyField(
        Group, blank=True, related_name='home_role_sections',
        help_text="Makes it these groups' own, for a role that is a group and not an officer position: only their members "
                  "see it, in a block at the top of Home headed with the group's name. Leave empty for everyone.")

    class Meta:
        ordering = ('order', 'key')

    def __str__(self):
        return HOME_SECTION_NAMES.get(self.key, self.key)

    @property
    def place(self):
        return {key: place for key, name, place, order in HOME_SECTIONS}.get(self.key)


class JobRun(models.Model):
    """When a scheduled job last ran and what it said (``data/jobs.py``). One row per job, plus one for the command
    itself."""
    name = models.CharField(max_length=64, unique=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    failed = models.BooleanField(default=False)
    message = models.TextField(blank=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'scheduled job'

    def __str__(self):
        return self.name
