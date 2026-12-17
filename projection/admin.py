"""Admin for PIT levels, projectionists and film showings. Film showings are managed on their own pages under
Projection; the admin is for fixing one by hand."""
from django.contrib import admin

from projection.models import FilmShowing, PitInstance, PITLevel, Projectionist, PitRequest, Night


class LevelAdmin(admin.ModelAdmin):
    list_display = ('name_short', 'name_long', 'ordering')


admin.site.register(Projectionist)
admin.site.register(PITLevel, LevelAdmin)
admin.site.register(PitInstance)
admin.site.register(PitRequest)


class NightInline(admin.TabularInline):
    model = Night
    raw_id_fields = ('event',)
    extra = 0


@admin.register(FilmShowing)
class FilmShowingAdmin(admin.ModelAdmin):
    list_display = ('title', 'year', 'format', 'presents', 'advertised')
    list_filter = ('advertised',)
    search_fields = ('title',)
    inlines = (NightInline,)
