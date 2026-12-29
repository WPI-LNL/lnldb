"""The Django admin's front page and menu: every list under the job it is for, not the app that holds it.

To place a new list, add its ``app.Model`` to a section below. One that isn't placed shows under *Everything else*, and a
test fails until it is. A list shows only to whoever may open it, whatever is written here.
"""
from urllib.parse import urlsplit

from django.contrib import admin
from django.contrib.admin.views.autocomplete import AutocompleteJsonView
from django.contrib.contenttypes.views import shortcut
from django.http import HttpResponseRedirect
from django.urls import path, reverse

from data.navigation import Link, _allowed
from helpers.challenges import is_officer_or_superuser

SECTIONS = (
    ('Events', (
        'events.BaseEvent',
        'events.EventKind',
        'events.Program',
        'events.EventGroup',
        'events.Location',
        'events.Building',
        'events.LocationRole',
        'events.Term',
        'events.CalendarNote',
        'events.OfficeHour',
        'events.EventRules',
        'events.ReportPrompt',
        'events.SurveyQuestion',
        'events.CallQuestion',
    )),
    ('Prices and services', (
        'events.Pricelist',
        'events.Service',
        'events.Category',
        'events.Extra',
        'events.Fee',
        'events.Discount',
    )),
    ('Clients', (
        'events.Organization',
        'events.ClientCategory',
    )),
    ('People and permissions', (
        'accounts.User',
        'auth.Group',
        'accounts.GroupRole',
        'accounts.Superuser',
        'accounts.Officer',
        'accounts.MembershipSettings',
        'members.TrainingType',
        'members.Training',
    )),
    ('Meetings and email', (
        'meetings.Meeting',
        'meetings.MeetingType',
        'meetings.TermMeeting',
        'meetings.MtgAttachment',
        'meetings.TargetEmailList',
        'emails.Letter',
    )),
    ('Projection', (
        'projection.FilmShowing',
        'projection.Projectionist',
        'projection.PITLevel',
        'projection.PitRequest',
    )),
    ('Access and keys', (
        'access.Access',
        'access.AccessLevel',
        'access.AccessReason',
        'access.AccessRequest',
        'access.TempIDRequest',
        'access.TempCard',
        'access.TempIDSettings',
        'access.KeyRing',
    )),
    ('Equipment', (
        'accounts.Radio',
        'devices.Laptop',
    )),
    ('Finance lists and settings', (
        'finance.FinanceSettings',
        'finance.SpendCategory',
        'finance.SpendingTarget',
        'finance.FundSource',
        'finance.WorkdayFund',
        'finance.RevenueSource',
        'finance.ProjectTag',
        'finance.SuggestionRule',
        'finance.PartitionCode',
        'finance.ColumnAlias',
    )),
    ('Finance records', (
        'finance.BooksTransfer',
        'finance.FundingRequest',
        'finance.ParsedTransaction',
        'finance.Billing',
        'finance.MultiBilling',
        'finance.BalanceCheckpoint',
        'finance.FundTransfer',
        'finance.FiscalYearClose',
        'finance.KeptReport',
    )),
    ('Analytics', (
        'analytics.ChargeKind',
        'analytics.ChargeRule',
        'analytics.EquipmentType',
        'analytics.HourValue',
        'analytics.MemberCount',
        'analytics.Milestone',
        'analytics.KeptReport',
    )),
    ('Home and the website', (
        'data.ClubDetails',
        'data.QuickLink',
        'data.HomeSection',
        'data.Notification',
        'data.ResizedRedirect',
        'data.Picture',
        'sites.Site',
    )),
)

#: Nobody changes these here. They come last, after *Everything else*.
LOGS = ('Logs and old records', (
    'admin.LogEntry',
    'data.JobRun',
    'access.BoxEvent',
    'accounts.RadioMove',
    'accounts.RadioChange',
    'finance.WorkdayTransaction',
    'finance.RuleOverride',
    'meetings.MeetingAnnounce',
    'meetings.AnnounceSend',
    'meetings.CCNoticeSend',
    'events.CCReport',
    'events.Hours',
    'events.Quote',
    'events.ExtraInstance',
    'events.OrganizationTransfer',
    'events.SurveyResponse',
    'events.PostEventSurvey',
    'projection.PitInstance',
    'events.Lighting',
    'events.Sound',
    'events.Projection',
))

