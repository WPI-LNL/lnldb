"""Shared pieces of the Django admin."""
import json

import reversion
from django.contrib import admin
from django.db import IntegrityError
from reversion.admin import VersionAdmin as ReversionAdmin
from reversion.errors import RevertError


class ReadOnlyAdmin(admin.ModelAdmin):
    """For a log the site writes: the admin lists it, and nobody adds to it, edits it or deletes from it there."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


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


class VersionAdmin(ReversionAdmin):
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
