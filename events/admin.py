"""Django admin for events, price lists, clients, locations and extras.

Every event model is registered with django-reversion's ``VersionAdmin``, so admin edits keep a history. Day-to-day
work happens in the site; the admin is for reference data (price lists, services, extras, locations) and repairs.
"""
from django.contrib import admin
from polymorphic.admin import PolymorphicChildModelAdmin, PolymorphicParentModelAdmin
from reversion.admin import VersionAdmin

from finance.models import Billing
from . import models


def enable_show_in_wo_form(modeladmin, request, queryset):
    queryset.update(show_in_wo_form=True)


enable_show_in_wo_form.short_description = "Make locations show up in workorder form"


def disable_show_in_wo_form(modeladmin, request, queryset):
    queryset.update(show_in_wo_form=False)


disable_show_in_wo_form.short_description = "Make locations NOT show up in Workorder form"


def enable_setup_only(modeladmin, request, queryset):
    queryset.update(setup_only=True)


enable_setup_only.short_description = "Set Location as a Setup Location"


def disable_setup_only(modeladmin, request, queryset):
    queryset.update(setup_only=False)


disable_setup_only.short_description = "UN-Set Location as a Setup Location"


def client_archive(modeladmin, request, queryset):
    queryset.update(archived=True)


client_archive.short_description = "Set As Archived"


def client_unarchive(modeladmin, request, queryset):
    queryset.update(archived=False)


client_unarchive.short_description = "UN-Set As Archived"


class EventBillingInline(admin.TabularInline):
    model = Billing


class EventCCInline(admin.TabularInline):
    model = models.EventCCInstance


class EventAttachmentInline(admin.TabularInline):
    model = models.EventAttachment


class EventHoursInline(admin.TabularInline):
    model = models.Hours


class ServiceInstanceInline(admin.TabularInline):
    model = models.ServiceInstance

class ServicePriceInline(admin.TabularInline):
    model = models.ServicePrice

class ExtraPriceInline(admin.TabularInline):
    model = models.ExtraPrice

class FeePriceInline(admin.TabularInline):
    model = models.FeePrice

class DiscountPriceInline(admin.TabularInline):
    model = models.DiscountPrice

class EventOccurrenceInline(admin.TabularInline):
    model = models.EventOccurrence


class EventAdmin(PolymorphicChildModelAdmin, VersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [EventCCInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline]
    filter_horizontal = ('crew', 'crew_chief', 'org')
    search_fields = ['event_name']
    readonly_fields = ['submitted_on']


class Event2019Admin(PolymorphicChildModelAdmin, VersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [ServiceInstanceInline, EventCCInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline]
    filter_horizontal = ('org', 'applied_fees', 'applied_discounts')
    search_fields = ['event_name']
    readonly_fields = ['submitted_on']


class BaseEventAdmin(VersionAdmin, PolymorphicParentModelAdmin):
    """The admin's event list. Opening an event shows the admin for its own model, 2012 or 2019."""
    child_models = models.Event, models.Event2019
    

class PricelistAdmin(admin.ModelAdmin):
    """A price list with its prices for services, extras, fees and discounts on one page."""
    inlines = [ServicePriceInline, ExtraPriceInline, FeePriceInline, DiscountPriceInline]
    search_fields = ['name']


fieldsets = (
    ("Submitter Information", {
        'fields': ('submitted_by', 'submitted_ip', 'submitted_on')
    }),
    ('Event And Contact Information', {
        'fields': ('event_name', 'event_status', 'lnl_contact', 'description', 'internal_notes', 'contact', 'org', 'billing_org')
    }),
    ('Scheduling & Location', {
        'fields': ('datetime_setup_complete', 'datetime_start', 'datetime_end',
            'location', 'reference_code', 'event_id')
    }),
    ('Services', {
        'fields': ('lighting', 'lighting_reqs', 'sound', 'sound_reqs', 'projection', 'proj_reqs', 'otherservices',
                   'otherservice_reqs')
    }),
    ('Status Flags', {
        'fields': ('billed_in_bulk',
                   ('approved', 'approved_on', 'approved_by'),
                   ('reviewed', 'reviewed_on', 'reviewed_by'),
                   ('closed', 'closed_on', 'closed_by'),
                   ('cancelled', 'cancelled_on', 'cancelled_by'),
                   'cancelled_reason')
    }),
    ('OLD STYLE DEPRECATED FIELDS', {
        'classes': ('collapse',),
        'fields': ('datetime_setup_start',  # now on EventCCInstance
                   'setup_location',  # now on EventCCInstance
                   'payment_amount')  # now in finance's Billing
    }),
)


class OrgAdmin(VersionAdmin):
    list_display = ('name', 'shortname', 'exec_email', 'user_in_charge', 'archived')
    list_filter = ('archived',)
    filter_horizontal = ('associated_users', 'associated_orgs')
    search_fields = ['name', 'shortname', 'email', 'exec_email', 'worktag']
    actions = [client_archive, client_unarchive]


class OTAdmin(admin.ModelAdmin):
    list_display = (
        'org', 'initiator', 'old_user_in_charge', 'new_user_in_charge', 'created', 'expiry',
        'completed_on', 'completed', 'is_expired', 'uuid')


class LocAdmin(admin.ModelAdmin):
    list_filter = ('show_in_wo_form', 'building', 'setup_only', 'holds_equipment')
    actions = [enable_show_in_wo_form, disable_show_in_wo_form, enable_setup_only, disable_setup_only]


class ExtraAdmin(admin.ModelAdmin):
    list_display = ('name', 'cost', 'category', 'disappear', 'checkbox')
    list_filter = ('category', 'disappear', 'checkbox')


admin.site.register(models.Hours)
admin.site.register(models.Building)
admin.site.register(models.Location, LocAdmin)
admin.site.register(models.Event, EventAdmin)
admin.site.register(models.Event2019, Event2019Admin)
admin.site.register(models.BaseEvent, BaseEventAdmin)
admin.site.register(models.CCReport)
admin.site.register(models.Organization, OrgAdmin)
admin.site.register(models.OrganizationTransfer, OTAdmin)
admin.site.register(models.Extra, ExtraAdmin)
admin.site.register(models.ExtraInstance)
admin.site.register(models.Lighting)
admin.site.register(models.Sound)
admin.site.register(models.Projection)
admin.site.register(models.Category)
admin.site.register(models.Service)
admin.site.register(models.PostEventSurvey)
admin.site.register(models.OfficeHour)
admin.site.register(models.Pricelist, PricelistAdmin)
admin.site.register(models.Fee)
admin.site.register(models.Discount)
admin.site.register(models.Quote)
