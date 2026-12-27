"""Admin for laptops: add, change or retire one here."""
from django import forms
from django.contrib import admin

from . import models

PASSWORDS = ('user_password', 'admin_password')


class LaptopForm(forms.ModelForm):
    """A laptop's passwords are set here but never shown: the Laptops page shows them and logs who looked."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in PASSWORDS:
            if self.instance.pk and name in self.fields:
                self.initial[name] = ''
                self.fields[name].required = False
                self.fields[name].help_text = "Leave it empty to keep the one it has, which the Laptops page shows."

    def clean(self):
        data = super().clean()
        for name in PASSWORDS:
            if name in data and not data[name]:
                data[name] = getattr(self.instance, name)
        return data


@admin.register(models.Laptop)
class LaptopAdmin(admin.ModelAdmin):
    """The shared laptops. They have no versions to go back to, which would keep every old password."""
    form = LaptopForm
    list_display = ('name', 'description', 'retired')
    list_editable = ('retired',)
    list_filter = ('retired',)
    search_fields = ('name', 'description')
    ordering = ('retired', 'name')

    def has_delete_permission(self, request, obj=None):
        """A laptop whose passwords were looked up can't be deleted, since the log of who looked would go with it.
        Retire it instead."""
        return super().has_delete_permission(request, obj) and (obj is None or not obj.password_retrievals.exists())

    def get_exclude(self, request, obj=None):
        """Read-only fields print their value, so someone who may only look gets no password fields."""
        return () if obj is None or self.has_change_permission(request, obj) else PASSWORDS

    def lookup_allowed(self, lookup, value, request):
        """The list can't be narrowed by a password."""
        return not lookup.startswith(PASSWORDS) and super().lookup_allowed(lookup, value, request)
