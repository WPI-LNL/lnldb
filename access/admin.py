"""The admin for card access: levels, reasons, physical temp IDs and key rings are set up here; access is mostly kept on its
own pages."""
from django import forms
from django.contrib import admin
from django.utils.html import format_html

from helpers.admin import KEPT_FILES, KeepsMixin, OneRowMixin, ReadOnlyAdmin, VersionAdmin, titled

from .models import (Access, AccessLevel, AccessReason, AccessRequest, BoxEvent, KeyRing, RequestLine,
                     TempCard, TempCardLog, TempIDRequest, TempIDSettings)


@admin.register(AccessLevel)
class AccessLevelAdmin(KeepsMixin, VersionAdmin):
    """LNL's access levels. One the temp ID settings name can't be deleted: the setting would empty itself."""
    list_display = ('short_name', 'name', 'order')
    instead = "Choose another in the temp ID settings first, if they name this one."
    list_editable = ('order',)
    search_fields = ('short_name', 'name')

    def kept(self, rows):
        settings = TempIDSettings.load()
        named = {settings.level, settings.office, *settings.covering.all()}
        return ['%s: the temp ID settings name it' % level for level in rows if level in named]


@admin.register(AccessReason)
class AccessReasonAdmin(KeepsMixin, VersionAdmin):
    """Why someone has access. One that somebody's access is held for can't be deleted, since theirs would lose it, nor can
    the one the temp ID settings name."""
    list_display = ('name', 'ends', 'month', 'day', 'order')
    instead = AccessLevelAdmin.instead
    list_editable = ('order',)
    list_filter = ('ends',)
    search_fields = ('name',)

    def kept(self, rows):
        named = TempIDSettings.load().reason
        return [*('%s: the temp ID settings name it' % reason for reason in rows if reason == named),
                *('%s: somebody\'s access is held for it' % reason
                  for reason in rows if Access.objects.filter(reasons=reason).exists())]


@admin.register(Access)
class AccessAdmin(VersionAdmin):
    list_display = ('person', 'level', 'ends', 'status', 'in_wpi', 'wpi_ends')
    list_filter = ('level', 'status', 'in_wpi', 'ends')
    search_fields = ('person__first_name', 'person__last_name', 'person__nickname', 'person__username', 'note')
    autocomplete_fields = ('person',)
    fieldsets = (
        (None, {'fields': ('person', 'level', 'reasons', 'ends', 'status', 'note')}),
        ("What WPI's system has", {'fields': ('in_wpi', 'wpi_ends')}),
    )

    def get_queryset(self, request):
        # Named by its person and level, here and in the lists other forms pick one from
        return super().get_queryset(request).select_related('person', 'level')


class RequestLineInline(admin.TabularInline):
    model = RequestLine
    extra = 0
    autocomplete_fields = ('access',)

    def get_queryset(self, request):
        # Each line is headed by its person and level
        return super().get_queryset(request).select_related('access__person', 'access__level')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'access':
            kwargs['queryset'] = Access.objects.select_related('person', 'level')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(AccessRequest)
class AccessRequestAdmin(VersionAdmin):
    """Requests are made on the Requests page; this is for repairs."""
    copies = False
    formfield_overrides = KEPT_FILES
    list_display = ('made_on', 'made_by', 'asks')
    list_filter = ('made_on',)
    search_fields = ('made_by__first_name', 'made_by__last_name', 'lines__access__person__first_name',
                     'lines__access__person__last_name')
    inlines = (RequestLineInline,)
    goes_back_with = ('lines',)
    autocomplete_fields = ('made_by',)
    readonly_fields = ('the_file',)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('lines')

    def get_fields(self, request, obj=None):
        """A box that is only read would print where the file is stored."""
        return ('made_by', 'file' if obj is None or self.has_change_permission(request, obj) else 'the_file')

    @admin.display(description='File')
    def the_file(self, made):
        return format_html('<a href="{}">{}</a>', made.private_file_url(), made.download_name)

    @admin.display(description='Lines')
    def asks(self, made):
        return len(made.lines.all())


