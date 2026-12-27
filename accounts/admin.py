"""Admin for people, groups, superusers, officer positions, radios and the two radio logs. People have no versions to go
back to: one would copy everything about a person at each sign-in, and outlive their account."""
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.contrib.admin.utils import unquote
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse

from events.models import CCReport, CrewAttendanceRecord, Event, Hours, Position
from helpers.admin import KeepsMixin, OneRowMixin, ReadOnlyAdmin, VersionAdmin
from helpers.challenges import SHARED_ROLES, missing_roles

from . import graph
from .acting import BEGAN, ENDED
from .models import User, GroupRole, MembershipSettings, Officer, ProfilePhoto, Radio, RadioChange, RadioMove


def who_crewed(people):
    """Those of a queryset of people who have been on a crew, by any record of it, old or new."""
    records = [Hours.objects.filter(user=OuterRef('pk')), Position.objects.filter(person=OuterRef('pk')),
               CrewAttendanceRecord.objects.filter(user=OuterRef('pk')), CCReport.objects.filter(crew_chief=OuterRef('pk')),
               Event.crew_chief.through.objects.filter(user=OuterRef('pk')),
               Event.crew.through.objects.filter(user=OuterRef('pk'))]
    found = Q()
    for rows in records:
        found |= Q(Exists(rows))
    return people.filter(found)


class MemberChangeForm(UserChangeForm):
    """A person's admin page, checking their WPI ID as the profile form does."""

    class Meta(UserChangeForm.Meta):
        model = User
        help_texts = {
            'is_active': "Untick when they leave for good. Nothing they did is lost.",
            'is_staff': "May open this admin site.",
            'groups': "What they are, and what they may do.",
            'mdc': "Their radio ID.",
            'away_exp': "When Away ends.",
            'locked': "They can't edit their own profile.",
            'onboarded': "They have been through the welcome pages.",
        }

    def clean_student_id(self):
        return graph.typed_wpi_id(self.instance, self.cleaned_data['student_id'])


