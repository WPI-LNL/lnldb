"""Shared pieces of the Django admin."""
import reversion
from django.contrib import admin, messages
from django.shortcuts import redirect
from reversion.admin import VersionAdmin as ReversionAdmin


class ReadOnlyAdmin(admin.ModelAdmin):
    """For a log the site writes: the admin lists it, and nobody adds to it, edits it or deletes from it there."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


def _readable(version):
    """Whether a saved version is of a model that is still here, under the name it was saved with. Bills were saved as
    ``events.billing`` before they moved to finance."""
    model = version._model
    return (model is not None and reversion.is_registered(model)
            and '"model": "%s"' % model._meta.label_lower in version.serialized_data)


class VersionAdmin(ReversionAdmin):
    """django-reversion's admin, saying so when a version is too old to open. Left alone, that is an error page."""

    def _reversion_revisionform_view(self, request, version, *args, **kwargs):
        if all(map(_readable, version.revision.version_set.all())):
            return super()._reversion_revisionform_view(request, version, *args, **kwargs)
        messages.error(request, "This version can't be opened. It was saved with records lnldb has since moved or removed.")
        return redirect('admin:%s_%s_changelist' % (self.opts.app_label, self.opts.model_name))
