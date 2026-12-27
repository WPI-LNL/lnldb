"""The analytics lists people edit in the Django admin."""
from django.contrib import admin

from finance.admin import KeptCopyAdmin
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


admin.site.register(KeptReport, KeptCopyAdmin)


@admin.register(HourValue)
class HourValueAdmin(VersionAdmin):
    """What an hour of a volunteer's work is worth, for the Crew tab's What the hours are worth."""
    list_display = ('day', 'hourly', 'source')
    search_fields = ('source',)
