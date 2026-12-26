"""The admin for card access: levels, reasons, temp cards and key rings are set up here; access is mostly kept on its
own pages."""
from django.contrib import admin

from helpers.admin import KeepsMixin, OneRowMixin, ReadOnlyAdmin, VersionAdmin

from .models import (Access, AccessLevel, AccessReason, AccessRequest, BoxEvent, KeyRing, RequestLine,
                     TempCard, TempCardLog, TempIDRequest, TempIDSettings)


@admin.register(AccessLevel)
class AccessLevelAdmin(KeepsMixin, VersionAdmin):
    """LNL's access levels. One the temp ID settings name can't be deleted: the setting would empty itself."""
    list_display = ('short_name', 'name', 'order')
    instead = "Choose another in the temp ID settings first, if they name this one."

    def kept(self, rows):
        settings = TempIDSettings.load()
        named = {settings.level, settings.office, *settings.covering.all()}
        return ['%s: the temp ID settings name it' % level for level in rows if level in named]


@admin.register(AccessReason)
class AccessReasonAdmin(KeepsMixin, VersionAdmin):
    """Why someone has access. The one the temp ID settings name can't be deleted, as a level can't."""
    list_display = ('name', 'ends', 'month', 'day', 'order')
    instead = AccessLevelAdmin.instead

    def kept(self, rows):
        return ['%s: the temp ID settings name it' % reason for reason in rows if reason == TempIDSettings.load().reason]


@admin.register(Access)
class AccessAdmin(VersionAdmin):
    list_display = ('person', 'level', 'ends', 'status', 'in_wpi', 'wpi_ends')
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
    goes_back_with = ('lines',)
    raw_id_fields = ('made_by',)


@admin.register(TempIDSettings)
class TempIDSettingsAdmin(OneRowMixin, VersionAdmin):
    """The one row of temp ID settings (``TempIDSettings`` says what each is for)."""
    filter_horizontal = ('told_of_requests', 'told_to_put_in', 'covering')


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
    list_display = ('label', 'number', 'wpi_id', 'state', 'holder', 'since')
    list_select_related = ('holder',)
    list_filter = ('state',)
    search_fields = ('label', 'number', 'wpi_id')
    readonly_fields = ('state', 'holder', 'since', 'reminded_on')
    inlines = (TempCardLogInline,)


@admin.register(KeyRing)
class KeyRingAdmin(VersionAdmin):
    """Rings are entered here; their keys and seals are in the wiki. Where a ring is changes only through the lockbox on
    the Keys page, so each move is logged."""
    list_display = ('label', 'order', 'owner', 'holder', 'remind_days')
    list_editable = ('order',)
    list_select_related = ('owner', 'holder')
    raw_id_fields = ('owner',)
    readonly_fields = ('holder', 'since', 'reminded_on')


@admin.register(BoxEvent)
class BoxEventAdmin(ReadOnlyAdmin):
    """The lockbox log, to read only: it can't be edited (A11)."""
    list_display = ('on', 'kind', 'ring', 'by', 'to')
    list_select_related = ('ring', 'by', 'to')
    list_filter = ('kind', 'ring')
