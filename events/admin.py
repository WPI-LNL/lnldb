"""Django admin for events, price lists, clients, locations and extras.

Every event model is registered with django-reversion's ``VersionAdmin``, so admin edits keep a history. Day-to-day
work happens in the site; the admin is for reference data (price lists, services, extras, locations) and repairs.
"""
import datetime

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Q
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


def billed_events_using(pricelist):
    """How many events on this price list already have a bill. Prices are read live, so changing one changes what
    those events come to."""
    if pricelist is None or pricelist.pk is None:
        return 0
    return models.Event2019.objects.filter(pricelist=pricelist).filter(
        Q(billings__isnull=False) | Q(multibillings__isnull=False)).distinct().count()


CHANGE_BILLED = 'change_billed_events'
USE_A_COPY = ('This price list is used by %d billed event%s, and changing it changes what they come to. Use "Save as '
              'new" to make a copy with the new prices, or tick "Change billed events too".')


def refuse_changing_billed_events(pricelist):
    """Raise unless no billed event uses the price list."""
    count = billed_events_using(pricelist)
    if count:
        raise ValidationError(USE_A_COPY % (count, '' if count == 1 else 's'))


class PriceFormSet(forms.BaseInlineFormSet):
    """Prices on one price list. A change to a list that billed events use needs the tick box on the list's form."""

    def clean(self):
        super().clean()
        if self.has_changed() and not self.data.get(CHANGE_BILLED):
            refuse_changing_billed_events(self.instance)


class ServicePriceInline(admin.TabularInline):
    model = models.ServicePrice
    formset = PriceFormSet


class ExtraPriceInline(admin.TabularInline):
    model = models.ExtraPrice
    formset = PriceFormSet


class FeePriceInline(admin.TabularInline):
    model = models.FeePrice
    formset = PriceFormSet


class DiscountPriceInline(admin.TabularInline):
    model = models.DiscountPrice
    formset = PriceFormSet

class EventOccurrenceInline(admin.TabularInline):
    model = models.EventOccurrence


#: Shown, never edited: the status changes on the event's own page, which checks the move and logs it.
STATUS_FIELDS = ['state', 'event_status', 'approved', 'approved_on', 'approved_by', 'reviewed', 'reviewed_on',
                 'reviewed_by', 'closed', 'closed_on', 'closed_by', 'cancelled', 'cancelled_on', 'cancelled_by']


