from django.contrib import admin
from django.contrib.redirects.models import Redirect as BaseRedirect
from django import forms
from django.utils.html import format_html

from .models import ResizedRedirect, Notification, QuickLink


class RedirectAdmin(admin.ModelAdmin):
    pass


admin.site.index_template = "admin/index.html"
admin.site.unregister(BaseRedirect)
admin.site.register(ResizedRedirect, RedirectAdmin)
admin.site.register(Notification)


class QuickLinkForm(forms.ModelForm):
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
