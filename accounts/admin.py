"""Admin for people and officer positions."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _

from .models import User, Officer, Radio, RadioChange, RadioMove


class MemberAdmin(UserAdmin):
    """People in the admin. Superuser status and single permissions are read-only here; superusers change those on
    the Superusers page."""
    readonly_fields = ["is_superuser", "user_permissions"]

    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        (_('Personal info'), {'fields': ('first_name', 'last_name', 'nickname', 'email')}),
        (_('Permissions'), {'fields': ('is_active', 'is_staff', 'is_superuser',
                                       'groups', 'user_permissions')}),
        (_('Important dates'), {'fields': ('last_login', 'date_joined', 'away_exp')}),
        ('Other', {
            'fields': ['addr', 'mdc', 'wpibox', 'phone', 'class_year', 'student_id', 'locked', 'onboarded']
        })
    )

    def user_change_password(self, request, id, form_url=''):
        """Only a superuser sets a superuser's password."""
        person = self.get_object(request, id)
        if person is not None and person.is_superuser and not request.user.is_superuser:
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)

# A model can have only one admin page, so a proxy of User gets a second one, where superusers manage superuser
# status and single permissions.
class Superuser(User):
    class Meta:
        proxy = True

class SuperuserAdmin(admin.ModelAdmin):
    """Superuser status and single permissions, for superusers only. Nobody can change their own status, so a
    superuser can't lock themselves out by mistake."""
    list_display = ("username", "email", "first_name", "last_name", "is_superuser")
    list_filter = ("is_staff", "is_superuser")
    filter_horizontal = ("user_permissions",)

    fields = ["is_superuser", "user_permissions"]
    
    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        if not request.user.is_superuser: return False
        
        if obj and obj.pk == request.user.pk: return False

        return True

    def has_delete_permission(self, request, obj=None):
        return False

admin.site.register(User, MemberAdmin)
admin.site.register(Officer)


@admin.register(Radio)
class RadioAdmin(admin.ModelAdmin):
    """LNL's own radios. Usually edited on the Checkout page's *Edit radios*, which checks for a shared MDC. Who has a
    radio changes only through the Checkout page, so each move is logged."""
    list_display = ('__str__', 'owner', 'status', 'mdc', 'checkout', 'holder', 'notes')
    list_filter = ('status', 'checkout')
    search_fields = ('name', 'mdc', 'serial', 'manufacturer', 'radio_model')
    raw_id_fields = ('owner', 'transfer_to')
    readonly_fields = ('holder', 'since')

    def get_deleted_objects(self, objs, request):
        # Deleting a radio here is the deliberate way to take it and its logs away, listed on the confirmation page;
        # the logs still can't be deleted on their own, and Edit radios won't delete a radio with a log.
        deleted, counts, needed, protected = super().get_deleted_objects(objs, request)
        logs = {RadioChange._meta.verbose_name, RadioMove._meta.verbose_name}
        return deleted, counts, {name for name in needed if name not in logs}, protected


@admin.register(RadioChange)
class RadioChangeAdmin(admin.ModelAdmin):
    """The member radio log, to read only: it can't be edited."""
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_filter = ('kind',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RadioMove)
class RadioMoveAdmin(admin.ModelAdmin):
    """The radio log, to read only: it can't be edited."""
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_filter = ('kind', 'radio')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Superuser, SuperuserAdmin)