#: What people change here most, by the admin's own log. The front page starts with these as shortcuts, a row of buttons
#: and not a section (css/admin.css): each is in its own section too.
OFTEN = (
    'accounts.User',
    'events.Pricelist',
    'events.Service',
    'data.ResizedRedirect',
    'data.Notification',
    'auth.Group',
    'events.Location',
    'devices.Laptop',
)

#: What people look for here and is changed on the site's own pages, with who may open each.
ON_THE_SITE = (
    Link('Emails and letters', 'emails:preview-list', is_officer_or_superuser),
    Link('Bills', 'finance:billing', 'events.bill_event'),
    Link('Charges', 'analytics:charges', 'analytics.edit_analytics'),
    Link('Terms and weekly meetings', 'accounts:secretary-terms', 'accounts.change_membership'),
    Link('Office hours', 'my:office-hours', 'events.manage_hours'),
    Link('Physical temp IDs', 'access:physical-temp-ids', 'access.view_tempcard'),
    Link('Radio IDs', 'accounts:mdc', 'accounts.view_member'),
)


class Picker(AutocompleteJsonView):
    """What a box offers as someone types. A list may say more about each there than its name (``name_in_pickers``), such
    as a room's building."""

    def serialize_result(self, obj, to_field_name):
        name = getattr(self.model_admin, 'name_in_pickers', str)
        return {**super().serialize_result(obj, to_field_name), 'text': name(obj)}


class LNLAdminSite(admin.AdminSite):
    site_header = site_title = 'LNLDB admin'
    index_title = 'Admin'
    site_url = '/db/'
    empty_value_display = '—'

    def get_app_list(self, request, app_label=None):
        """The sections, for the front page and the menu beside every list. One app's own page stays as Django has it."""
        apps = super().get_app_list(request, app_label)
        if app_label:
            return apps
        rows = {row['model']._meta.label: row for app in apps for row in app['models']}
        placed = {label for name, labels in (*SECTIONS, LOGS) for label in labels}
        found = [(name, [rows[label] for label in labels if label in rows]) for name, labels in (
            *SECTIONS, ('Everything else', [label for label in rows if label not in placed]), LOGS)]
        return [self._section(name, models) for name, models in found if models]

    @staticmethod
    def _section(name, models):
        """A section as Django's template draws an app. Its heading leads to it on the front page."""
        slug = 'in-' + name.lower().replace(',', '').replace(' ', '-')
        return {'name': name, 'app_label': slug, 'has_module_perms': True, 'models': models,
                'app_url': '%s#%s-%s' % (reverse('admin:index'), slug, models[0]['object_name'].lower())}

    def index(self, request, extra_context=None):
        """The front page: shortcuts to what is changed most, the sections, and what is changed on the site instead. A
        superuser is told there if the scheduled jobs have stopped."""
        if request.user.is_superuser:
            from data.admin import warn_if_jobs_stopped  # which needs this site to be there first
            warn_if_jobs_stopped(request)
        sections = self.get_app_list(request)
        rows = {row['model']._meta.label: row for section in sections for row in section['models']}
        often = [rows[label] for label in OFTEN if label in rows]
        on_the_site = [{'name': link.label, 'object_name': link.label.replace(' ', '-'), 'admin_url': link.url(),
                        'add_url': None, 'view_only': True} for link in ON_THE_SITE if _allowed(request.user, link.perm)]
        # Someone who may open a few lists needs no short list of them.
        first = [self._section('Shortcuts', often)] if len(rows) > 2 * len(OFTEN) and often else []
        last = [self._section('Changed on the site', on_the_site)] if on_the_site else []
        return super().index(request, {'app_list': first + last + sections, 'front_page': bool(sections),
                                       **(extra_context or {})})

    def autocomplete_view(self, request):
        return Picker.as_view(admin_site=self)(request)

    def get_urls(self):
        # Before Django's own, which has the same name.
        return [path('r/<path:content_type_id>/<path:object_id>/', self.admin_view(self.view_on_site),
                     name='view_on_site'), *super().get_urls()]

    def view_on_site(self, request, content_type_id, object_id):
        """*View on site* stays on the site the admin is on. Django sends it to the address saved under *Sites*."""
        found = urlsplit(shortcut(request, content_type_id, object_id).url)
        return HttpResponseRedirect(found._replace(scheme='', netloc='').geturl())
