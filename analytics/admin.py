"""The analytics lists people edit in the Django admin."""
import re

from django.contrib import admin

from finance.admin import KeptCopyAdmin
from helpers.admin import KeepsPurposeMixin, VersionAdmin

from .reports import REPORTS
from .models import ChargeKind, ChargeRule, EquipmentType, HourValue, KeptReport, MemberCount, Milestone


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


def words_of(pattern, empty):
    """A rule's pattern as a list of words, or as it is when it is more than words with a bar between them."""
    return pattern if re.search(r'[\\^$.*+?()\[\]{}]', pattern) else ', '.join(pattern.split('|')) or empty


@admin.register(ChargeRule)
class ChargeRuleAdmin(VersionAdmin):
    """How a charge is placed by its name. A change shows on the charts at once: nothing is saved on the charges."""
    list_display = ('order', 'name_has', 'event_has', 'source', 'credit', 'kind', 'equipment', 'is_word', 'active')
    list_display_links = ('name_has',)
    list_select_related = ('kind', 'equipment')
    list_editable = ('order', 'active')
    list_filter = ('active', 'kind', 'equipment')
    search_fields = ('pattern', 'event_pattern', 'notes')
    search_help_text = ("Rules say what a charge was for from its name, lowest order first. A rule matches a name with any "
                        "of its words. One word of several: a charge that matches more than one type of gear is mixed. "
                        "A change shows on the charts at once. To fix a single charge, use What charges were for on the "
                        "Money tab.")
    fieldsets = (
        ("When a charge has", {'fields': ('pattern', 'event_pattern', 'source', 'credit')}),
        ("It is", {'fields': ('kind', 'equipment', 'is_word')}),
        (None, {'fields': ('order', 'active', 'notes')}),
    )

    @admin.display(description="name has", ordering='pattern')
    def name_has(self, rule):
        return words_of(rule.pattern, 'Any name')

    @admin.display(description="event's name has", ordering='event_pattern')
    def event_has(self, rule):
        return words_of(rule.event_pattern, None)


@admin.register(KeptReport)
class KeptReportAdmin(KeptCopyAdmin):
    """Kept copies of analytics' reports. A copy of a report that asks for a permission of its own (the People report)
    is listed only for somebody who holds it, as on the site."""

    def get_queryset(self, request):
        closed = [slug for slug, listed in REPORTS.items()
                  if listed.permission and not request.user.has_perm(listed.permission)]
        return super().get_queryset(request).exclude(slug__in=closed)


@admin.register(HourValue)
class HourValueAdmin(VersionAdmin):
    """What an hour of a volunteer's work is worth, for the Crew tab's What the hours are worth."""
    list_display = ('day', 'hourly', 'source')
    search_fields = ('source',)


@admin.register(MemberCount)
class MemberCountAdmin(VersionAdmin):
    """How many members each group had on a day, for the Crew tab's Members chart. A job adds them; type in older terms."""
    list_display = ('day', 'role', 'people')
    list_filter = ('role',)
    date_hierarchy = 'day'
