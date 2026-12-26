"""Django admin for events, price lists, clients, locations and extras.

Events, programs, groups and clients use django-reversion's ``VersionAdmin``, so admin edits to them keep a history.
Day-to-day work happens in the site; the admin is for reference data (price lists, services, extras, locations) and
repairs.
"""
import datetime

from django.contrib import admin, messages
from django.db.models import Q
from polymorphic.admin import PolymorphicChildModelAdmin, PolymorphicParentModelAdmin

from finance.models import Billing
from helpers.admin import ReadOnlyAdmin, VersionAdmin, cannot_open
from . import models


def enable_show_in_wo_form(modeladmin, request, queryset):
    queryset.update(show_in_wo_form=True)


enable_show_in_wo_form.short_description = "Offer locations on the event forms"


def disable_show_in_wo_form(modeladmin, request, queryset):
    queryset.update(show_in_wo_form=False)


disable_show_in_wo_form.short_description = "Take locations off the event forms"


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

# Django offers an action to whoever can see the list unless it says what it takes
for action in (enable_show_in_wo_form, disable_show_in_wo_form, enable_setup_only, disable_setup_only, client_archive,
               client_unarchive):
    action.allowed_permissions = ('change',)


class Rows(admin.TabularInline):
    """Rows under an event or a price list. What a row's ``menus`` offer is read once for the page, not once a row, and
    what a row is ``named_after`` (the fields its ``__str__`` reads) comes with the rows. Each row
    asked the database several times, so an event with a long crew took seconds to open."""
    menus = ()
    named_after = ()

    def get_queryset(self, request):
        # Only when it names something: with no names, select_related brings every row's event, kind, place and people
        rows = super().get_queryset(request)
        return rows.select_related(*self.named_after) if self.named_after else rows

    def _read_once(self, db_field, request, field):
        if db_field.name in self.menus:
            read = request.__dict__.setdefault('_menus_read', {})  # Django builds these fields several times a page
            if db_field not in read:
                read[db_field] = list(field.choices)
            field.choices = read[db_field]
        return field

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        return self._read_once(db_field, request, super().formfield_for_foreignkey(db_field, request, **kwargs))

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        return self._read_once(db_field, request, super().formfield_for_manytomany(db_field, request, **kwargs))


class EventBillingInline(Rows):
    """An event's bills, to read only: they are changed on the site's bill pages, which make finance's checks."""
    model = Billing
    extra = 0
    can_delete = False
    named_after = ('event',)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class PositionInline(Rows):
    model = models.Position
    raw_id_fields = ['person']
    fields = ('tier', 'person', 'role', 'call_time')
    extra = 0
    named_after = ('person',)


class EventAttachmentInline(Rows):
    model = models.EventAttachment
    verbose_name, verbose_name_plural = 'file', 'files'
    menus = ('for_service',)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('for_service')


class EventHoursInline(Rows):
    model = models.Hours
    raw_id_fields = ['user']
    menus = ('category', 'service')
    named_after = ('event', 'user')


#: Shown on an event's fees and discounts, and set only by ``events/pricing.py``.
FROZEN_PERCENT = ['frozen_percent']


class ServiceInstanceInline(Rows):
    model = models.ServiceInstance
    menus = ('service',)
    named_after = ('service', 'event')


class EventFeeInline(Rows):
    model = models.EventFee
    extra = 0
    readonly_fields = FROZEN_PERCENT
    menus = ('fee',)
    named_after = ('fee', 'event')


class EventDiscountInline(Rows):
    model = models.EventDiscount
    extra = 0
    readonly_fields = FROZEN_PERCENT
    menus = ('discount',)
    named_after = ('discount', 'event')


class ServicePriceInline(Rows):
    """Prices on a price list, as the three after it are. Each line is named after the list and what it prices."""
    model = models.ServicePrice
    menus = ('service',)
    named_after = ('pricelist', 'service')


class ExtraPriceInline(Rows):
    model = models.ExtraPrice
    menus = ('extra',)
    named_after = ('pricelist', 'extra')


class FeePriceInline(Rows):
    model = models.FeePrice
    menus = ('fee',)
    named_after = ('pricelist', 'fee')


class DiscountPriceInline(Rows):
    model = models.DiscountPrice
    menus = ('discount',)
    named_after = ('pricelist', 'discount')


class EventOccurrenceInline(Rows):
    model = models.EventOccurrence
    menus = ('location',)
    named_after = ('event',)


#: Shown, never edited: the status changes on the event's own page, which checks the move and logs it.
STATUS_FIELDS = ['state']
#: Asked for by number, with a look-up beside the box: a menu of every account in each made the page slow.
PEOPLE = ['submitted_by', 'contact', 'lnl_contact']


