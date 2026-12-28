"""Django admin for events, price lists, clients, locations and extras.

Events, programs, groups and clients use django-reversion's ``VersionAdmin``, so admin edits to them keep a history.
Day-to-day work happens in the site; the admin is for reference data (price lists, services, extras, locations) and
repairs.
"""
import datetime
import re

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import AutocompleteSelect
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Max, Min, OuterRef, Q, Subquery, TextField
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from polymorphic.admin import PolymorphicChildModelAdmin, PolymorphicParentModelAdmin

from finance.models import Billing
from helpers.admin import (KEPT_FILES, CopiesMixin, KeepsMixin, KeepsPurposeMixin, OldRecordAdmin, OneRowMixin, PicksMixin, ReadOnlyAdmin,
                           VersionAdmin, cannot_open, flag_action, last_of, titled)
from . import models, term_import
from .groups import KEPT_BY
from .fields import WorkdayFundField, keep_fund
from .making import default_pricelist, prepare, settle


class Rows(PicksMixin, admin.TabularInline):
    """Rows under an event or a price list. What a row's ``menus`` offer is read once for the page, not once a row, and
    what a row is ``named_after`` (the fields its ``__str__`` reads) comes with the rows. Each row
    asked the database several times, so an event with a long crew took seconds to open."""
    extra = 0
    menus = ()
    named_after = ()
    formfield_overrides = {TextField: {'widget': forms.Textarea(attrs={'rows': 2, 'cols': 30})}}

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


def bill_page(bill):
    """Where an event's bills are changed: the Billing tab of the event's page."""
    return reverse('events:detail', args=[bill.event_id]) + '#billing'


def crew_page(row):
    """Where an event's crew is changed: the Crew tab of the event's page."""
    return reverse('events:detail', args=[row.event_id]) + '#crew'


class ReadRows(Rows):
    """Rows that are only shown, because the site's own pages change them."""
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class EventBillingInline(ReadRows):
    """An event's bills: the site's bill pages make finance's checks."""
    model = Billing
    named_after = ('event',)
    view_on_site = staticmethod(bill_page)


class PositionInline(ReadRows):
    """An event's crew: its crew page gives each person a department and says who may be a chief."""
    model = models.Position
    verbose_name_plural = 'crew'
    fields = ('tier', 'person', 'departments', 'role', 'call_time')
    readonly_fields = ('departments',)
    named_after = ('person',)
    view_on_site = staticmethod(crew_page)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('areas__category')


class EventAttachmentInline(Rows):
    model = models.EventAttachment
    verbose_name, verbose_name_plural = 'file', 'files'
    fields = ('attachment', 'link', 'note', 'for_service')
    menus = ('for_service',)
    formfield_overrides = {**Rows.formfield_overrides, **KEPT_FILES}

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('for_service')


class RowPicker(AutocompleteSelect):
    """A picker in a table of rows. Django's asks the database for each row's own choice, which came with the row."""
    row = None

    def optgroups(self, name, value, attr=None):
        if self.row is None or value != [str(getattr(self.row, self.field.attname))]:
            return super().optgroups(name, value, attr)
        blank = [] if self.is_required else [self.create_option(name, '', '', False, 0)]
        return [(None, [*blank, self.create_option(name, value[0], str(getattr(self.row, self.field.name)), True, 1)], 0)]


class HourRows(forms.BaseInlineFormSet):
    """Gives each row's picker the row it is in (``RowPicker``)."""

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if 'user' in form.fields:
            form.fields['user'].widget.row = form.instance


class EventHoursInline(Rows):
    model = models.Hours
    formset = HourRows
    classes = ('untitled',)
    autocomplete_fields = raw_id_fields = ('user',)
    menus = ('category', 'service')
    named_after = ('event', 'user')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name in self.get_autocomplete_fields(request):
            kwargs['widget'] = RowPicker(db_field, self.admin_site, using=kwargs.get('using'))
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


#: Shown on an event's fees and discounts, and set only by ``events/pricing.py``.
FROZEN_PERCENT = ['frozen_percent']


class ServiceInstanceInline(Rows):
    model = models.ServiceInstance
    verbose_name, verbose_name_plural = 'service', 'services'
    classes = ('untitled',)
    menus = ('service',)
    named_after = ('service', 'event')


class EventFeeInline(Rows):
    model = models.EventFee
    verbose_name, verbose_name_plural = 'fee', 'fees'
    classes = ('untitled',)
    readonly_fields = FROZEN_PERCENT
    menus = ('fee',)
    named_after = ('fee', 'event')


class EventDiscountInline(Rows):
    model = models.EventDiscount
    verbose_name, verbose_name_plural = 'discount', 'discounts'
    classes = ('untitled',)
    readonly_fields = FROZEN_PERCENT
    menus = ('discount',)
    named_after = ('discount', 'event')


class InWords(forms.Widget):
    """A choice that is made, as words."""

    def __init__(self, words):
        super().__init__()
        self.words = words

    def render(self, name, value, attrs=None, renderer=None):
        return format_html('<input type="hidden" name="{}" value="{}">{}', name, value, self.words)


