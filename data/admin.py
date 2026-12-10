"""Admin for Home's quick links and sections, redirects and website notices."""
from django.contrib import admin
from django.contrib.redirects.models import Redirect as BaseRedirect
from django import forms
from django.db.models import Case, IntegerField, When
from django.utils.html import format_html

from .models import HOME_SECTIONS, HOME_SECTION_PLACES, HomeSection, Notification, QuickLink, ResizedRedirect


class RedirectAdmin(admin.ModelAdmin):
    """Old addresses and where they go. Replaces Django's own redirects admin."""


admin.site.index_template = "admin/index.html"
admin.site.unregister(BaseRedirect)
admin.site.register(ResizedRedirect, RedirectAdmin)
admin.site.register(Notification)


class QuickLinkForm(forms.ModelForm):
    """The quick link form, with the browser's colour picker for the colour."""

    class Meta:
        model = QuickLink
        fields = '__all__'
        widgets = {'colour': forms.TextInput(attrs={'type': 'color'})}


@admin.register(QuickLink)
class QuickLinkAdmin(admin.ModelAdmin):
    """ Home's quick links: what each one says, where it goes, and who sees it. """
    form = QuickLinkForm
    list_display = ('name', 'swatch', 'url', 'seen_by', 'order', 'active')
    list_editable = ('order', 'active')
    list_filter = ('active', 'groups')
    filter_horizontal = ('groups',)
    fields = ('name', 'url', 'icon', 'colour', 'order', 'active', 'groups')

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups')

    @admin.display(description='Look')
    def swatch(self, link):
        # The admin doesn't load Bootstrap Icons: show the colour and name the icon.
        return format_html('<span style="display:inline-block;width:.9em;height:.9em;border-radius:2px;'
                           'vertical-align:-.1em;background:{}"></span> {}', link.colour, link.icon)

    @admin.display(description='Seen by')
    def seen_by(self, link):
        return ', '.join(g.name for g in link.groups.all()) or 'Every LNL member'


@admin.register(HomeSection)
class HomeSectionAdmin(admin.ModelAdmin):
    """
    Home's sections: shown or not, their order within their place, and which groups see them. The sections
    themselves are code (events/home.py), so there is one row per section: none can be added or deleted here.
    """
    list_display = ('__str__', 'where', 'order', 'active', 'seen_by')
    list_display_links = ('__str__',)
    list_editable = ('order', 'active')
    list_filter = ('active', 'groups')
    filter_horizontal = ('groups',)
    fields = ('key', 'active', 'order', 'groups')
    readonly_fields = ('key',)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups')

    def get_ordering(self, request):
        # Listed as they sit on the page: by place (top, main column, side column, foot), then order.
        places = list(HOME_SECTION_PLACES)
        rank = [When(key=key, then=places.index(place)) for key, name, place, order in HOME_SECTIONS]
        return [Case(*rank, default=len(places), output_field=IntegerField()).asc(), 'order']

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Where')
    def where(self, section):
        return HOME_SECTION_PLACES.get(section.place, '')

    @admin.display(description='Seen by')
    def seen_by(self, section):
        return ', '.join(g.name for g in section.groups.all()) or 'Everyone it is for'