class StatusChangeInline(Rows):
    """The status log, to read."""
    model = models.StatusChange
    extra = 0
    can_delete = False
    named_after = ('event', 'by')

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class VisibilityByHand:
    """A visibility picked in the admin stays when the event is confirmed, as one picked on the event form does."""

    def save_model(self, request, obj, form, change):
        if 'visibility' in form.changed_data:
            obj.visibility_by_hand = True
        super().save_model(request, obj, form, change)


class SeesAllOfAnEvent:
    """An event's admin pages show all of it: a hidden event, its internal notes and who pays. So do the pages of rows
    that name their event. They open only for someone who may see all of that on the site, as well as holding the
    admin's own permission."""
    SEES_ALL = ('events.view_hidden_event', 'events.event_view_sensitive', 'events.view_event_billing')

    def has_add_permission(self, request):
        return request.user.has_perms(self.SEES_ALL) and super().has_add_permission(request)

    def has_view_permission(self, request, obj=None):
        return request.user.has_perms(self.SEES_ALL) and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return request.user.has_perms(self.SEES_ALL) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return request.user.has_perms(self.SEES_ALL) and super().has_delete_permission(request, obj)


class EventVersionAdmin(VersionAdmin):
    """An event's history is to read. A version holds none of its crew, services or log, so only a deleted event is put
    back, and the page says what doesn't come with it."""
    goes_back_with = ('extrainstance_set', 'arbitraryfees')

    def go_back(self, request, version):
        if models.BaseEvent.objects.filter(pk=version.object_id).exists():
            raise cannot_open("An older version of an event doesn't hold its crew, services or log. "
                              "Make the change by hand.")
        super().go_back(request, version)
        messages.warning(request, "Only the event's details, clients, extras and one-off charges come back. "
                                  "Its crew, services, bills, files and log don't.")


class EventAdmin(SeesAllOfAnEvent, VisibilityByHand, PolymorphicChildModelAdmin, EventVersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [PositionInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline, StatusChangeInline]
    filter_horizontal = ('org',)
    search_fields = ['event_name']
    readonly_fields = ['submitted_on', *STATUS_FIELDS]
    raw_id_fields = [*PEOPLE, 'crew', 'crew_chief']


class Event2019Admin(SeesAllOfAnEvent, VisibilityByHand, PolymorphicChildModelAdmin, EventVersionAdmin):
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    inlines = [ServiceInstanceInline, EventFeeInline, EventDiscountInline, PositionInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline, StatusChangeInline]
    filter_horizontal = ('org',)
    search_fields = ['event_name']
    readonly_fields = ['submitted_on', *STATUS_FIELDS]
    raw_id_fields = [*PEOPLE, 'workday_entered_by']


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
                ('placeholder', 'A placeholder, by name'), ('mixed', 'A film, by its projection service')]

    def queryset(self, request, queryset):
        ordinary = queryset.filter(kind__purpose=models.EventKind.Purpose.DEFAULT)
        if self.value() in self.WORDS:
            named = Q()
            for word in self.WORDS[self.value()]:
                named |= Q(event_name__icontains=word)
            return ordinary.filter(named)
        if self.value() == 'mixed':
            # Only films are projection, so an Event that books a projection service may be a film, or an Event on
            # purpose (a film on the quad); an officer decides (docs/plans/projection-by-kind.md).
            return ordinary.filter(pk__in=models.BaseEvent.objects.filter(models.BOOKS_PROJECTION).values('pk'))
        return queryset


def change_kind(kind):
    """An admin action that gives the chosen events a kind (``BaseEvent.follow_kind`` says who can see them then)."""
    def action(modeladmin, request, queryset):
        for event in queryset:
            was, event.kind, event.subtype = event.kind, kind, None
            event.follow_kind(was)
            event.save()
        messages.success(request, "%d events are now %s." % (len(queryset), kind))
    action.short_description = "Change kind to %s" % kind
    action.__name__ = 'change_kind_%d' % kind.pk
    return action


class BaseEventAdmin(SeesAllOfAnEvent, EventVersionAdmin, PolymorphicParentModelAdmin):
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


class KeepsLastMixin:
    """Refuses to delete the last row the site can't do without: one of those ``needed`` picks out, called
    ``needed_name``. Deleting it is refused where Django refuses a row still in use, on the row's own page and when
    several are ticked."""
    needed = {}
    needed_name = ''

    def get_deleted_objects(self, objs, request):
        deleted, counts, lacking, protected = super().get_deleted_objects(objs, request)
        rows = self.model.objects.filter(**self.needed)
        going = rows.filter(pk__in=[row.pk for row in objs])
        if going and not rows.exclude(pk__in=going).exists():
            protected = [*protected, "%s: the site needs %s" % (', '.join(map(str, going)), self.needed_name)]
        return deleted, counts, lacking, protected