class PriceForm(forms.ModelForm):
    """One price. What it is of can't be changed once it is there: a menu in each row made the page slow, and a slip
    easy."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field, forms.ModelChoiceField):
                if self.initial.get(name) and not self.instance.pk:  # a copied list's row
                    setattr(self.instance, name, self.initial[name])
                if getattr(self.instance, name + '_id', None):
                    field.widget = InWords(getattr(self.instance, name))


class PriceFormSet(forms.BaseInlineFormSet):
    """Prices. One that events still go by can't be deleted: they would change to the price with no list, often nothing,
    without a word. ``booked`` says where such a thing is on an event."""
    booked = None

    def clean(self):
        super().clean()
        rows, thing, frozen, event = self.booked
        for form in self.initial_forms:
            price = form.instance
            if self._should_delete_form(form) and rows.objects.filter(**{
                    thing: getattr(price, thing), frozen: None, event + '__pricelist': price.pricelist_id}).exists():
                raise forms.ValidationError("%s is on events that go by its price on %s. Change the price, or leave it off "
                                            "the next list." % (getattr(price, thing), price.pricelist))


def prices_of(rows, thing, frozen, event):
    return type('PriceFormSet', (PriceFormSet,), {'booked': (rows, thing, frozen, event)})


class PriceRows(Rows):
    """Prices, on a price list's page or on the page of what they are for. ``thing`` is what they price. Their title is
    left out (``untitled``, in ``css/admin.css``): it only says both again."""
    form = PriceForm
    classes = ('untitled',)
    thing = price = None
    unit = '$%.2f'


class ServicePriceInline(PriceRows):
    model = models.ServicePrice
    formset = prices_of(models.ServiceInstance, 'service', 'frozen_unit_price', 'event__event2019')
    menus = ('service',)
    thing, price = 'service', 'cost'
    fields = ('category', 'service', 'cost')
    readonly_fields = ('category',)
    named_after = ('pricelist', 'service__category')
    ordering = ('service__category__order', 'service__category__name', 'service__longname')

    def category(self, row):
        return getattr(row, self.thing).category


class ExtraPriceInline(ServicePriceInline):
    model = models.ExtraPrice
    formset = prices_of(models.ExtraInstance, 'extra', 'frozen_unit_price', 'event__event2019')
    menus = ('extra',)
    thing = 'extra'
    fields = ('category', 'extra', 'cost')
    named_after = ('pricelist', 'extra__category')
    ordering = ('extra__category__order', 'extra__category__name', 'extra__name')


class FeePriceInline(PriceRows):
    model = models.FeePrice
    formset = prices_of(models.EventFee, 'fee', 'frozen_percent', 'event')
    menus = ('fee',)
    thing, price, unit = 'fee', 'percent', '%g%%'
    named_after = ('pricelist', 'fee')
    ordering = ('fee__name',)


class DiscountPriceInline(PriceRows):
    model = models.DiscountPrice
    formset = prices_of(models.EventDiscount, 'discount', 'frozen_percent', 'event')
    menus = ('discount',)
    thing, price, unit = 'discount', 'percent', '%g%%'
    named_after = ('pricelist', 'discount')
    ordering = ('discount__name',)


def on_each_list(rows):
    """The same prices seen from what they are for: a row for each price list, the newest first. A new service starts
    with a row for the list new events use, so its price is typed with it."""
    class OnEachList(rows):
        verbose_name, verbose_name_plural = 'price', 'price on each list'
        menus = ('pricelist',)
        fields = ('pricelist', rows.price)
        readonly_fields = ()
        named_after = ('pricelist', rows.thing)
        ordering = ('-pricelist',)

        def get_extra(self, request, obj=None, **kwargs):
            return 0 if obj else 1

        def formfield_for_foreignkey(self, db_field, request, **kwargs):
            field = super().formfield_for_foreignkey(db_field, request, **kwargs)
            field.initial, field.label = default_pricelist(), "Price list"
            return field
    return OnEachList


class EventOccurrenceInline(Rows):
    model = models.EventOccurrence
    verbose_name, verbose_name_plural = 'occurrence', 'occurrences, such as setup'
    menus = ('location',)
    named_after = ('event',)


class StatusChangeInline(ReadRows):
    """The status log."""
    model = models.StatusChange
    named_after = ('event', 'by')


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


class EventVersionAdmin(KeepsMixin, VersionAdmin):
    """An event's history is to read. A version holds none of its crew, services or log, so only a deleted event is put
    back, and the page says what doesn't come with it. One that somebody worked on, or that has a quote or a bill, can't be
    deleted, since those would go with it."""
    instead = "Cancel it on its own page instead."
    kept_by = {
        'positions': "crew", 'signups': "stagehands", 'hours': "hours", 'ccreport': "a crew chief report",
        'documents': "a quote or another document", 'quotes': "an old quote", 'billings': "a bill",
        'multibillings': "a multi-bill",
    }
    goes_back_with = ('extrainstance_set', 'arbitraryfees')
    copies = False  # the event's own page copies it

    def go_back(self, request, version):
        if models.BaseEvent.objects.filter(pk=version.object_id).exists():
            raise cannot_open("An older version of an event doesn't hold its crew, services or log. "
                              "Make the change by hand.")
        super().go_back(request, version)
        messages.warning(request, "Only the event's details, clients, extras and one-off charges come back. "
                                  "Its crew, services, bills, files and log don't.")


class EventForm(forms.ModelForm):
    """Either event's page, with plain names on its boxes."""

    class Meta:
        labels = {
            'event_name': "Name", 'subtype': "Sub-type", 'org': "Clients", 'lnl_contact': "LNL contact",
            'datetime_start': "Starts", 'datetime_end': "Ends", 'pricelist': "Price list",
            'is_sga_funded': "SGA-funded", 'workday_form_comments': "Client's comments for Workday",
            'reference_code': "Reference code", 'event_id': "Event ID", 'submitted_by': "Entered by",
            'cancelled_reason': "Why it was canceled", 'uses_new_discounts': "Discounts from its price list",
            'lighting_reqs': "Lighting details", 'sound_reqs': "Sound details", 'proj_reqs': "Projection details",
            'otherservices': "Other services", 'otherservice_reqs': "Other details", 'ccs_needed': "Crew chiefs needed",
            'datetime_setup_start': "Setup starts", 'crew_chief': "Crew chiefs",
        }