class StatusChangeInline(admin.TabularInline):
    """The status log, to read."""
    model = models.StatusChange
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class EventAdmin(PolymorphicChildModelAdmin, VersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [EventCCInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline, StatusChangeInline]
    filter_horizontal = ('crew', 'crew_chief', 'org')
    search_fields = ['event_name']
    readonly_fields = ['submitted_on', *STATUS_FIELDS]


class Event2019Admin(PolymorphicChildModelAdmin, VersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [ServiceInstanceInline, EventCCInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline, StatusChangeInline]
    filter_horizontal = ('org', 'applied_fees', 'applied_discounts')
    search_fields = ['event_name']
    readonly_fields = ['submitted_on', *STATUS_FIELDS]


class LooksLikeAnotherKind(admin.SimpleListFilter):
    """Events whose name or services suggest a different kind from the one they have. It only lists them: an officer
    decides, with the "Change kind" actions."""
    title = 'looks like another kind'
    parameter_name = 'looks_like'
    WORDS = {
        'rental': ('rental', 'rent ', 'equipment loan'),
        'internal': ('training', 'workshop', 'setup', 'strike', 'maintenance', 'inventory', 'reconfig', 'retreat',
                     'cleanup', 'clean up'),
        'placeholder': ('placeholder', 'fyi', 'not lnl', 'hold for'),
    }

    def lookups(self, request, model_admin):
        return [('rental', 'A rental, by name'), ('internal', 'An internal event, by name'),
                ('placeholder', 'A placeholder, by name'), ('mixed', 'Projection and other services')]

    def queryset(self, request, queryset):
        ordinary = queryset.filter(kind__purpose=models.EventKind.Purpose.DEFAULT)
        if self.value() in self.WORDS:
            named = Q()
            for word in self.WORDS[self.value()]:
                named |= Q(event_name__icontains=word)
            return ordinary.filter(named)
        if self.value() == 'mixed':
            events = models.BaseEvent.objects
            return ordinary.filter(pk__in=events.filter(models.HAS_PROJECTION).values('pk')) \
                .filter(pk__in=events.filter(models.HAS_OTHER_SERVICE).values('pk'))
        return queryset


def change_kind(kind):
    """An admin action that gives the chosen events a kind. An event nobody set a visibility for, and that is already
    approved, takes the new kind's."""
    def action(modeladmin, request, queryset):
        for event in queryset:
            event.kind, event.subtype = kind, None
            if event.approved:
                event.publish()
            event.save()
        messages.success(request, "%d events are now %s." % (len(queryset), kind))
    action.short_description = "Change kind to %s" % kind
    action.__name__ = 'change_kind_%d' % kind.pk
    return action


class BaseEventAdmin(VersionAdmin, PolymorphicParentModelAdmin):
    """The admin's event list. Opening an event shows the admin for its own model, 2012 or 2019."""
    child_models = models.Event, models.Event2019
    list_display = ('event_name', 'kind', 'state', 'visibility', 'datetime_start')
    list_filter = ('state', 'kind', LooksLikeAnotherKind, 'visibility')
    search_fields = ['event_name']

    def get_actions(self, request):
        actions = super().get_actions(request)
        if self.has_change_permission(request):
            for kind in models.EventKind.objects.filter(active=True):
                action = change_kind(kind)
                actions[action.__name__] = (action, action.__name__, action.short_description)
        return actions


class EventSubtypeInline(admin.TabularInline):
    model = models.EventSubtype
    extra = 0


class EventKindAdmin(admin.ModelAdmin):
    """Kinds of event: what each can do, who sees one by default, and what a new one is filled in with."""
    list_display = ('name', 'order', 'active', 'billable', 'needs_crew', 'default_visibility')
    inlines = [EventSubtypeInline]
    fieldsets = (
        (None, {'fields': ('name', 'order', 'active', 'purpose')}),
        ('What events of this kind can do', {'fields': (
            'billable', 'client_facing', 'needs_crew', 'checkin_allowed', 'needs_cc_report', 'times_required',
            'counts_for_activity', 'counts_in_stats')}),
        ('Filled in on a new one', {'fields': (
            'default_visibility', 'default_location', 'default_start', 'default_end', 'default_lnl_contact_position',
            'default_payer', 'default_lnl_own')}),
    )


class GroupAdmin(VersionAdmin):
    """Programs and groups, for repairs. The site's own pages copy a group's payer and place onto its events."""
    search_fields = ['name']


class CrewRoleAdmin(admin.ModelAdmin):
    """What someone can be on an event, and what each role asks for."""
    list_display = ('name', 'order', 'category', 'is_lead', 'requires_active', 'required_training', 'active')
    list_editable = ('order', 'active')


class LocationRoleAdmin(admin.ModelAdmin):
    """What a place can be to an event: main, rain, load-in and so on."""
    list_display = ('name', 'order', 'purpose')


class EventLocationInline(admin.TabularInline):
    model = models.EventLocation
    extra = 0


class ReadOnlyAdmin(admin.ModelAdmin):
    """For records to read, such as what a client answered."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class SurveyQuestionAdmin(admin.ModelAdmin):
    """The post-event survey's questions. One that has been answered keeps its wording and type."""
    list_display = ('text', 'type', 'area', 'active', 'order')
    list_editable = ('active', 'order')
    list_filter = ('active', 'area')

    def get_readonly_fields(self, request, obj=None):
        answered = obj is not None and (obj.old_field or obj.answers.exists())
        return ('text', 'type', 'choices') if answered else ()


class CalendarNoteAdmin(admin.ModelAdmin):
    """Academic days and other notes that only show on calendars."""
    list_display = ('title', 'start', 'end', 'audience')
    list_filter = ('audience',)
    date_hierarchy = 'start'
    actions = ['copy_to_next_year']

    @admin.action(description="Copy to next year (same weekday)")
    def copy_to_next_year(self, request, queryset):
        """52 weeks on, so a Monday stays a Monday. A note already there is not made twice."""
        made = 0
        for note in queryset:
            year = datetime.timedelta(weeks=52)
            _, created = models.CalendarNote.objects.get_or_create(
                title=note.title, start=note.start + year,
                defaults={'end': note.end + year, 'audience': note.audience})
            made += created
        messages.success(request, "Copied %d notes a year forward. Check their dates against WPI's calendar." % made)


class PricelistForm(forms.ModelForm):
    change_billed_events = forms.BooleanField(
        required=False, label="Change billed events too",
        help_text="Saves new prices on this list even though billed events use it.")

    def clean(self):
        cleaned = super().clean()
        if 'rental_fee_percentage' in self.changed_data and not cleaned.get(CHANGE_BILLED):
            refuse_changing_billed_events(self.instance)
        return cleaned


class PricelistAdmin(admin.ModelAdmin):
    """A price list with its prices for services, extras, fees and discounts on one page.

    Until prices are frozen on each event, changing a list changes the total of every event on it. So a list that
    billed events use warns when opened, offers "Save as new", and takes a tick to change anyway."""
    form = PricelistForm
    inlines = [ServicePriceInline, ExtraPriceInline, FeePriceInline, DiscountPriceInline]
    search_fields = ['name']
    save_as = True

    def get_fields(self, request, obj=None):
        fields = [name for name in super().get_fields(request, obj) if name != CHANGE_BILLED]
        return fields + [CHANGE_BILLED] if billed_events_using(obj) else fields

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if request.method == 'GET':
            count = billed_events_using(self.get_object(request, object_id))
            if count:
                messages.warning(request, USE_A_COPY % (count, '' if count == 1 else 's'))
        return super().change_view(request, object_id, form_url, extra_context)


class CategoryAdmin(admin.ModelAdmin):
    """Service categories: the order they are listed in, and which ones activation asks for."""
    list_display = ('name', 'order', 'required_for_activation', 'is_projection')
    list_editable = ('order', 'required_for_activation')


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
admin.site.register(models.Category, CategoryAdmin)
admin.site.register(models.Service)
admin.site.register(models.PostEventSurvey, ReadOnlyAdmin)
admin.site.register(models.SurveyResponse, ReadOnlyAdmin)
admin.site.register(models.SurveyQuestion, SurveyQuestionAdmin)
admin.site.register(models.OfficeHour)
admin.site.register(models.Pricelist, PricelistAdmin)
admin.site.register(models.Fee)
admin.site.register(models.Discount)
admin.site.register(models.EventKind, EventKindAdmin)
admin.site.register(models.Program, GroupAdmin)
admin.site.register(models.EventGroup, GroupAdmin)
admin.site.register(models.CrewRole, CrewRoleAdmin)
admin.site.register(models.LocationRole, LocationRoleAdmin)
admin.site.register(models.CalendarNote, CalendarNoteAdmin)
admin.site.register(models.Quote)