class EventKindAdmin(KeepsLastMixin, admin.ModelAdmin):
    """Kinds of event: what each can do, who sees one by default, and what a new one is filled in with."""
    needed, needed_name = {'client_facing': True}, 'one kind that is client facing'
    list_display = ('name', 'order', 'active', 'billable', 'needs_crew', 'default_visibility')
    inlines = [EventSubtypeInline]
    fieldsets = (
        (None, {'fields': ('name', 'order', 'active', 'purpose'),
                'description': "Each purpose belongs to one kind. Choosing one here takes it from the kind that had it."}),
        ('What events of this kind can do', {'fields': (
            'billable', 'client_facing', 'needs_crew', 'checkin_allowed', 'needs_cc_report', 'times_required',
            'counts_for_activity', 'counts_in_stats', 'priced_by_gear')}),
        ('On quotes and bills', {'fields': ('quote_terms',)}),
        ('Filled in on a new one', {'fields': (
            'default_visibility', 'default_location', 'default_start', 'default_end', 'default_lnl_contact_position',
            'default_payer', 'default_lnl_own')}),
    )


class GroupAdmin(VersionAdmin):
    """Programs and groups, for repairs. The site's own pages copy a group's payer and place onto its events."""
    search_fields = ['name']


class LocationRoleAdmin(KeepsLastMixin, admin.ModelAdmin):
    """What a place can be to an event: main, rain, load-in and so on."""
    needed, needed_name = {'purpose': models.LocationRole.Purpose.MAIN}, 'one role for where the event happens'
    list_display = ('name', 'order', 'purpose')


class SurveyAnswersAdmin(SeesAllOfAnEvent, ReadOnlyAdmin):
    """What clients answered on the survey: read here, never added, changed or deleted."""
    list_select_related = ('event', 'person')  # a row is named after both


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

    @admin.action(description="Copy to next year (same weekday)", permissions=['add'])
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


class ReportPromptAdmin(admin.ModelAdmin):
    """The suggestions listed above the crew chief report box, in order. Changes show at once on the page every report
    is written on."""
    list_display = ('text', 'order')
    list_editable = ('order',)


class OfficeHourAdmin(admin.ModelAdmin):
    """Every officer's office hours, by term. Officers set their own on the Office hours page."""
    list_display = ('officer', 'term', 'day', 'hour_start', 'hour_end', 'location')
    list_filter = ('term',)
    list_select_related = ('officer', 'term', 'location')
    search_fields = ('officer__first_name', 'officer__last_name', 'officer__username')
    raw_id_fields = ('officer',)


class TermAdmin(admin.ModelAdmin):
    """WPI's terms, typed in once a year from its academic calendar. Which term each day counts in, breaks included, is
    worked out from these (``events/terms.py``)."""
    list_display = ('code', 'term', 'year', 'classes_start', 'classes_end', 'counts_from')
    list_filter = ('year', 'term')
    ordering = ('-classes_start',)


class PricelistAdmin(admin.ModelAdmin):
    """A price list with its prices for services, extras, fees and discounts on one page. A change reaches the events on
    the list whose prices aren't frozen yet: ones not quoted or billed."""
    inlines = [ServicePriceInline, ExtraPriceInline, FeePriceInline, DiscountPriceInline]
    search_fields = ['name']
    save_as = True


class ServicePromptInline(admin.TabularInline):
    model = models.ServicePrompt
    extra = 1


class ServiceAdmin(admin.ModelAdmin):
    """A service, what it includes in words for clients, and what to ask whoever books it."""
    list_display = ('longname', 'category', 'base_cost', 'enabled_event2019')
    list_filter = ('category', 'enabled_event2019')
    search_fields = ['longname']
    inlines = [ServicePromptInline]


class CategoryAdmin(admin.ModelAdmin):
    """Service categories: the order they are listed in, and which ones activation asks for."""
    list_display = ('name', 'order', 'required_for_activation', 'is_projection')
    list_editable = ('order', 'required_for_activation')


class ClientCategoryAdmin(admin.ModelAdmin):
    """What sort of client one is. Code reads the boxes, never the name."""
    list_display = ('name', 'order', 'counts_as', 'expects_sga_funding')
    list_editable = ('order', 'counts_as', 'expects_sga_funding')