class AnyEventAdmin(PicksMixin, SeesAllOfAnEvent, VisibilityByHand, PolymorphicChildModelAdmin, EventVersionAdmin):
    """What the pages of a 2019 and a 2012 event share. The status is shown and never edited: it changes on the event's
    own page, which checks the move and logs it."""
    form = EventForm
    # django-polymorphic's child admin picks its own history templates, ending in Django's,
    # which cannot read the versions django-reversion lists (on Django 5.1+ it crashes).
    object_history_template = "reversion/object_history.html"
    save_on_top = True
    search_fields = ['event_name']
    readonly_fields = ('submitted_on', 'submitted_ip', 'state')
    autocomplete_fields = ('org', 'billing_org', 'contact', 'lnl_contact', 'location', 'group', 'program', 'submitted_by')
    raw_id_fields = ('contact', 'lnl_contact', 'submitted_by')

    WHAT = (None, {'fields': ('event_name', ('kind', 'subtype'), 'state', 'org', 'billing_org', ('contact', 'lnl_contact'))})
    WHEN = ('When and where', {'fields': (
        'location', ('datetime_start', 'datetime_end'), 'time_unknown', 'datetime_setup_complete', 'description')})
    WHO = ('Who sees it, and notes', {'fields': ('visibility', 'internal_notes')})
    PART_OF = ('Program and group', {'fields': (('program', 'group'),)})
    RECORD = ('How it came in', {'classes': ('collapse',), 'fields': (
        'submitted_by', 'submitted_on', 'submitted_ip', 'cancelled_reason')})


class EventAdmin(AnyEventAdmin):
    """An event from 2012, which can be put right and never made."""
    inlines = [PositionInline, EventHoursInline, EventAttachmentInline, EventBillingInline, EventOccurrenceInline,
               StatusChangeInline]
    autocomplete_fields = (*AnyEventAdmin.autocomplete_fields, 'setup_location', 'crew', 'crew_chief')
    raw_id_fields = (*AnyEventAdmin.raw_id_fields, 'crew', 'crew_chief')
    filter_horizontal = ('otherservices',)
    fieldsets = (
        AnyEventAdmin.WHAT, AnyEventAdmin.WHEN,
        ('Setup', {'fields': (('setup_location', 'datetime_setup_start'),)}),
        ('Services', {'fields': (
            'lighting', 'lighting_reqs', 'sound', 'sound_reqs', 'projection', 'proj_reqs', 'otherservices',
            'otherservice_reqs')}),
        ('Crew', {'fields': ('ccs_needed', 'crew_chief', 'crew')}),
        ('Billing', {'fields': ('lnl_own', 'billed_in_bulk', 'payment_amount')}),
        AnyEventAdmin.WHO, AnyEventAdmin.PART_OF, AnyEventAdmin.RECORD)

    kept_by = {**AnyEventAdmin.kept_by, 'crew': "crew", 'crew_chief': "crew chiefs"}

    def add_view(self, request, form_url='', extra_context=None):
        raise PermissionDenied


class PaysFrom(forms.ModelForm):
    """An event's or a client's page, with the Workday funds as a menu (``finance.WorkdayFund``)."""
    workday_fund = WorkdayFundField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_fund(self)


class Event2019Form(PaysFrom, EventForm):
    """A current event's page."""


class Event2019Admin(AnyEventAdmin):
    """A current event. One added here starts as one added on the site does (``events/making.py``)."""
    form = Event2019Form
    inlines = [ServiceInstanceInline, EventFeeInline, EventDiscountInline, PositionInline, EventHoursInline,
               EventAttachmentInline, EventBillingInline, EventOccurrenceInline, StatusChangeInline]
    readonly_fields = (*AnyEventAdmin.readonly_fields, 'prices_frozen_on')
    autocomplete_fields = (*AnyEventAdmin.autocomplete_fields, 'workday_entered_by')
    raw_id_fields = (*AnyEventAdmin.raw_id_fields, 'workday_entered_by')
    fieldsets = (
        AnyEventAdmin.WHAT, AnyEventAdmin.WHEN,
        ('Prices and billing', {'fields': (
            ('pricelist', 'prices_frozen_on'), 'is_sga_funded', 'lnl_own', 'billed_in_bulk')}),
        ('Workday', {'fields': (('workday_fund', 'worktag'), 'workday_form_comments',
                                'entered_into_workday', 'workday_entered_by')}),
        AnyEventAdmin.WHO, AnyEventAdmin.PART_OF,
        ("Client's survey", {'fields': ('send_survey', 'survey_sent')}),
        ('25Live', {'fields': (('reference_code', 'event_id'),)}),
        AnyEventAdmin.RECORD)

    def get_fieldsets(self, request, obj=None):
        """A new one has no record yet: who enters it and from where is filled in."""
        return super().get_fieldsets(request, obj) if obj else self.fieldsets[:-1]

    def save_model(self, request, obj, form, change):
        if not change:
            prepare(obj, request.user, request.META.get('REMOTE_ADDR'))
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if not change:
            settle(form.instance, request.user, group=form.instance.group)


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
            modeladmin.log_change(request, event, action.short_description)
        messages.success(request, "%d event%s now %s." % (len(queryset), " is" if len(queryset) == 1 else "s are", kind))
    action.short_description = "Change kind to %s" % kind
    action.__name__ = 'change_kind_%d' % kind.pk
    return action