class MemberAdmin(KeepsMixin, UserAdmin):
    """People in the admin. Superuser status and single permissions are read-only here; superusers change those on
    the Superusers page. Only a superuser adds someone here, changes a username, or changes or deletes a superuser.
    ``User.may_change_login`` says whose email anyone else may change, and ``User.may_set_password`` whose password.
    Groups and staff status take ``accounts.change_membership``, as groups do on the profile. Nobody who has crewed can be
    deleted, since the events' crews would lose them, nor someone who has acted as another person, since the log of it
    would go with them: they are deactivated instead."""
    form = MemberChangeForm
    instead = "Untick Active on their page instead: they can't log in, and their records stay."
    readonly_fields = ["is_superuser", "user_permissions", "deleting"]
    list_display = ('username', 'first_name', 'last_name', 'email', 'in_groups', 'class_year', 'is_active', 'is_staff')
    search_fields = ('username', 'first_name', 'last_name', 'nickname', 'email', 'student_id', 'mdc')
    filter_horizontal = autocomplete_fields = ('groups',)
    save_on_top = True

    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Name', {'fields': ('first_name', 'last_name', 'nickname', 'pronouns')}),
        ('Contact', {'fields': ('email', 'phone', 'addr', 'wpibox')}),
        ('Membership', {'fields': ('groups', 'class_year', 'student_id', 'mdc', 'away_exp', 'onboarded', 'locked')}),
        ('Access to the site', {'fields': ('is_active', 'deleting', 'is_staff', 'is_superuser', 'user_permissions')}),
        ('Dates', {'fields': ('last_login', 'date_joined')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups')

    def get_autocomplete_fields(self, request):
        """Typing a name asks the list of groups. Whoever changes memberships but may not see that list gets two boxes."""
        return self.autocomplete_fields if self.admin_site.get_model_admin(Group).has_view_permission(request) else ()

    @admin.display(description='Groups')
    def in_groups(self, person):
        return ', '.join(sorted(group.name for group in person.groups.all()))

    @admin.display(description='Deleting')
    def deleting(self, person):
        why = self.kept([person])
        return "Not possible. %s. Untick Active instead." % '. '.join(why) if why else "Possible: they have never crewed."

    def view_on_site(self, person):
        return reverse('accounts:detail', args=[person.pk])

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
        crewed = who_crewed(User.objects.filter(pk__in=[row.pk for row in rows]))
        return [*('%s has crewed' % person for person in crewed),
                *('%s: the log says they acted as someone else, and it would go with them' % person
                  for person in User.objects.filter(pk__in=acted))]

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
    list_filter = ("is_superuser", "is_staff")
    search_fields = MemberAdmin.search_fields
    ordering = ('-is_superuser', 'last_name', 'first_name')  # those with it first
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
class SiteGroupAdmin(KeepsMixin, VersionAdmin, GroupAdmin):
    """Groups, which only a superuser may add, change or delete: their permissions decide what everyone in them can do.
    Others with ``auth.change_group`` may look. The site finds a group by its role (``GroupRole``), so its name can
    change, and one with a role can't be deleted. Nor can one that a link or a section of Home is shown to: with no group
    left, everyone would see it."""
    list_display = ('name', 'site_roles', 'people')
    instead = "Give its roles to another group first, under Group roles, and take it off what is shown to it."

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(people=Count('user')).prefetch_related('roles')

    def kept(self, rows):
        return ['%s: %s "%s" is shown to it' % (group, shown._meta.verbose_name, shown) for group in rows
                for shown in (*group.quick_links.all(), *group.home_sections.all(),
                              *group.home_role_sections.all())]

    @admin.display(description='People', ordering='people')
    def people(self, group):
        return group.people

    @admin.display(description='Roles')
    def site_roles(self, group):
        return ', '.join(map(str, group.roles.all())) or None

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(GroupRole)
class GroupRoleAdmin(VersionAdmin):
    """Which group is Active, Officer and so on, changed in the list. For superusers, as groups are: a role decides who
    counts as an officer. A role that needs a group keeps its row, and only its group changes."""
    copies = False
    list_display = ('role', 'group')
    list_editable = ('group',)
    list_select_related = ('group',)
    actions = None

    def get_readonly_fields(self, request, obj=None):
        return ('role',) if obj else ()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        field.choices = list(field.choices)  # read once, not again for every row of the list
        return field

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm('auth.change_group')

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and (obj is None or obj.role in SHARED_ROLES)

    def changelist_view(self, request, extra_context=None):
        extra_context = {'list_help': "A group holds people and permissions. A role tells the site which group is which.",
                         **(extra_context or {})}
        gone = missing_roles()
        if gone and request.method == 'GET':
            self.message_user(request, 'No group is set as %s, so nobody counts as one. Add it here.' % ', '.join(gone),
                              messages.WARNING)
        return super().changelist_view(request, extra_context)


admin.site.register(User, MemberAdmin)


@admin.register(Officer)
class OfficerAdmin(VersionAdmin):
    """Officer positions and who holds each."""
    copies = False
    list_display = ('title', 'user', 'stands_in_for', 'order')
    list_editable = ('order',)
    list_select_related = ('user', 'stands_in_for')
    ordering = ('order', 'title')
    search_fields = ('title', 'user__first_name', 'user__last_name', 'user__nickname')
    autocomplete_fields = ('user', 'stands_in_for')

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
    fieldsets = (
        ('To become Active', {'fields': ('activation_events', 'activation_meetings', 'activation_weeks',
                                         'activation_level')}),
        ('To stay Active', {'fields': ('inactive_hours', 'inactive_meetings', 'meeting_type', 'inactive_weeks')}),
    )


@admin.register(Radio)
class RadioAdmin(VersionAdmin):
    """Every radio, LNL's own and members'. LNL's are usually edited on the Checkout page's *Edit radios*, which checks
    for a shared MDC, and members add theirs on *My radios*. Who has a radio changes only through the Checkout page, so
    each move is logged."""
    list_display = ('__str__', 'owner', 'status', 'mdc', 'checkout', 'holder', 'notes')
    list_filter = ('status', 'checkout')
    search_fields = ('name', 'mdc', 'serial', 'manufacturer', 'radio_model', 'owner__first_name', 'owner__last_name',
                     'holder__first_name', 'holder__last_name')
    list_select_related = ('owner', 'holder')
    autocomplete_fields = ('owner', 'transfer_to')
    readonly_fields = ('holder', 'since')
    not_copied = ('serial', 'transfer_to', 'needs_help')
    fieldsets = (
        (None, {'fields': ('name', 'status', 'notes')}),
        ("LNL's own", {'fields': ('mdc', 'checkout', 'holder', 'since')}),
        ("A member's", {'fields': ('owner', 'transfer_to', 'needs_help')}),
        ('The radio itself', {'fields': ('manufacturer', 'radio_model', 'serial')}),
    )

    def get_deleted_objects(self, objs, request):
        # Deleting a radio here is the deliberate way to take it and its logs away, listed on the confirmation page;
        # the logs still can't be deleted on their own, and Edit radios won't delete a radio with a log.
        deleted, counts, needed, protected = super().get_deleted_objects(objs, request)
        logs = {RadioChange._meta.verbose_name, RadioMove._meta.verbose_name}
        return deleted, counts, {name for name in needed if name not in logs}, protected


LOG_SEARCH = ('radio__name', 'radio__manufacturer', 'radio__radio_model', 'by__first_name', 'by__last_name',
              'to__first_name', 'to__last_name')


@admin.register(RadioChange)
class RadioChangeAdmin(ReadOnlyAdmin):
    """The member radio log, to read only: it can't be edited."""
    search_fields = LOG_SEARCH
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_select_related = ('radio', 'by', 'to')
    list_filter = ('kind',)


@admin.register(RadioMove)
class RadioMoveAdmin(ReadOnlyAdmin):
    """The radio log, to read only: it can't be edited."""
    search_fields = LOG_SEARCH
    list_display = ('on', 'kind', 'radio', 'by', 'to')
    list_select_related = ('radio', 'by', 'to')
    list_filter = ('kind', 'radio')


admin.site.register(Superuser, SuperuserAdmin)
