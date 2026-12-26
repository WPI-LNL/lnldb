"""The analytics lists people edit in the Django admin."""
from django.contrib import admin

from helpers.admin import KeepsPurposeMixin, VersionAdmin

from .models import ChargeKind, ChargeRule, EquipmentType, HourValue, KeptReport, Milestone


@admin.register(Milestone)
class MilestoneAdmin(VersionAdmin):
    """The days marked on every chart of terms or years."""
    list_display = ('label', 'day')
    date_hierarchy = 'day'
    search_fields = ('label', 'notes')


@admin.register(ChargeKind)
class ChargeKindAdmin(KeepsPurposeMixin, VersionAdmin):
    """What a charge can be for."""
    list_display = ('name', 'order', 'takes_equipment', 'purpose')
    list_editable = ('order',)
    list_filter = ('takes_equipment',)
    search_fields = ('name',)


@admin.register(EquipmentType)
class EquipmentTypeAdmin(KeepsPurposeMixin, VersionAdmin):
    """The sorts of gear LNL hires in, with what buying each would cost, for the Buy or rent chart."""
    list_display = ('name', 'order', 'purchase_price', 'yearly_upkeep', 'replace_percent', 'purpose')
    list_editable = ('order', 'purchase_price', 'yearly_upkeep', 'replace_percent')
    list_filter = (('purchase_price', admin.EmptyFieldListFilter),)
    search_fields = ('name', 'notes')
    filter_horizontal = ('goes_with',)
    fieldsets = (
        (None, {'fields': ('name', 'order', 'purpose', 'goes_with')}),
        ("Buy or rent", {'fields': ('purchase_price', 'yearly_upkeep', 'replace_percent')}),
        (None, {'fields': ('notes',)}),
    )


@admin.register(ChargeRule)
class ChargeRuleAdmin(VersionAdmin):
    """How a charge is placed by its name. A change shows on the charts at once: nothing is saved on the charges."""
    list_display = ('order', 'pattern', 'event_pattern', 'source', 'kind', 'equipment', 'is_word', 'active')
    list_display_links = ('pattern', 'event_pattern')
    list_select_related = ('kind', 'equipment')
    list_editable = ('order', 'active')
    list_filter = ('active', 'kind', 'equipment')
    search_fields = ('pattern', 'event_pattern', 'notes')
    fieldsets = (
        ("When a charge has", {'fields': ('pattern', 'event_pattern', 'source', 'credit')}),
        ("It is", {'fields': ('kind', 'equipment', 'is_word')}),
        (None, {'fields': ('order', 'active', 'notes')}),
    )


@admin.register(KeptReport)
class KeptReportAdmin(VersionAdmin):
    """Reports kept as they stood. They are made on a report's page. Here one can be given a note or deleted, and
    nothing else about it changes. Its figures show only to whoever may read the copy on the site."""
    list_display = ('title', 'period', 'note', 'kept_on', 'kept_by')
    list_filter = ('slug',)
    list_select_related = ('kept_by',)
    search_fields = ('title', 'period', 'note')
    date_hierarchy = 'kept_on'
    readonly_fields = ('slug', 'title', 'period', 'address', 'filename', 'figures', 'kept_on', 'kept_by')

    def has_add_permission(self, request):
        return False

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if obj is None or obj.may_read(request.user):
            return fields
        return [name for name in fields if name != 'figures']

    def lookup_allowed(self, lookup, value, request):
        """The list can't be narrowed by the figures."""
        return not lookup.startswith('figures') and super().lookup_allowed(lookup, value, request)


@admin.register(HourValue)
class HourValueAdmin(VersionAdmin):
    """What an hour of a volunteer's work is worth, for the Crew tab's What the hours are worth."""
    list_display = ('day', 'hourly', 'source')
    search_fields = ('source',)