class BaseEventAdmin(SeesAllOfAnEvent, EventVersionAdmin, PolymorphicParentModelAdmin):
    """The admin's event list. Opening an event shows the admin for its own model, 2012 or 2019."""
    child_models = models.Event, models.Event2019
    kept_by = {**EventVersionAdmin.kept_by, 'event__crew': "crew", 'event__crew_chief': "crew chiefs"}  # a 2012 event's
    list_display = ('name', 'starts', 'state', 'clients', 'where', 'kind', 'visibility')
    # shortcut: no jump by year (``date_hierarchy``): on a MySQL without its time zone tables it finds nothing
    list_filter = (('datetime_start', titled('start')), 'state', 'kind', LooksLikeAnotherKind, 'visibility')
    list_select_related = ('kind', 'location')
    search_fields = ['event_name', 'org__name', 'location__name']
    search_help_text = "By name, client or location."

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('org')

    @admin.display(description='Name', ordering='event_name')
    def name(self, event):
        return event.event_name

    @admin.display(description='Starts', ordering='datetime_start')
    def starts(self, event):
        return event.datetime_start

    @admin.display(description='Location', ordering='location__name')
    def where(self, event):
        return str(event.location)  # as words it wraps, and a link's text wouldn't

    @admin.display(description='Clients')
    def clients(self, event):
        return ', '.join(org.name for org in event.org.all())

    def name_in_pickers(self, event):
        return '%s, %s' % (event, date_format(timezone.localtime(event.datetime_start), 'N j, Y'))

    def get_child_type_choices(self, request, action):
        """Only a current event is added."""
        old = models.Event._meta.verbose_name
        return [choice for choice in super().get_child_type_choices(request, action) if action != 'add' or choice[1] != old]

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


class EventKindAdmin(KeepsPurposeMixin, VersionAdmin):
    """Kinds of event: what each can do, who sees one by default, and what a new one is filled in with."""
    instead = "Give its purpose to another kind first, or untick Active to stop offering it."
    list_display = ('name', 'order', 'active', 'billable', 'needs_crew', 'default_visibility')
    list_editable = ('order', 'active')
    list_filter = ('active',)
    inlines = [EventSubtypeInline]
    goes_back_with = ('subtypes',)
    fieldsets = (
        (None, {'fields': ('name', 'order', 'active', 'purpose'),
                'description': "Each purpose belongs to one kind. Choosing one here takes it from the kind that had it."}),
        ('What events of this kind can do', {'fields': (
            'billable', 'client_facing', 'needs_crew', 'checkin_allowed', 'needs_cc_report', 'times_required',
            'counts_for_activity', 'counts_in_stats', 'priced_by_gear', 'subtype_required')}),
        ('On quotes and bills', {'fields': ('quote_terms',)}),
        ('Filled in on a new one', {'fields': (
            'default_visibility', 'default_location', 'default_start', 'default_end', 'default_lnl_contact_position',
            'default_payer', 'default_lnl_own')}),
    )

    def kept(self, rows):
        return [*super().kept(rows), *('%s: the site needs one kind that is client facing' % kind
                                       for kind in last_of(rows, client_facing=True))]


class EventRulesAdmin(OneRowMixin, VersionAdmin):
    """The one row of event rules (``EventRules`` says what each is for)."""
    fieldsets = (
        ('After an event', {'fields': ('survey_send_days', 'survey_open_days', 'report_reminder_days', 'check_in_hours')}),
        ('Before an event', {'fields': ('missing_payer_days', 'missing_chief_days')}),
        ('Crew calendar invites', {'fields': ('invite_merge_hours', 'invite_long_hours')}),
        ('Quotes and estimates', {'fields': ('quote_days', 'quote_note', 'group_quote_note')}),
    )


class GroupAdmin(PicksMixin, VersionAdmin):
    """Programs and groups, for repairs. The site's own pages copy a group's payer and place onto its events."""
    search_fields = ['name']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(Count('events', distinct=True))

    @admin.display(description='Events', ordering='events__count')
    def event_count(self, row):
        return row.events__count


class ProgramAdmin(GroupAdmin):
    list_display = ('name', 'lnl_contact', 'default_payer', 'event_count', 'created_on')
    list_select_related = ('lnl_contact', 'default_payer')
    autocomplete_fields = ('lnl_contact', 'default_payer')
    raw_id_fields = ('lnl_contact',)


class EventGroupAdmin(KeepsMixin, GroupAdmin):
    instead = "Take its events out of it and leave it."
    kept_by = dict(KEPT_BY)  # the group page's Delete refuses the same
    list_display = ('name', 'program', 'payer', 'location', 'lnl_own', 'event_count', 'created_on')
    list_filter = ('lnl_own', 'program')
    list_select_related = ('program', 'payer', 'location')
    autocomplete_fields = ('program', 'payer', 'location')


class LocationRoleAdmin(KeepsMixin, VersionAdmin):
    """What a location can be to an event: main, rain, load-in and so on."""
    list_display = ('name', 'order', 'purpose')
    list_editable = ('order',)
    instead = "Give its purpose to another role first."

    def kept(self, rows):
        return ['%s: the site needs one role for "%s"' % (role, label)
                for purpose, label in models.LocationRole.Purpose.choices for role in last_of(rows, purpose=purpose)]


class SurveyAnswersAdmin(SeesAllOfAnEvent, ReadOnlyAdmin):
    """What clients answered on the survey: read here, never added, changed or deleted."""
    list_display = ('event', 'person')
    list_select_related = ('event', 'person')
    search_fields = ('event__event_name', 'person__first_name', 'person__last_name')


