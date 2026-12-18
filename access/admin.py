"""The admin for card access: levels, reasons and readers are set up here; access is mostly kept on its own pages."""
from django.contrib import admin
from reversion.admin import VersionAdmin

from .models import Access, AccessLevel, AccessReason, AccessRequest, Reader, RequestLine


@admin.register(AccessLevel)
class AccessLevelAdmin(VersionAdmin):
    list_display = ('short_name', 'name', 'order', 'also_adds')


@admin.register(AccessReason)
class AccessReasonAdmin(VersionAdmin):
    list_display = ('name', 'ends', 'month', 'day', 'order')


@admin.register(Reader)
class ReaderAdmin(VersionAdmin):
    list_display = ('code', 'name', 'building', 'schedule')
    list_filter = ('levels', 'building')
    search_fields = ('code', 'name', 'building')
    filter_horizontal = ('levels',)


@admin.register(Access)
class AccessAdmin(VersionAdmin):
    list_display = ('person', 'level', 'ends', 'status')
    list_filter = ('level', 'status')
    search_fields = ('person__first_name', 'person__last_name', 'person__username')
    raw_id_fields = ('person',)


class RequestLineInline(admin.TabularInline):
    model = RequestLine
    extra = 0
    raw_id_fields = ('access',)


@admin.register(AccessRequest)
class AccessRequestAdmin(VersionAdmin):
    """Requests are made on the Requests page; this is for repairs."""
    list_display = ('made_on', 'made_by')
    inlines = (RequestLineInline,)
    raw_id_fields = ('made_by',)