@admin.register(TempIDSettings)
class TempIDSettingsAdmin(OneRowMixin, VersionAdmin):
    """The one row of temp ID settings (``TempIDSettings`` says what each is for)."""
    filter_horizontal = ('told_of_requests', 'told_to_put_in', 'covering')
    fieldsets = (
        ('What a temp ID is', {'fields': ('level', 'reason', 'days_before', 'days_after')}),
        ('Who is told', {'fields': ('told_of_requests', 'told_to_put_in')}),
        ('Who needs none', {'fields': ('covering', 'office')}),
        ('Physical temp IDs', {'fields': ('card_reminder_days',)}),
    )


class TempIDRequestForm(forms.ModelForm):
    class Meta:
        labels = {'physical': "Wants a physical temp ID"}  # the field's own label is the member's words


@admin.register(TempIDRequest)
class TempIDRequestAdmin(VersionAdmin):
    """Requests are made and answered on the Temp IDs page; this is for repairs."""
    copies = False
    list_display = ('person', 'starts', 'ends', 'status', 'asked_on')
    form = TempIDRequestForm
    list_filter = ('status', ('physical', titled('physical temp ID')), 'starts')
    search_fields = ('person__first_name', 'person__last_name', 'person__nickname', 'person__username')
    autocomplete_fields = ('person', 'asked_by', 'decided_by', 'put_in_by', 'access')
    raw_id_fields = ('events',)
    save_on_top = True
    fieldsets = (
        (None, {'fields': ('person', 'starts', 'ends', 'events', 'why', 'physical', 'asked_by')}),
        ('The answer', {'fields': ('status', 'decided_by', 'decided_on', 'declined_because')}),
        ('Put in', {'fields': ('put_in_by', 'put_in_on', 'access', 'card')}),
    )


class TempCardLogInline(admin.TabularInline):
    model = TempCardLog
    extra = 0
    readonly_fields = ('on', 'by', 'state', 'holder')
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('by', 'holder')


@admin.register(TempCard)
class TempCardAdmin(KeepsMixin, VersionAdmin):
    """Cards are added here. Where a card is changes only on the Physical temp IDs page and by handing one over, so each
    change is logged. One with a log can't be deleted, since the log would go with it."""
    copies = False
    instead = "Mark it lost on the Physical temp IDs page instead, and its log stays."
    list_display = ('label', 'number', 'wpi_id', 'state', 'holder', 'since')
    list_select_related = ('holder',)
    list_filter = ('state',)
    search_fields = ('label', 'number', 'wpi_id', 'holder__first_name', 'holder__last_name')
    readonly_fields = ('state', 'holder', 'since', 'reminded_on')
    inlines = (TempCardLogInline,)

    def kept(self, rows):
        return ['%s: it has a log' % card for card in rows if card.log.exists()]


@admin.register(KeyRing)
class KeyRingAdmin(VersionAdmin):
    """Rings are entered here; their keys and seals are in the wiki. Where a ring is changes only through the lockbox on
    the Keys page, so each move is logged."""
    list_display = ('label', 'order', 'owner', 'holder', 'remind_days')
    list_editable = ('order',)
    list_select_related = ('owner', 'holder')
    search_fields = ('label', 'owner__first_name', 'owner__last_name', 'holder__first_name', 'holder__last_name')
    autocomplete_fields = ('owner',)
    readonly_fields = ('holder', 'since', 'reminded_on')


@admin.register(BoxEvent)
class BoxEventAdmin(ReadOnlyAdmin):
    """The lockbox log, to read only: it can't be edited (A11)."""
    list_display = ('on', 'kind', 'ring', 'by', 'to')
    list_select_related = ('ring', 'by', 'to')
    list_filter = ('kind', 'ring', 'on')
    search_fields = ('ring__label', 'by__first_name', 'by__last_name', 'to__first_name', 'to__last_name')
