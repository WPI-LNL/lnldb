"""The admin for card access: levels, reasons, temp cards, key rings and their keys are set up here; access and readers
are mostly kept on their own pages."""
from django.contrib import admin
from reversion.admin import VersionAdmin

from .models import (Access, AccessLevel, AccessReason, AccessRequest, BoxEvent, Key, KeyRing, Reader, RequestLine,
                     TempCard, TempCardLog, TempIDRequest, TempIDSettings)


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


@admin.register(TempIDSettings)
class TempIDSettingsAdmin(VersionAdmin):
    """The one row of temp ID settings: the level, the reason, and the positions told."""
    filter_horizontal = ('told_of_requests', 'told_to_put_in', 'covering')

    def has_add_permission(self, request):
        return not TempIDSettings.objects.exists() and super().has_add_permission(request)


@admin.register(TempIDRequest)
class TempIDRequestAdmin(VersionAdmin):
    """Requests are made and answered on the Temp IDs page; this is for repairs."""
    list_display = ('person', 'starts', 'ends', 'status', 'asked_on')
    list_filter = ('status',)
    search_fields = ('person__first_name', 'person__last_name', 'person__username')
    raw_id_fields = ('person', 'asked_by', 'decided_by', 'put_in_by', 'access', 'events')


class TempCardLogInline(admin.TabularInline):
    model = TempCardLog
    extra = 0
    readonly_fields = ('on', 'by', 'state', 'holder')
    can_delete = False


@admin.register(TempCard)
class TempCardAdmin(VersionAdmin):
    """Cards are added here. Where a card is changes only on the Temp cards page and by handing one over, so each
    change is logged."""
    list_display = ('label', 'number', 'state', 'holder', 'since')
    list_filter = ('state',)
    search_fields = ('label', 'number')
    readonly_fields = ('state', 'holder', 'since', 'reminded_on')
    inlines = (TempCardLogInline,)


class KeyInline(admin.TabularInline):
    model = Key
    extra = 1


@admin.register(KeyRing)
class KeyRingAdmin(VersionAdmin):
    """Rings and their keys are entered here. Where a ring is changes only through the lockbox on the Keys page, so
    each move is logged."""
    list_display = ('label', 'officer', 'sealed', 'seal', 'holder', 'remind_days')
    readonly_fields = ('holder', 'since', 'reminded_on')
    inlines = (KeyInline,)


@admin.register(BoxEvent)
class BoxEventAdmin(admin.ModelAdmin):
    """The lockbox log, to read only: it can't be edited (A11)."""
    list_display = ('on', 'kind', 'ring', 'by', 'to', 'seal_there')
    list_filter = ('kind', 'ring')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
