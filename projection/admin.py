"""Admin for PIT levels, projectionists and film showings. Film showings are managed on their own pages under
Projection; the admin is for fixing one by hand."""
from django.contrib import admin

from helpers.admin import KeepsMixin, OldRecordAdmin
from projection.models import FilmShowing, PitInstance, PITLevel, Projectionist, PitRequest, Night


class LevelAdmin(KeepsMixin, admin.ModelAdmin):
    """PIT levels. One somebody holds or has asked for, or that the membership settings name, can't be deleted."""
    instead = "If the membership settings name it, choose another there first. One somebody has passed stays."
    list_display = ('name_short', 'name_long', 'ordering')


@admin.register(Projectionist)
class ProjectionistAdmin(admin.ModelAdmin):
    list_select_related = ('user',)  # a projectionist is named after their account
    raw_id_fields = ('user',)  # a list of everyone makes the page slow
    search_fields = ('user__first_name', 'user__last_name', 'user__username')


@admin.register(PitInstance)
class PitInstanceAdmin(OldRecordAdmin):
    """Who passed which PIT, to read: they are kept on the projectionist's page."""


@admin.register(PitRequest)
class PitRequestAdmin(admin.ModelAdmin):
    list_select_related = ('projectionist__user', 'level')  # a request is named after both
    raw_id_fields = ('projectionist',)


admin.site.register(PITLevel, LevelAdmin)


class NightInline(admin.TabularInline):
    model = Night
    raw_id_fields = ('event',)
    extra = 0

    def get_queryset(self, request):
        # Each row is named after its film and its event
        return super().get_queryset(request).select_related('film_showing', 'event')


@admin.register(FilmShowing)
class FilmShowingAdmin(admin.ModelAdmin):
    list_display = ('title', 'year', 'format', 'presents', 'advertised')
    list_select_related = ('format',)
    list_filter = ('advertised',)
    search_fields = ('title',)
    inlines = (NightInline,)
