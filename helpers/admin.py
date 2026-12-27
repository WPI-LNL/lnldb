"""Shared pieces of the Django admin (docs/reference/data.rst, "The Django admin"). The front page is
``lnldb/admin_site.py``."""
import json

import reversion
from django.contrib import admin
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.admin.templatetags.admin_urls import admin_urlname
from django.contrib.admin.utils import model_ngettext
from django.contrib.admin.widgets import AdminFileWidget
from django.db import IntegrityError
from django.db.models import CharField, FileField
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from reversion.admin import VersionAdmin as ReversionAdmin
from reversion.errors import RevertError

from data.storage import PrivateFileField


def titled(title):
    """A list's filter under a title of its own, not its field's name: ``('sent_at', titled('when it was sent'))``."""
    class Titled(admin.FieldListFilter):
        def __new__(cls, *args, **kwargs):
            made = admin.FieldListFilter.create(*args, **kwargs)
            made.title = title
            return made
    return Titled


class KeptFile:
    """A kept file as the upload box shows it: by the name people know, never by where it is stored."""

    def __init__(self, file):
        self.url, self.row, self.stored = file.url, file.instance, file.name

    def __str__(self):
        return getattr(self.row, 'file_name', '') or getattr(self.row, 'download_name', '') or self.stored


class KeptFileInput(AdminFileWidget):
    def format_value(self, value):
        return KeptFile(value) if self.is_initial(value) else None


#: An admin's or an inline's ``formfield_overrides``, for a model with a private file.
KEPT_FILES = {PrivateFileField: {'widget': KeptFileInput}}


class ReadOnlyAdmin(admin.ModelAdmin):
    """For a log the site writes: the admin lists it, and nobody adds to it, edits it or deletes from it there, not even
    a superuser."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OldRecordAdmin(ReadOnlyAdmin):
    """For a record's own rows, such as an event's hours: only read here, and deleted with the record by whoever may
    delete both."""

    def has_delete_permission(self, request, obj=None):
        # The admin asks this about every row that goes with a deleted record too, from that record's page.
        page = getattr(request.resolver_match, 'url_name', None) or ''
        own = page.startswith('%s_%s_' % (self.opts.app_label, self.opts.model_name))
        return not own and admin.ModelAdmin.has_delete_permission(self, request, obj)


class SuperuserRepairs:
    """For money records that are changed on finance's pages, with their checks: here a superuser can repair one, and
    everyone else with the permission to view them only reads. Goes before the admin class."""

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class OneRowMixin:
    """For a page of settings, which is one row that ``load`` makes when it is missing: its link opens the form, and
    nobody adds a second row or deletes the one there is. Goes before the admin class."""

    def the_row(self):
        row = self.model.load()
        if row.pk is None:  # a ``SettingsRow`` gives its defaults, unsaved, when there is no row
            row.save()
        return row

    def changelist_view(self, request, extra_context=None):
        return redirect(admin_urlname(self.opts, 'change'), self.the_row().pk)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PicksMixin:
    """``autocomplete_fields`` for whoever may see the list a name is looked up in. For anyone else the box is a number if
    it is in ``raw_id_fields`` too, else a menu. Goes before the admin or inline class."""

    def get_autocomplete_fields(self, request):
        return [name for name in super().get_autocomplete_fields(request) if self.admin_site.get_model_admin(
            self.model._meta.get_field(name).related_model).has_view_permission(request)]


class KeepsMixin:
    """Refuses to delete a row the site can't do without, on its own page and when several are ticked, and says why
    where Django lists what still uses a row. Goes before the admin class."""

    #: What to do instead. Shown above the reasons, Django's own (a ``PROTECT`` key) included.
    instead = ''
    #: What keeps a row besides, where deleting it would take that along or empty a box: the relation's name in a filter,
    #: and what the row has then.
    kept_by = {}

    def kept(self, rows):
        """Why some of these can't go, a line for each."""
        ticked = self.model._base_manager.filter(pk__in=[row.pk for row in rows]) if self.kept_by else ()
        return ['%s has %s' % (row, words) for relation, words in self.kept_by.items()
                for row in ticked.filter(**{relation + '__isnull': False}).distinct()]

    def get_deleted_objects(self, objs, request):
        deleted, counts, lacking, protected = super().get_deleted_objects(objs, request)
        protected = [*self.kept(objs), *protected]
        if protected and self.instead:
            protected.insert(0, self.instead)  # what still uses a row can be hundreds of lines
        # Django would speak only of what the person may not delete, and with a reason nothing is deleted anyway.
        return deleted, counts, set() if protected else lacking, protected

    def render_delete_form(self, request, context):
        """On a row's own page, what to do instead is a sentence above the reasons, not one of them."""
        response = super().render_delete_form(request, context)
        protected = context['protected']
        if protected:
            advised = protected[0] == self.instead
            response.context_data.update(instead=self.instead if advised else '', reasons=protected[advised:],
                                         parent=response.resolve_template(response.template_name))
            response.template_name = 'helpers/admin_delete_confirmation.html'
        return response


