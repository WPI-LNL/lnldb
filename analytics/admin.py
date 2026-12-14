"""Event analytics in the admin: a fallback for the lists, rules and choices that analytics' own pages edit."""
from django.contrib import admin
from reversion.admin import VersionAdmin

from analytics import models


@admin.register(models.ChargeKind)
class ChargeKindAdmin(VersionAdmin):
    list_display = ('name', 'pass_through', 'takes_equipment_type', 'purpose', 'active', 'order')
    list_editable = ('order',)


@admin.register(models.EquipmentType)
class EquipmentTypeAdmin(VersionAdmin):
    list_display = ('name', 'purchase_price', 'yearly_upkeep', 'replace_share', 'purpose', 'active', 'order')
    list_editable = ('order',)
    filter_horizontal = ('goes_with',)


@admin.register(models.ClassificationRule)
class ClassificationRuleAdmin(VersionAdmin):
    list_display = ('priority', 'pattern', 'match_on', 'applies_to', 'kind', 'equipment_type', 'collect', 'active')
    list_filter = ('active', 'match_on', 'applies_to', 'kind', 'collect')
    search_fields = ('pattern', 'notes')


class SplitInline(admin.TabularInline):
    model = models.ChargeSplit
    extra = 0


@admin.register(models.ChargeClassification)
class ChargeClassificationAdmin(VersionAdmin):
    list_display = ('__str__', 'kind', 'equipment_type', 'source', 'reviewed', 'updated_on')
    list_filter = ('source', 'reviewed', 'kind', 'equipment_type')
    raw_id_fields = ('rental', 'oneoff', 'multibill_charge')
    inlines = [SplitInline]

    def save_model(self, request, obj, form, change):
        """A line classified here was classified by a person."""
        obj.source, obj.updated_by = obj.HAND, request.user
        super().save_model(request, obj, form, change)


@admin.register(models.EventExclusion)
class EventExclusionAdmin(VersionAdmin):
    list_display = ('event', 'reason', 'added_by', 'added_on')
    raw_id_fields = ('event',)


@admin.register(models.Milestone)
class MilestoneAdmin(VersionAdmin):
    list_display = ('day', 'label')
    search_fields = ('label', 'notes')
