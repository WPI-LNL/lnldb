"""Shared pieces of the Django admin."""
from django.contrib import admin


class ReadOnlyAdmin(admin.ModelAdmin):
    """For a log the site writes: the admin lists it, and nobody adds to it, edits it or deletes from it there."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
