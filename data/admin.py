"""Admin for the club's details, Home's quick links and sections, redirects, website notices, the scheduled jobs' log
and the admin's own log."""
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.contrib.redirects.models import Redirect as BaseRedirect
from django.contrib.sites.models import Site
from django import forms
from django.conf import settings
from django.db.models import Case, IntegerField, When
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html

from helpers.admin import OneRowMixin, OrderedListAdmin, PicksMixin, ReadOnlyAdmin, VersionAdmin, titled

from .jobs import HEARTBEAT, all_jobs, quiet_since
from .models import (HOME_ROLE_PLACE, HOME_SECTIONS, HOME_SECTION_PLACES, ClubDetails, HomeSection, JobRun, Notification,
                     QuickLink, ResizedRedirect)


class RedirectAdmin(VersionAdmin):
    """Old addresses and where they go. Replaces Django's own redirects admin."""
    list_display = ('old_path', 'new_path', 'name', 'sitemap')
    list_filter = ('sitemap',)
    search_fields = ('old_path', 'new_path', 'name')
    fields = ('old_path', 'new_path', 'name', 'sitemap', 'site')

    def get_changeform_initial_data(self, request):
        return {'site': settings.SITE_ID, **super().get_changeform_initial_data(request)}


admin.site.unregister(BaseRedirect)
admin.site.register(ResizedRedirect, RedirectAdmin)


@admin.register(Notification)
class NotificationAdmin(VersionAdmin):
    """Notices for the club's website."""
    list_display = ('title', 'target', 'format', 'type', 'expires', 'showing')
    list_filter = ('format', 'type', 'expires')
    search_fields = ('title', 'message', 'target')
    ordering = ('-expires',)

    @admin.display(boolean=True, description='Showing')
    def showing(self, notice):
        return notice.expires > timezone.now()


@admin.register(ClubDetails)
class ClubDetailsAdmin(OneRowMixin, VersionAdmin):
    """The one row of club details (``ClubDetails`` says what each is for)."""
    fieldsets = (
        ('Email addresses', {'fields': (
            'email', 'president_email', 'vp_email', 'vp_list_email', 'secretary_email', 'treasurer_email',
            'webmaster_email', 'hp_email', 'news_email', 'chiefs_needed_lists')}),
        ('Phone and address', {'fields': ('phone', 'care_of', 'street', 'city', 'zip_code')}),
        ('Links', {'fields': ('repeater_guidelines_url', 'privacy_url', 'opt_out_url', 'photos_url', 'slack_url')}),
        ('On the page Campus Police use', {'fields': ('callers_note', 'stage_note')}),
    )


class QuickLinkForm(forms.ModelForm):
    """The quick link form, with the browser's color picker for the color."""

    class Meta:
        model = QuickLink
        fields = '__all__'
        labels = {'colour': 'Color'}  # the stored name keeps its spelling
        widgets = {'colour': forms.TextInput(attrs={'type': 'color'})}


@admin.register(QuickLink)
class QuickLinkAdmin(PicksMixin, OrderedListAdmin):
    """ Home's quick links: what each one says, where it goes, and who sees it. """
    form = QuickLinkForm
    list_display = ('name', 'swatch', 'url', 'seen_by', 'order', 'active')
    list_filter = ('active', 'groups')
    search_fields = ('name', 'url')
    autocomplete_fields = ('groups',)
    fields = ('name', 'url', 'icon', 'colour', 'order', 'active', 'groups')

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups')

    @admin.display(description='Look')
    def swatch(self, link):
        return format_html('<i class="bi bi-{}" style="color:{}" aria-hidden="true"></i> {}', link.icon, link.colour, link.icon)

    @admin.display(description='Seen by')
    def seen_by(self, link):
        return ', '.join(g.name for g in link.groups.all()) or 'Every LNL member'


