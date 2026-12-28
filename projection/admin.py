"""Admin for PIT levels, projectionists and film showings. Film showings are managed on their own pages under
Projection; the admin is for fixing one by hand."""
from django.contrib import admin

from helpers.admin import KeepsPurposeMixin, OldRecordAdmin, VersionAdmin
from projection.models import FilmShowing, PitInstance, PITLevel, Projectionist, PitRequest, Night


class LevelAdmin(KeepsPurposeMixin, VersionAdmin):
    """PIT levels. One somebody holds or has asked for, or that the membership settings name, can't be deleted,
    nor can one with a purpose."""
    instead = "Give its purpose, if it has one, to another first and empty it here. If the membership settings name it, " \
              "choose another there first. One somebody has passed stays."
    list_display = ('name_long', 'name_short', 'ordering', 'purpose')
    list_editable = ('ordering',)
    ordering = ('ordering', 'name_short')
    search_fields = ('name_long', 'name_short')


@admin.register(Projectionist)
class ProjectionistAdmin(VersionAdmin):
    """Projectionists and their licenses. A PIT is passed on their own page, and listed under PIT records."""
    copies = False
    list_display = ('user', 'highest', 'license_number', 'license_expiry')
    list_filter = ('license_expiry',)
    ordering = ('user__last_name', 'user__first_name')
    autocomplete_fields = ('user',)
    search_fields = ('user__first_name', 'user__last_name', 'user__nickname', 'user__username', 'license_number')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user').prefetch_related('pitinstances__pit_level')

    @admin.display(description='Highest PIT')
    def highest(self, projectionist):
        highest = projectionist.level
        return highest and highest.pit_level


@admin.register(PitInstance)
class PitInstanceAdmin(OldRecordAdmin):
    """Who passed which PIT and when, to read: a PIT is recorded on the projectionist's page."""
    list_display = ('projectionist', 'pit_level', 'created_on', 'valid')
    list_filter = ('pit_level', 'valid', 'created_on')
    list_select_related = ('projectionist__user', 'pit_level')
    ordering = ('-created_on', '-pk')
    search_fields = ('projectionist__user__first_name', 'projectionist__user__last_name', 'pit_level__name_long')


@admin.register(PitRequest)
class PitRequestAdmin(admin.ModelAdmin):
    list_display = ('projectionist', 'level', 'requested_on', 'scheduled_for', 'approved')
    list_filter = ('approved', 'level')
    list_select_related = ('projectionist__user', 'level')
    ordering = ('-requested_on',)
    autocomplete_fields = ('projectionist',)
    search_fields = ('projectionist__user__first_name', 'projectionist__user__last_name')


admin.site.register(PITLevel, LevelAdmin)


class NightInline(admin.TabularInline):
    model = Night
    raw_id_fields = ('event',)
    extra = 0

    def get_queryset(self, request):
        # Each row is named after its film and its event
        return super().get_queryset(request).select_related('film_showing', 'event')


@admin.register(FilmShowing)
class FilmShowingAdmin(VersionAdmin):
    goes_back_with = ('nights',)
    list_display = ('title', 'year', 'format', 'presents', 'advertised')
    list_select_related = ('format',)
    list_filter = ('advertised', 'format')
    search_fields = ('title', 'presents')
    fieldsets = (
        (None, {'fields': ('title', 'year', 'format', 'presents')}),
        ('On the films page', {'fields': ('advertised', 'poster', 'blurb', 'runtime', 'rating')}),
    )
    inlines = (NightInline,)