class KeepsPurposeMixin(KeepsMixin):
    """For a list some of whose rows the site finds by their ``purpose``: one that has a purpose can't be deleted."""
    instead = "Give its purpose to another first, and empty it here."

    def kept(self, rows):
        return [*super().kept(rows),
                *('%s: the site uses it for "%s"' % (row, row.get_purpose_display()) for row in rows if row.purpose)]


class CopiesMixin:
    """*Duplicate*, on a record's page and beside each row of its list, for whoever may add one: the form for a new
    record, filled in from that one with the rows under it. Nothing is saved until the form is. Goes before the admin
    class."""

    change_form_template = 'helpers/admin_change_form.html'
    #: Off for records of what happened, and for what each person or role has one of.
    copies = True
    #: Fields a copy starts without, besides those only one record can hold.
    not_copied = ()
    #: Inlines whose rows stay with the record copied.
    rows_not_copied = ()
    #: What only one record can be. Saving a copy that kept one would take it from the record copied.
    ONE_HOLDS = ('purpose', 'is_default', 'is_default_pricelist', 'is_event_passthrough')

    def copy_name(self, name):
        """What a copy is called where no two records can share a name."""
        return 'Copy of %s' % name

    def copied_values(self, row):
        """What a form for a new one starts with. An uploaded file stays with its own record."""
        values = {}
        for field in (*row._meta.concrete_fields, *row._meta.many_to_many):
            if (not field.editable or field.primary_key or isinstance(field, FileField)
                    or field.name in (*self.ONE_HOLDS, *self.not_copied)):
                continue
            value = getattr(row, field.name)
            if field.many_to_many:
                value = list(value.all())
            elif field.unique:
                if type(field) is not CharField or field.choices or field.null:
                    continue
                value = self.copy_name(value)[:field.max_length]
            values[field.name] = value
        return values

    def copied(self, request):
        """The record this new one is a copy of, or None. Only for showing the form: once it is sent, a row left as it
        started would count as untouched and not be saved."""
        if request.method != 'GET' or not request.GET.get('copy') or not self.copies:
            return None
        row = self.get_object(request, request.GET['copy'])
        return row if row is not None and self.has_view_permission(request, row) else None

    def get_changeform_initial_data(self, request):
        row = self.copied(request)
        return {**super().get_changeform_initial_data(request), **(self.copied_values(row) if row else {})}

    def get_formsets_with_inlines(self, request, obj=None):
        source = self.copied(request) if obj is None else None
        for formset, inline in super().get_formsets_with_inlines(request, obj):
            if source is not None and type(inline) not in self.rows_not_copied:
                rows = inline.get_queryset(request).filter(**{formset.fk.name: source})
                inline.copied_rows = [self.copied_values(row) for row in rows]
                for values in inline.copied_rows:
                    del values[formset.fk.name]  # the new record, not the one copied
                formset.extra = len(inline.copied_rows)
            yield formset, inline

    def get_formset_kwargs(self, request, obj, inline, prefix):
        rows = getattr(inline, 'copied_rows', None)
        return {**super().get_formset_kwargs(request, obj, inline, prefix), **({'initial': rows} if rows else {})}

    def duplicate_url(self, row):
        return '%s?copy=%s' % (reverse(admin_urlname(self.opts, 'add')), row.pk)

    @admin.display(description='')
    def duplicate(self, row):
        return format_html('<a href="{}" aria-label="Duplicate {}">Duplicate</a>', self.duplicate_url(row), row)

    def get_list_display(self, request):
        columns = super().get_list_display(request)
        offered = self.copies and self.has_add_permission(request) and IS_POPUP_VAR not in request.GET
        return [*columns, 'duplicate'] if offered else columns

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if change and self.copies and self.has_add_permission(request):
            context['duplicate_url'] = self.duplicate_url(obj)
        return super().render_change_form(request, context, add, change, form_url, obj)


