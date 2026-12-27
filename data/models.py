"""Models the whole site shares: Home's quick links and sections, redirects for old addresses, notices for the
club's website, site-wide permissions, the scheduled jobs' log (``JobRun``) and the club's own details
(``ClubDetails``) and the pictures people put in Markdown (``Picture``). ``StupidCat`` is unused.

``QuickLink``, ``HomeSection`` and ``ClubDetails`` are edited in the admin. ``docs/reference/data.rst`` explains both.
"""
from django.conf import settings
from django.db import models

import reversion
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.contrib.sites.models import Site
from django.utils.translation import gettext_lazy as _

from data.storage import delete_files_with_rows
from helpers.settings_row import SettingsRow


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
    name = models.CharField(max_length=64, help_text='What to call it.', blank=True, null=True)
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
        help_text=_('A path, as above, or a full URL starting with https://.'),
    )
    sitemap = models.BooleanField(default=False, verbose_name='Include in the sitemap')

    class Meta:
        verbose_name = _('redirect')
        verbose_name_plural = _('redirects')
        db_table = 'django_redirect2'
        unique_together = (('site', 'old_path'),)
        ordering = ('old_path',)

    def __str__(self):
        return "%s to %s" % (self.old_path, self.new_path or "nowhere")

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
    ('calls', 'Crew chief calls open (the VP)', 'main', 45),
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


class ClubDetails(SettingsRow):
    """The club's addresses, phone and links, and what Campus Police read, set in the admin. One row (``load``), which a
    template gets with ``{% club_details as club %}``.

    The addresses the site sends *from* stay settings (``DEFAULT_FROM_ADDR``), because the mail server only takes the ones
    it knows. So does ``WEBMASTER_EMAIL``, where errors are emailed: that has to work when the database doesn't."""
    email = models.EmailField(default='lnl@wpi.edu', verbose_name='Club',
                              help_text="On bills, quotes and workorders, and the Contact us link of every email.")
    president_email = models.EmailField(default='lnl-p@wpi.edu', verbose_name='President',
                                        help_text='Told about keys and temp cards.')
    vp_email = models.EmailField(default='lnl-vp@wpi.edu', verbose_name='Vice President',
                                 help_text='Who quotes and emails say to write to about an event.')
    vp_list_email = models.EmailField(default='gr-lnl-vp-db@wpi.edu', verbose_name="Vice President's list",
                                      help_text='Gets what the site says about events: edits, survey answers, what is missing.')
    secretary_email = models.EmailField(default='lnl-s@wpi.edu', verbose_name='Secretary',
                                        help_text='Gets replies to meeting notices and welcome emails.')
    treasurer_email = models.EmailField(default='lnl-t@wpi.edu', verbose_name='Treasurer',
                                        help_text='On bills. Gets a copy of each, worktags and the billing digest.')
    webmaster_email = models.EmailField(
        default='lnl-w@wpi.edu', verbose_name='Webmaster',
        help_text='Who pages say to write to when something is wrong. Error emails go to the address in the '
                  "server's settings.")
    hp_email = models.EmailField(default='lnl-hp@wpi.edu', verbose_name='Head Projectionist',
                                 help_text='Told about films and PIT requests.')
    news_email = models.EmailField(default='lnl-news@wpi.edu', verbose_name='LNL News list',
                                   help_text='Named on Preferences.')
    chiefs_needed_lists = models.CharField(
        max_length=200, default='gr-lnl-needcc and lnl-active', verbose_name='Crew chiefs needed lists',
        help_text='The mailing lists Preferences says those alerts go to.')

    phone = models.CharField(max_length=30, blank=True, default='508-831-5595', help_text='On workorders. Blank for none.')
    care_of = models.CharField(max_length=100, blank=True, default='Student Activities Office',
                               help_text="The office on workorders' and old bills' address. Blank for none.")
    street = models.CharField(max_length=100, default='100 Institute Road')
    city = models.CharField(max_length=100, default='Worcester, MA', verbose_name='City and state')
    zip_code = models.CharField(max_length=10, default='01609-2280', verbose_name='ZIP code',
                                help_text='Bills and SGA forms print its first part.')

    repeater_guidelines_url = models.URLField(
        max_length=500, default='https://wiki.lnl.wpi.edu/policies/radios', verbose_name='Repeater guidelines',
        help_text='What members agree to before using radios.')
    privacy_url = models.URLField(max_length=500, default='https://lnl.wpi.edu/legal/privacy/',
                                  verbose_name='Privacy policy', help_text='What new members agree to.')
    opt_out_url = models.URLField(max_length=500, default='https://lnl.wpi.edu/legal/opt-out',
                                  verbose_name='Mailing list opt-out', help_text='In meeting notices and on Preferences.')
    photos_url = models.URLField(
        max_length=500, verbose_name='Event photos', help_text="Up to where the event's name goes, which the site adds.",
        default='https://wpi0.sharepoint.com/sites/gr-lnl/Event%20Photos/Forms/Thumbnails.aspx?view=7&q=')
    slack_url = models.URLField(max_length=500, default='https://wpilnl.slack.com', verbose_name='Slack workspace',
                                help_text='Where a #channel in a description links.')

    callers_note = models.TextField(
        verbose_name='Above the authorized callers', help_text="{email} becomes the club's address.",
        default='Listed Authorized Callers are the only members authorized to request access or green/red-light doors on '
                'behalf of LNL by calling dispatch. All requests for access on behalf of LNL by unauthorized individuals '
                'should be ignored and LNL should be notified at {email}.')
    stage_note = models.TextField(
        verbose_name='Above those trained for the stage', help_text="{email} becomes the club's address.",
        default='Listed below are the only members who have the training and authorization to access the Above-Stage area '
                'of Alden and perform stage rigging with the supervision of an authorized caller.')

    class Meta:
        verbose_name = verbose_name_plural = 'club details'

    def __str__(self):
        return 'Club details'

    @property
    def short_zip(self):
        """The ZIP code without its last four digits."""
        return self.zip_code.partition('-')[0]

    @property
    def for_campus_police(self):
        """The two notes with the club's address in them."""
        return [note.replace('{email}', self.email) for note in (self.callers_note, self.stage_note)]


class Picture(models.Model):
    """A picture an LNL member put in Markdown (``views.picture_upload``), kept in the public store and sent from this
    site by ``views.picture``. Deleting the row deletes the file, and its address stops working."""
    file = models.FileField(upload_to='markdown/', editable=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+',
                                    editable=False)
    uploaded_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_on']
        verbose_name = 'picture in Markdown'
        verbose_name_plural = 'pictures in Markdown'

    def __str__(self):
        return self.name

    @property
    def name(self):
        """The file's name, the last part of its address."""
        return self.file.name.rpartition('/')[2]


def pictures_in_use(names):
    """Which of these picture names any text on the site holds: every text column of every table, so a Markdown box
    added later is counted without a list to keep. Old versions in the history and the admin's log don't count. One
    query per column, however many names."""
    from functools import reduce
    from operator import or_

    from django.apps import apps
    names, found = set(names), set()
    if not names:
        return found
    for model in apps.get_models():
        if model._meta.app_label in ('reversion', 'admin', 'sessions') or model._meta.proxy:
            continue
        for field in model._meta.local_concrete_fields:
            if not isinstance(field, models.TextField):
                continue
            match = reduce(or_, (models.Q(**{field.name + '__contains': name}) for name in names))
            for text in model._base_manager.filter(match).values_list(field.name, flat=True):
                found |= {name for name in names if name in text}
    return found


delete_files_with_rows(Picture, 'file')