class SurveyQuestionAdmin(KeepsMixin, VersionAdmin):
    """The post-event survey's questions. One that has been answered keeps its wording and type."""
    list_display = ('text', 'type', 'area', 'category', 'order', 'active')
    list_editable = ('order', 'active')
    list_filter = ('active', 'area')
    list_select_related = ('category',)
    search_fields = ('text', 'short_label')
    instead = "Untick Active instead, and it is no longer asked."

    def get_readonly_fields(self, request, obj=None):
        answered = obj is not None and (obj.old_field or obj.answers.exists())
        return ('text', 'type', 'choices') if answered else ()


class CalendarNoteAdmin(VersionAdmin):
    """Academic days and other notes that only show on calendars."""
    list_display = ('title', 'start', 'end', 'audience')
    search_fields = ('title',)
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


class ReportPromptAdmin(VersionAdmin):
    """The suggestions listed above the crew chief report box, in order. Changes show at once on the page every report
    is written on."""
    list_display = ('text', 'order')
    list_editable = ('order',)


class CallQuestionAdmin(admin.ModelAdmin):
    """The standard questions calls for crew chiefs start with: asked about each event, or once in the call. A call keeps
    its own copies, so a change here reaches only calls made, and events added, after it."""
    list_display = ('text', 'kind', 'per_event', 'required', 'active', 'order')
    list_editable = ('per_event', 'required', 'active', 'order')
    fields = ('text', 'kind', 'choices', 'per_event', 'required', 'active', 'order')

    def get_queryset(self, request):
        return super().get_queryset(request).filter(call__isnull=True, option__isnull=True)


class OfficeHourAdmin(PicksMixin, CopiesMixin, admin.ModelAdmin):
    """Every officer's office hours, by term. Officers set their own on the Office hours page."""
    list_display = ('officer', 'term', 'day', 'hour_start', 'hour_end', 'location')
    list_filter = ('term__year', 'term__term', 'day')
    list_select_related = ('officer', 'term', 'location')
    search_fields = ('officer__first_name', 'officer__last_name', 'officer__username')
    autocomplete_fields = ('officer', 'location')
    raw_id_fields = ('officer',)


class TermAdmin(KeepsMixin, VersionAdmin):
    """WPI's terms, typed in once a year from its academic calendar. Which term each day counts in, breaks included, is
    worked out from these (``events/terms.py``)."""
    list_display = ('code', 'term', 'year', 'classes_start', 'classes_end', 'counts_from')
    list_filter = ('year', 'term')
    ordering = ('-classes_start',)
    instead = "Change its dates instead."
    kept_by = {'meetings': "its weekly meetings set"}
    change_list_template = 'events_admin/terms.html'

    def may_import(self, request):
        return self.has_add_permission(request) and self.has_change_permission(request)

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, {'may_import': self.may_import(request), **(extra_context or {})})

    def get_urls(self):
        return [path('import/', self.admin_site.admin_view(self.import_view), name='events_term_import'),
                *super().get_urls()]

    def import_view(self, request):
        """Terms from WPI's calendar page or a file (``events/term_import.py``): what was read is shown first, and only
        the ticked ones are saved. One that is here with other dates may have been typed in on purpose, so it starts
        unticked."""
        if not self.may_import(request):
            raise PermissionDenied
        context = {**self.admin_site.each_context(request), 'opts': self.opts, 'title': "Import terms"}
        if request.method == 'POST':
            text, saving = request.POST.get('text', ''), 'save' in request.POST
            try:
                if request.FILES.get('file'):
                    text = request.FILES['file'].read().decode('utf-8-sig')
                read = term_import.read(text)
            except UnicodeDecodeError:
                context['error'] = "That file isn't text."
            except term_import.CannotRead as error:
                context.update(error=error, text=text)
            else:
                rows = [self._to_import(row, request.POST.getlist('take') if saving else None) for row in read]
                ticked = [row for row in rows if row['ticked']]
                if saving and ticked and not any(row['errors'] for row in ticked):
                    return self._import(request, ticked)
                context.update(
                    rows=rows, text=term_import.as_json(read), changes=any(row['state'] == 'changed' for row in rows),
                    to_import=any(row['state'] != 'same' for row in rows),
                    error="Tick the terms to import." if saving and not ticked else '')
        return TemplateResponse(request, 'events_admin/import_terms.html', context)

    def _to_import(self, row, taken):
        """One term that was read, beside the one here. ``taken`` is the codes that were ticked, None before anyone has
        had the choice."""
        was = models.Term.objects.filter(term=row.term, year=row.year).first()
        term = was or models.Term(term=row.term, year=row.year)
        state = 'new' if was is None else 'same' if (was.classes_start, was.classes_end) == row[2:] else 'changed'
        shown = {'classes_start': term.classes_start, 'classes_end': term.classes_end}
        term.classes_start, term.classes_end = row.start, row.end
        errors = []
        try:
            term.full_clean()
        except ValidationError as error:
            errors = error.messages
        return {'code': term.code, 'start': row.start, 'end': row.end, 'state': state, 'was': shown, 'term': term,
                'errors': errors,
                'ticked': state != 'same' and (term.code in taken if taken is not None else state == 'new')}

    def _import(self, request, rows):
        with transaction.atomic():
            for row in rows:
                row['term'].save()
                (self.log_addition if row['state'] == 'new' else self.log_change)(request, row['term'], "Imported.")
        messages.success(request, "Imported %s." % ', '.join(row['code'] for row in rows))
        return redirect('admin:events_term_changelist')