class OrgAdmin(VersionAdmin):
    list_display = ('name', 'shortname', 'category', 'exec_email', 'user_in_charge', 'archived')
    list_filter = ('category', 'archived')
    # Sorting clients after the deploy: a page of categories set at once, then Save, and Archive as an action.
    list_editable = ('category',)
    list_select_related = ('category', 'user_in_charge')
    filter_horizontal = ('associated_orgs',)
    raw_id_fields = ('user_in_charge', 'associated_users')  # by number, as an event's people are
    search_fields = ['name', 'shortname', 'email', 'exec_email', 'worktag']
    actions = [client_archive, client_unarchive]

    def get_changelist_formset(self, request, **kwargs):
        """The categories are read once for the list, not once a client."""
        formset = super().get_changelist_formset(request, **kwargs)
        category = formset.form.base_fields['category']
        category.choices = list(category.choices)
        return formset


class OTAdmin(admin.ModelAdmin):
    list_display = (
        'org', 'initiator', 'old_user_in_charge', 'new_user_in_charge', 'created', 'expiry',
        'completed_on', 'completed', 'is_expired', 'uuid')
    raw_id_fields = ('initiator', 'new_user_in_charge', 'old_user_in_charge')  # by number, as an event's people are


class LocAdmin(admin.ModelAdmin):
    list_filter = ('show_in_wo_form', 'building', 'setup_only', 'holds_equipment')
    actions = [enable_show_in_wo_form, disable_show_in_wo_form, enable_setup_only, disable_setup_only]


class ExtraAdmin(admin.ModelAdmin):
    list_display = ('name', 'cost', 'category', 'disappear', 'checkbox')
    list_filter = ('category', 'disappear', 'checkbox')



def by_number(*names):
    """Admin options for rows on an event that ask for these by number, with a look-up beside the box: a menu of every
    event there is takes the page minutes. The list names its rows after them, so they are loaded with it."""
    return type('ByNumberAdmin', (SeesAllOfAnEvent, admin.ModelAdmin),
                {'raw_id_fields': names, 'list_select_related': names})


class ReportAdmin(by_number('event', 'group', 'crew_chief')):
    """Crew chief reports. A draft is its author's alone until it is handed in, here as on the site."""

    def get_queryset(self, request):
        reports = super().get_queryset(request)
        return reports if request.user.is_superuser else reports.exclude(Q(draft=True) & ~Q(crew_chief=request.user))


class ExtraInstanceAdmin(SeesAllOfAnEvent, admin.ModelAdmin):
    """An extra on an event. The list shows its price, which only the event itself can tell: loaded by a join, a 2019
    event would come without its price list."""
    raw_id_fields = ('event',)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('extra').prefetch_related('event')


admin.site.register(models.Hours, by_number('event', 'user'))
admin.site.register(models.Building)
admin.site.register(models.Location, LocAdmin)
admin.site.register(models.Event, EventAdmin)
admin.site.register(models.Event2019, Event2019Admin)
admin.site.register(models.BaseEvent, BaseEventAdmin)
admin.site.register(models.CCReport, ReportAdmin)
admin.site.register(models.ReportPrompt, ReportPromptAdmin)
admin.site.register(models.ClientCategory, ClientCategoryAdmin)
admin.site.register(models.Organization, OrgAdmin)
admin.site.register(models.OrganizationTransfer, OTAdmin)
admin.site.register(models.Extra, ExtraAdmin)
admin.site.register(models.ExtraInstance, ExtraInstanceAdmin)
admin.site.register(models.Lighting)
admin.site.register(models.Sound)
admin.site.register(models.Projection)
admin.site.register(models.Category, CategoryAdmin)
admin.site.register(models.Service, ServiceAdmin)
admin.site.register(models.PostEventSurvey, SurveyAnswersAdmin)
admin.site.register(models.SurveyResponse, SurveyAnswersAdmin)
admin.site.register(models.SurveyQuestion, SurveyQuestionAdmin)
admin.site.register(models.OfficeHour, OfficeHourAdmin)
admin.site.register(models.Pricelist, PricelistAdmin)
admin.site.register(models.Fee)
admin.site.register(models.Discount)
admin.site.register(models.EventKind, EventKindAdmin)
admin.site.register(models.Program, GroupAdmin)
admin.site.register(models.EventGroup, GroupAdmin)
admin.site.register(models.LocationRole, LocationRoleAdmin)
admin.site.register(models.CalendarNote, CalendarNoteAdmin)
admin.site.register(models.Term, TermAdmin)
admin.site.register(models.Quote, by_number('event'))
