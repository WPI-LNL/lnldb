"""Admin for people, groups, superusers, officer positions, radios and the two radio logs."""
from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.contrib.admin.utils import unquote
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _

from helpers.admin import KeepsMixin, OneRowMixin, ReadOnlyAdmin, VersionAdmin

from . import graph
from .acting import BEGAN, ENDED
from .models import User, MembershipSettings, Officer, ProfilePhoto, Radio, RadioChange, RadioMove


class MemberChangeForm(UserChangeForm):
    """A person's admin page, checking their WPI ID as the profile form does."""

    def clean_student_id(self):
        return graph.typed_wpi_id(self.instance, self.cleaned_data['student_id'])


class MemberAdmin(KeepsMixin, UserAdmin):
    """People in the admin. Superuser status and single permissions are read-only here; superusers change those on
    the Superusers page. Only a superuser adds someone here, changes a username, or changes or deletes a superuser.
    ``User.may_change_login`` says whose email anyone else may change, and ``User.may_set_password`` whose password.
    Groups and staff status take ``accounts.change_membership``, as groups do on the profile. Someone who
    has acted as another person can't be deleted, since the log of it would go with them."""
    form = MemberChangeForm
    instead = "Untick Active on their page instead: they can't log in, and their records stay."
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

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None:
            # Asked once for a page: a form that comes back with a mistake has already put its ticks on the person,
            # and the page is drawn with the fields its form was made with.
            if not hasattr(obj, '_login_locked'):
                obj._login_locked = not request.user.may_change_login(obj)
            if obj._login_locked:
                fields.append('email')
        if not request.user.is_superuser:
            fields.append('username')
        if not request.user.has_perm('accounts.change_membership'):
            fields += ['groups', 'is_staff']
        return fields

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if obj is None or request.user.may_set_password(obj):
            return fieldsets
        return [(name, {**options, 'fields': [field for field in options['fields'] if field != 'password']})
                for name, options in fieldsets]

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and self._not_above(request, obj)

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and self._not_above(request, obj)

    def get_deleted_objects(self, objs, request):
        # What they did in the admin goes with them, and its log can't be deleted on its own (data/admin.py).
        deleted, counts, needed, protected = super().get_deleted_objects(objs, request)
        return deleted, counts, needed - {LogEntry._meta.verbose_name}, protected

    def kept(self, rows):
        acted = LogEntry.objects.filter(user__in=rows, change_message__in=(BEGAN, ENDED)).values('user')
        return ['%s: the log says they acted as someone else, and it would go with them' % person
                for person in User.objects.filter(pk__in=acted)]

    @staticmethod
    def _not_above(request, person):
        return person is None or request.user.is_superuser or not person.is_superuser

    def user_change_password(self, request, id, form_url=''):
        person = self.get_object(request, unquote(id))  # as Django's page finds them
        if person is not None and not request.user.may_set_password(person):
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)


class Superuser(User):
    """People again, for the Superusers page: a model can have only one admin page, so a second one needs a proxy."""
    class Meta:
        proxy = True


class SuperuserAdmin(admin.ModelAdmin):
    """Superuser status and single permissions, for superusers only. Nobody can change their own status, so a
    superuser can't lock themselves out by mistake."""
    list_display = ("username", "email", "first_name", "last_name", "is_superuser")
    list_filter = ("is_staff", "is_superuser")
    filter_horizontal = ("user_permissions",)

    fields = ["is_superuser", "user_permissions"]

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == 'user_permissions':  # each is named after its model
            kwargs['queryset'] = Permission.objects.select_related('content_type')
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and not (obj and obj.pk == request.user.pk)

    def has_delete_permission(self, request, obj=None):
        return False

admin.site.unregister(Group)


@admin.register(Group)
class SiteGroupAdmin(GroupAdmin):
    """Groups, which only a superuser may add, change or delete: the code finds them by name, and their permissions
    decide what everyone in them can do. Others with ``auth.change_group`` may look."""

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


admin.site.register(User, MemberAdmin)


@admin.register(Officer)
class OfficerAdmin(admin.ModelAdmin):
    """Officer positions and who holds each. The holder is typed as an id or picked with the magnifying glass, since
    a list of everyone makes the page slow."""
    list_display = ('title', 'user')
    list_select_related = ('user',)
    raw_id_fields = ('user',)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'img':  # a photo is named after its officer
            kwargs['queryset'] = ProfilePhoto.objects.select_related('officer')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        """A new holder shows their own photo, or none, unless a photo was picked too: the website shows it."""
        if 'user' in form.changed_data and 'img' not in form.changed_data:
            obj.give_to(obj.user)
        else:
            super().save_model(request, obj, form, change)


@admin.register(MembershipSettings)
class MembershipSettingsAdmin(OneRowMixin, VersionAdmin):
    """The one row of membership settings (``MembershipSettings`` says what each is for)."""


@admin.register(Radio)
class RadioAdmin(admin.ModelAdmin):
    """Every radio, LNL's own and members'. LNL's are usually edited on the Checkout page's *Edit radios*, which checks
    for a shared MDC, and members add theirs on *My radios*. Who has a radio changes only through the Checkout page, so
    each move is logged."""
    list_display = ('__str__', 'owner', 'status', 'mdc', 'checkout', 'holder', 'notes')
    list_filter = ('status', 'checkout')
    search_fields = ('name', 'mdc', 'serial', 'manufacturer', 'radio_model')
    list_select_related = ('owner', 'holder')
    raw_id_fields = ('owner', 'transfer_to')
    readonly_fields = ('holder', 'since')

    def get_deleted_objects(self, objs, request):
        # Deleting a radio here is the deliberate way to take it and its logs away, listed on the confirmation page;
        # the logs still can't be deleted on their own, and Edit radios won't delete a radio with a log.
        deleted, counts, needed, protected = super().get_deleted_objects(objs, request)
        logs = {RadioChange._meta.verbose_name, RadioMove._meta.verbose_name}
        return deleted, counts, {name for name in needed if name not in logs}, protected


@admin.register(RadioChange)
class RadioChangeAdmin(ReadOnlyAdmin):
    """The member radio log, to read only: it can't be edited."""
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_select_related = ('radio', 'by', 'to')
    list_filter = ('kind',)


@admin.register(RadioMove)
class RadioMoveAdmin(ReadOnlyAdmin):
    """The radio log, to read only: it can't be edited."""
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_select_related = ('radio', 'by', 'to')
    list_filter = ('kind', 'radio')


admin.site.register(Superuser, SuperuserAdmin)