def next_years(name):
    """What the list after this one is called: FY28 after FY27, and a copy where the name ends in no number."""
    number = re.search(r'\d+$', name)
    if number is None:
        return ('Copy of %s' % name)[:20]
    return (name[:number.start()] + str(int(number[0]) + 1).zfill(len(number[0])))[-20:]


class PricelistAdmin(KeepsMixin, VersionAdmin):
    """A price list with its prices for services, extras, fees and discounts on one page. A change reaches the events on
    the list whose prices aren't frozen yet: ones not quoted or billed."""
    list_display = ('name', 'is_default_pricelist', 'rental_fee_percentage', 'event_count', 'used')
    inlines = [ServicePriceInline, ExtraPriceInline, FeePriceInline, DiscountPriceInline]
    goes_back_with = ('serviceprice_set', 'extraprice_set', 'feeprice_set', 'discountprice_set')
    search_fields = ['name']
    save_on_top = True
    instead = "Events are priced from it. Make another list the one used for new events, and leave this one."
    fieldsets = ((None, {
        'fields': ('name', 'is_default_pricelist', 'rental_fee_percentage'),
        'description': "A new price reaches the events on this list that aren't quoted or billed yet. For next year, "
                       "duplicate this one instead."}),)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            Count('event2019'), first=Min('event2019__datetime_start'), last=Max('event2019__datetime_start'))

    @admin.display(description='Events', ordering='event2019__count')
    def event_count(self, pricelist):
        return pricelist.event2019__count

    @admin.display(description='Used for events in', ordering='last')
    def used(self, pricelist):
        """The months of its first and last events."""
        months = [date_format(timezone.localtime(day), 'M Y') for day in (pricelist.first, pricelist.last) if day]
        return ' to '.join(dict.fromkeys(months))

    def copied_values(self, row):
        """Next year's name. A copy waits: it is used once it is ticked."""
        values = super().copied_values(row)
        if isinstance(row, models.Pricelist):
            values['name'] = next_years(row.name)
        return values


class PricedAdmin(KeepsMixin, VersionAdmin):
    """Something price lists price. The list shows its price now, on the price list new events use, and its page the price
    on each. ``prices`` is its rows on a price list's page."""
    prices = None

    def get_queryset(self, request):
        listed = self.prices.model.objects.filter(pricelist=default_pricelist(), **{self.prices.thing: OuterRef('pk')})
        return super().get_queryset(request).annotate(listed=Subquery(listed.values(self.prices.price)[:1]))

    @admin.display(description='Price now', ordering='listed')
    def price_now(self, row):
        return None if row.listed is None else self.prices.unit % row.listed


class ServicePromptInline(admin.TabularInline):
    model = models.ServicePrompt
    verbose_name, verbose_name_plural = 'question', 'questions for whoever books it'
    extra = 0


class ServiceAdmin(PricedAdmin):
    """A service, what it includes in words for clients, its price on each list, and what to ask whoever books it."""
    prices = ServicePriceInline
    list_display = ('longname', 'category', 'price_now', 'enabled_event2019')
    list_editable = ('enabled_event2019',)
    list_filter = ('enabled_event2019', 'category')
    list_select_related = ('category',)
    ordering = ('category__order', 'category__name', 'longname')
    search_fields = ['longname', 'help_desc']
    inlines = [on_each_list(ServicePriceInline), ServicePromptInline]
    goes_back_with = ('serviceprice_set', 'prompts')
    instead = "Untick Offered instead, and leave it off the next price list."
    kept_by = {'event': "2012 events that booked it", 'attachments': "files marked as for it"}
    fieldsets = (
        (None, {'fields': ('longname', 'category', 'help_desc', 'enabled_event2019')}),
        ('Events with no price list', {'classes': ('collapse',), 'fields': ('base_cost', 'enabled_event2012')}),
    )


class PercentAdmin(PricedAdmin):
    """A fee or a discount: what it is a percentage of, and how much on each price list. One that events have can't be
    deleted, since that would change what they came to."""
    list_display = ('name', 'price_now', 'covers')
    search_fields = ['name']

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('categories')

    def covers(self, row):
        return ', '.join(map(str, row.categories.all()))


class FeeAdmin(PercentAdmin):
    prices = FeePriceInline
    inlines = [on_each_list(FeePriceInline)]
    goes_back_with = ('feeprice_set',)
    filter_horizontal = ('categories',)
    instead = "Leave it off the next price list instead."


class DiscountAdmin(PercentAdmin):
    prices = DiscountPriceInline
    inlines = [on_each_list(DiscountPriceInline)]
    goes_back_with = ('discountprice_set',)
    filter_horizontal = ('categories', 'required_categories')
    instead = "Leave it off the next price list instead, and empty its required categories so no event is given it."


class CategoryAdmin(KeepsPurposeMixin, VersionAdmin):
    """Service categories: the order they are listed in, and which ones activation asks for."""
    list_display = ('name', 'order', 'required_for_activation', 'is_projection', 'purpose')
    list_editable = ('order', 'required_for_activation')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and 'purpose' in form.changed_data:
            messages.warning(request, "Old events' discounts and extras go by the purpose, so ones with something booked "
                                      "in %s may come to a different total now. Check a few." % obj)


class ClientCategoryAdmin(VersionAdmin):
    """What sort of client one is. Code reads the boxes, never the name."""
    list_display = ('name', 'order', 'counts_as', 'expects_sga_funding')
    list_editable = ('order', 'counts_as', 'expects_sga_funding')