def last_of(rows, **needed):
    """Those of ``rows`` that are ``needed``, if no other row of their model would be left that is."""
    all_needed = type(rows[0]).objects.filter(**needed)
    going = all_needed.filter(pk__in=[row.pk for row in rows])
    return [] if all_needed.exclude(pk__in=going).exists() else list(going)


def flag_action(name, words, **values):
    """An action that sets fields on the ticked rows, for whoever may change them. ``queryset.update`` would leave no
    history: each row is saved, so it has a version if its model keeps them, and is in the admin's log."""
    @admin.action(description=words, permissions=['change'])
    def action(modeladmin, request, queryset):
        changed = [row for row in queryset if any(getattr(row, field) != value for field, value in values.items())]
        for row in changed:
            for field, value in values.items():
                setattr(row, field, value)
            row.save(update_fields=list(values))
            modeladmin.log_change(request, row, words)
        modeladmin.message_user(request, '%d %s changed.' % (len(changed), model_ngettext(modeladmin.opts, len(changed))))
    action.__name__ = name
    return action


def _readable(version):
    """Whether a saved version is of a model that is still here, under the name it was saved with, and holds its own
    record and nothing else: a version shows and reverts only the record it is a version of. Bills were saved as
    ``events.billing`` before they moved to finance."""
    model = version._model
    if model is None or not reversion.is_registered(model):
        return False
    try:
        rows = json.loads(version.serialized_data)
    except ValueError:
        return False
    return isinstance(rows, list) and bool(rows) and all(
        isinstance(row, dict) and row.get('model') == model._meta.label_lower
        and str(row.get('pk')) == version.object_id for row in rows)


def cannot_open(why):
    """The error to raise in ``VersionAdmin.go_back`` for a version that can't be put back. The admin's list shows it."""
    return RevertError("This version can't be opened. " + why)


def _checked(version):
    if not _readable(version):
        raise cannot_open("It was saved with an older layout of its records.")
    return version


class VersionAdmin(CopiesMixin, ReversionAdmin):
    """django-reversion's admin, putting back one record at a time. A revision holds everything one request saved, and
    the other records in it may have changed since."""

    #: The rows that go back with a record, by the name it has for them, those that others point at first.
    goes_back_with = ()

    def _reversion_revisionform_view(self, request, version, *args, **kwargs):
        version.revision.revert = lambda delete: self.go_back(request, version)
        return super()._reversion_revisionform_view(request, version, *args, **kwargs)

    def own_rows(self, version):
        """The saved rows that are this record: its own (an event has two, its parent's first), then those of
        ``goes_back_with`` that pointed at it then."""
        saved = [row for row in version.revision.version_set.all() if row._model]
        rows = [_checked(row) for row in saved if row.object_id == version.object_id
                and (issubclass(self.model, row._model) or issubclass(row._model, self.model))]
        rows.sort(key=lambda row: len(row._model._meta.parents))
        for name in self.goes_back_with:
            link = getattr(self.model, name).field
            rows += [row for row in saved if row._model is link.model
                     and str(_checked(row).field_dict[link.attname]) == version.object_id]
        return rows

    def go_back(self, request, version):
        """Put the record back, before the form opens on it. A field that isn't on this person's form keeps what it has
        now, and so does one added since the version was saved. Rows added since stay."""
        for row in self.own_rows(version):
            records = row._model._base_manager.filter(pk=row.object_id)
            now = records.first()
            try:
                row.revert()
            except IntegrityError:
                raise cannot_open("It clashes with a record made since, or lacks something it needs now.")
            if now is not None:
                saved = json.loads(row.serialized_data)[0]['fields']
                shown = self.get_form(request, now).base_fields if row == version else saved
                kept = [field.attname for field in now._meta.concrete_fields
                        if not field.primary_key and (field.name not in saved or field.name not in shown)]
                records.update(**{name: getattr(now, name) for name in kept})


class OrderedListAdmin(KeepsMixin, VersionAdmin):
    """For a list people pick from, with an ``order`` and an ``active`` tick: both are changed in the list itself, and
    each change is in the history. A subclass with columns of its own keeps those two among them."""
    list_display = ('__str__', 'order', 'active')
    list_editable = ('order', 'active')
    list_filter = ('active',)
    instead = "Untick Active instead, and it is no longer offered."