@admin.register(HomeSection)
class HomeSectionAdmin(PicksMixin, VersionAdmin):
    """
    Home's sections: shown or not, their order within their place, and which groups, officer positions or role groups
    see them. The sections themselves are code (events/home.py), so there is one row per section and none is deleted
    here. One is added only for a section that has no row yet: its migration makes none where the officer position it
    looks for is missing.
    """
    copies = False
    list_display = ('__str__', 'where', 'order', 'active', 'seen_by', 'roles')
    list_display_links = ('__str__',)
    list_editable = ('order', 'active')
    list_filter = ('active', 'groups', 'positions', 'role_groups')
    autocomplete_fields = ('groups', 'positions', 'role_groups')
    fieldsets = (
        (None, {'fields': ('key', 'active', 'order')}),
        ('Who sees it', {'fields': ('groups',)}),
        ("Whose own it is, in a block at the top", {'fields': ('positions', 'role_groups')}),
    )
    readonly_fields = ('key',)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups', 'positions', 'role_groups')

    def get_ordering(self, request):
        # Listed as they sit on the page: by place (top, main column, side column, foot), then order.
        places = list(HOME_SECTION_PLACES)
        rank = [When(key=key, then=places.index(place)) for key, name, place, order in HOME_SECTIONS]
        return [Case(*rank, default=len(places), output_field=IntegerField()).asc(), 'order']

    def has_add_permission(self, request):
        return super().has_add_permission(request) and bool(
            {key for key, *rest in HOME_SECTIONS} - set(HomeSection.objects.values_list('key', flat=True)))

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields if obj else ()

    def save_model(self, request, obj, form, change):
        if not change and 'order' not in form.changed_data:
            # A new row keeps the section where it was without one.
            obj.order = {key: order for key, name, place, order in HOME_SECTIONS}[obj.key]
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Where')
    def where(self, section):
        if section.positions.all() or section.role_groups.all():
            return HOME_ROLE_PLACE
        return HOME_SECTION_PLACES.get(section.place, '')

    @admin.display(description='Seen by')
    def seen_by(self, section):
        return ', '.join(g.name for g in section.groups.all()) or 'Everyone it is for'

    @admin.display(description='Role')
    def roles(self, section):
        return ', '.join([p.title for p in section.positions.all()] + [g.name for g in section.role_groups.all()]) or None


def warn_if_jobs_stopped(request):
    """Say so when the scheduled jobs haven't run for an hour, so a cron line that stops is noticed."""
    last = quiet_since()
    if last == 'never':
        messages.warning(request, 'The scheduled jobs have never run here. See "Scheduled jobs" in '
                                  'docs/develop/deploy.rst.')
    elif last is not None:
        messages.warning(request, 'The scheduled jobs last ran on %s. The server should run them every 15 minutes; '
                                  'check its crontab.' % date_format(timezone.localtime(last), 'DATETIME_FORMAT'))


@admin.register(JobRun)
class JobRunAdmin(ReadOnlyAdmin):
    """When each scheduled job last ran, and what it said. To read; the jobs are in code (data/jobs.py)."""
    list_display = ('name', 'due', 'started', 'went_well', 'message')
    fields = ('name', 'started', 'finished', 'failed', 'message')
    list_filter = ('failed',)
    search_fields = ('name', 'message')

    @admin.display(description='Due')
    def due(self, record):
        return next((job.schedule for job in all_jobs() if job.name == record.name),
                    'every 15 minutes' if record.name == HEARTBEAT else 'with its job')

    @admin.display(boolean=True, description='Went well')
    def went_well(self, record):
        return not record.failed

    def changelist_view(self, request, extra_context=None):
        warn_if_jobs_stopped(request)
        return super().changelist_view(request, extra_context)


@admin.register(LogEntry)
class LogEntryAdmin(ReadOnlyAdmin):
    """What was changed in the admin, by whom, and who acted as whom (``accounts/acting.py``). For superusers, since it
    names records of every kind."""
    list_display = fields = ('when', 'who', 'what', 'change', 'done', 'kind')
    list_filter = (('action_time', titled('when')), ('action_flag', titled('what was done')))
    list_select_related = ('user', 'content_type')
    search_fields = ('object_repr', 'change_message', 'user__username', 'user__first_name', 'user__last_name')

    @admin.display(description='When', ordering='action_time')
    def when(self, entry):
        return date_format(timezone.localtime(entry.action_time), 'DATETIME_FORMAT')

    @admin.display(description='Who', ordering='user')
    def who(self, entry):
        return str(entry.user)

    @admin.display(description='What', ordering='object_repr')
    def what(self, entry):
        return entry.object_repr

    @admin.display(description='Change')
    def change(self, entry):
        return entry.get_change_message()

    @admin.display(description='Done', ordering='action_flag')
    def done(self, entry):
        return entry.get_action_flag_display()

    @admin.display(description='Kind of record', ordering='content_type')
    def kind(self, entry):
        return entry.content_type and entry.content_type.name

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser


admin.site.unregister(Site)


@admin.register(Site)
class SiteAdmin(OneRowMixin, admin.ModelAdmin):
    """The site's own address and name, which password emails use. The redirects belong to it, so it can't be deleted."""

    def the_row(self):
        return Site.objects.get_current()