class ClientForm(PaysFrom):
    """A client's page, with the names its page on the site uses."""

    class Meta:
        labels = {'shortname': "Short name", 'user_in_charge': "Owner", 'associated_users': "Members",
                  'associated_orgs': "Associated clients", 'notes': "Internal notes"}
        help_texts = {
            'associated_users': "They see its events and its billing.",
            'delinquent': "It owes LNL money. Confirming its events warns.",
            'archived': "No longer offered for new events.",
            'locked': "Its name and owner can only be changed here.",
        }


class OrgAdmin(PicksMixin, KeepsMixin, VersionAdmin):
    form = ClientForm
    list_display = ('name', 'shortname', 'category', 'exec_email', 'user_in_charge', 'archived')
    list_filter = ('archived', 'category', 'delinquent', 'locked')
    # Sorting clients after the deploy: a page of categories set at once, then Save, and Archive as an action.
    list_editable = ('category',)
    list_select_related = ('category', 'user_in_charge')
    autocomplete_fields = ('user_in_charge', 'associated_users', 'associated_orgs')
    raw_id_fields = ('user_in_charge', 'associated_users')
    save_on_top = True
    instead = "Archive it instead."
    kept_by = {'events': "events", 'billedevents': "events it pays for", 'multibillings': "multi-bills",
               'billingemail': "bills emailed to it", 'multibillingemail': "multi-bills emailed to it"}
    #: What takes a permission to see here, as it does on the site.
    NOTES, MONEY = ('notes', 'delinquent'), ('workday_fund', 'worktag')
    # Left out: a second email and two ticks, which nothing reads.
    fieldsets = (
        (None, {'fields': (('name', 'shortname'), 'category')}),
        ('Contact', {'fields': ('exec_email', 'phone', 'address')}),
        ('People', {'fields': ('user_in_charge', 'associated_users', 'associated_orgs')}),
        ('Money', {'fields': MONEY}),
        ('Notes', {'fields': NOTES}),
        ('On the site', {'fields': (('archived', 'locked'),)}),
    )
    search_fields = ['name', 'shortname', 'email', 'exec_email', 'worktag']
    actions = [flag_action('client_archive', "Archive the ticked clients", archived=True),
               flag_action('client_unarchive', "Take the ticked clients out of the archive", archived=False)]

    def _hidden(self, request, obj=None):
        """What this person may not see of a client. It is left off the form, so saving doesn't change it."""
        may = request.user.has_perm
        return (() if may('events.view_org_notes', obj) else self.NOTES) + (
            () if may('events.show_org_billing', obj) else self.MONEY)

    def get_fieldsets(self, request, obj=None):
        hidden = self._hidden(request, obj)
        return [part for part in super().get_fieldsets(request, obj) if not set(part[1]['fields']) & set(hidden)]

    def get_readonly_fields(self, request, obj=None):
        return () if request.user.has_perm('events.edit_org_billing', obj) else self.MONEY

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        for name in self._hidden(request, obj):
            form.base_fields.pop(name, None)  # the fund is written out on the form, so it is there whatever the page asks for
        return form

    def get_list_filter(self, request):
        return [name for name in super().get_list_filter(request) if name not in self._hidden(request)]

    def get_search_fields(self, request):
        return [name for name in super().get_search_fields(request) if name not in self._hidden(request)]

    def lookup_allowed(self, lookup, value, request):
        """Nor can the list be narrowed by what isn't shown."""
        return not lookup.startswith(self._hidden(request)) and super().lookup_allowed(lookup, value, request)

    def kept(self, rows):
        return [*super().kept(rows), *('%s pays for new %s events' % (kind.default_payer, kind)
                                       for kind in models.EventKind.objects.filter(default_payer__in=rows))]

    def get_changelist_formset(self, request, **kwargs):
        """The categories are read once for the list, not once a client."""
        formset = super().get_changelist_formset(request, **kwargs)
        category = formset.form.base_fields['category']
        category.choices = list(category.choices)
        return formset


class OTAdmin(OldRecordAdmin):
    """Requests to hand a client to someone else, to read."""
    list_display = (
        'org', 'initiator', 'old_user_in_charge', 'new_user_in_charge', 'created', 'expiry',
        'completed_on', 'completed', 'expired')

    @admin.display(boolean=True, description='Expired')
    def expired(self, transfer):
        return transfer.is_expired and not transfer.completed


#: What a location can be offered for.
LOCATION_USES = ('show_in_wo_form', 'available_for_meetings', 'setup_only', 'holds_equipment')


class LocationInline(admin.TabularInline):
    """A building's locations. One is deleted, or moved to another building, on its own page, which says what still uses
    it."""
    model = models.Location
    extra = 0
    can_delete = False
    show_change_link = True
    fields = ('name', *LOCATION_USES)


class BuildingAdmin(KeepsMixin, VersionAdmin):
    """Buildings, each with its locations on its page. A duplicate starts with none."""
    instead = "Move its locations to another building first, or delete each one."
    kept_by = {'location': "locations"}
    list_display = ('name', 'shortname', 'locations')
    inlines = [LocationInline]
    rows_not_copied = (LocationInline,)
    search_fields = ('name', 'shortname')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(Count('location'))

    @admin.display(ordering='location__count')
    def locations(self, building):
        return format_html('<a href="{}?building__id__exact={}">{}</a>', reverse('admin:events_location_changelist'),
                           building.pk, building.location__count)


class LocAdmin(KeepsMixin, VersionAdmin):
    """Locations. What each is offered for is ticked in the list."""
    list_display = ('name', 'building', *LOCATION_USES)
    list_editable = LOCATION_USES
    list_filter = (*LOCATION_USES, 'building')
    list_select_related = ('building',)
    search_fields = ('name', 'building__name', 'building__shortname')
    fields = ('name', 'building', *LOCATION_USES)
    instead = "Untick what it is offered for instead."
    kept_by = {'office_hours': "office hours held there"}

    def kept(self, rows):
        return [*super().kept(rows),
                *('%s is where new %s events start out' % (kind.default_location, kind)
                  for kind in models.EventKind.objects.filter(default_location__in=rows)),
                *('%s has gear on pull lists' % place
                  for place in models.Location.objects.filter(pk__in=models.PullItem.objects.filter(
                      source__in=rows).values('source')))]

    def name_in_pickers(self, place):
        return '%s, %s' % (place, place.building)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('building')

    actions = [
        flag_action('enable_show_in_wo_form', "Offer locations on the event forms", show_in_wo_form=True),
        flag_action('disable_show_in_wo_form', "Take locations off the event forms", show_in_wo_form=False),
        flag_action('enable_setup_only', "Make them LNL's own locations, for office hours and setups", setup_only=True),
        flag_action('disable_setup_only', "They are no longer LNL's own locations", setup_only=False),
    ]


class ExtraAdmin(PricedAdmin):
    prices = ExtraPriceInline
    list_display = ('name', 'category', 'price_now', 'checkbox', 'disappear')
    list_editable = ('disappear',)
    list_filter = ('disappear', 'category', 'checkbox')
    list_select_related = ('category',)
    ordering = ('category__order', 'category__name', 'name')
    search_fields = ('name', 'desc')
    inlines = [on_each_list(ExtraPriceInline)]
    goes_back_with = ('extraprice_set',)
    filter_horizontal = ('services',)
    fields = ('name', 'category', 'desc', 'checkbox', 'disappear', 'cost', 'services')
    instead = "Tick Retired instead."


def old_records(*names, **options):
    """The admin of rows that belong to an event, only read here. The list names its rows after these, so they are
    loaded with it."""
    return type('OldRecordsAdmin', (SeesAllOfAnEvent, OldRecordAdmin), {
        'list_select_related': names, 'search_fields': ('event__event_name',), **options})


class ReportAdmin(old_records('event', 'group', 'crew_chief',
                              list_display=('__str__', 'crew_chief', 'created_on', 'draft'), list_filter=('draft', 'created_on'),
                              search_fields=('event__event_name', 'crew_chief__first_name', 'crew_chief__last_name', 'report'))):
    """Crew chief reports, to read: they are changed on the event's page. A draft is its author's alone until it
    is handed in, here as on the site."""

    def get_queryset(self, request):
        reports = super().get_queryset(request)
        return reports if request.user.is_superuser else reports.exclude(Q(draft=True) & ~Q(crew_chief=request.user))


class ExtraInstanceAdmin(SeesAllOfAnEvent, OldRecordAdmin):
    """An extra on an event. The list shows its price, which only the event itself can tell: loaded by a join, a 2019
    event would come without its price list."""
    list_display = ('__str__', 'event', 'quant')
    search_fields = ('event__event_name', 'extra__name')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('extra').prefetch_related('event')


admin.site.register(models.Hours, old_records(
    'event', 'user', 'category', list_display=('event', 'user', 'category', 'hours'), list_filter=('category',),
    search_fields=('event__event_name', 'user__first_name', 'user__last_name')))
admin.site.register(models.Building, BuildingAdmin)
admin.site.register(models.Location, LocAdmin)
admin.site.register(models.Event, EventAdmin)
admin.site.register(models.Event2019, Event2019Admin)
admin.site.register(models.BaseEvent, BaseEventAdmin)
admin.site.register(models.CCReport, ReportAdmin)
admin.site.register(models.ReportPrompt, ReportPromptAdmin)
admin.site.register(models.CallQuestion, CallQuestionAdmin)
admin.site.register(models.ClientCategory, ClientCategoryAdmin)
admin.site.register(models.Organization, OrgAdmin)
admin.site.register(models.OrganizationTransfer, OTAdmin)
admin.site.register(models.Extra, ExtraAdmin)
admin.site.register(models.ExtraInstance, ExtraInstanceAdmin)
admin.site.register(models.Lighting, OldRecordAdmin)
admin.site.register(models.Sound, OldRecordAdmin)
admin.site.register(models.Projection, OldRecordAdmin)
admin.site.register(models.Category, CategoryAdmin)
admin.site.register(models.Service, ServiceAdmin)
admin.site.register(models.PostEventSurvey, SurveyAnswersAdmin)
admin.site.register(models.SurveyResponse, SurveyAnswersAdmin)
admin.site.register(models.SurveyQuestion, SurveyQuestionAdmin)
admin.site.register(models.OfficeHour, OfficeHourAdmin)
admin.site.register(models.Pricelist, PricelistAdmin)
admin.site.register(models.Fee, FeeAdmin)
admin.site.register(models.Discount, DiscountAdmin)
admin.site.register(models.EventKind, EventKindAdmin)
admin.site.register(models.EventRules, EventRulesAdmin)
admin.site.register(models.Program, ProgramAdmin)
admin.site.register(models.EventGroup, EventGroupAdmin)
admin.site.register(models.LocationRole, LocationRoleAdmin)
admin.site.register(models.CalendarNote, CalendarNoteAdmin)
admin.site.register(models.Term, TermAdmin)
admin.site.register(models.Quote, old_records(
    'event', list_display=('event', 'date_generated', 'is_invoice'), list_filter=('is_invoice', 'date_generated'),
    fieldsets=((None, {'fields': ('event', 'date_generated', 'is_invoice')}),
               ('As it was stored', {'classes': ('collapse',), 'fields': ('html',)}))))
