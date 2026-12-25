"""Who may see another person's profile (``accounts.view_user`` on that person), beyond officers.

Whoever submitted, asked for or leads an event sees the others who did, and so do people of the same client, or of a
client associated with it (one step only). They open the profiles of people outside LNL: a member's needs
``accounts.view_member`` (``views.UserDetailView``). The rules work like those in ``events/perms.py``.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from permission.logics import PermissionLogic

from events.perms import AssocUsersCustomPermissionLogic
from helpers.challenges import MEMBER_GROUPS


def may_open_profile(viewer, person, is_member=None):
    """Whether the profile of ``person`` opens for ``viewer``: yourself, anyone for someone with ``accounts.view_user``,
    a member for someone with ``accounts.view_member``, and anyone else for someone with ``accounts.view_user`` on them.
    The profile page and every link to it ask here. ``is_member`` is for a caller that already knows whether the person
    is a member. ``data.search.People.visible`` keeps the same rule as a queryset."""
    if viewer == person or viewer.has_perm('accounts.view_user'):
        return True
    if person.is_lnl if is_member is None else is_member:
        return viewer.has_perm('accounts.view_member')
    return viewer.has_perm('accounts.view_user', person)


def open_profiles(viewer, people):
    """The keys of those among ``people`` whose profile opens for ``viewer``, for a list that links names: everyone
    for ``accounts.view_user``, the members for ``accounts.view_member``, and the viewer themselves. It asks the
    database once however long the list is, so someone the viewer could open only through a shared event or client
    is left out, and their name is drawn without a link."""
    pks = {person.pk for person in people if person}
    if viewer.has_perm('accounts.view_user'):
        return pks
    if not viewer.has_perm('accounts.view_member'):
        return pks & {viewer.pk}
    members = get_user_model().objects.filter(pk__in=pks, groups__name__in=MEMBER_GROUPS)
    return set(members.values_list('pk', flat=True)) | (pks & {viewer.pk})


class EventUserPermLogic(PermissionLogic):
    """People tied to the same event: whoever submitted it, is its contact or leads it, or is its LNL contact, sees the
    others but the LNL contact, and a 2012 event's crew. Having submitted it counts only for someone who is still a member
    (``events.perms.EventCreatorPermLogic``)."""
    perms = ('accounts.view_user',)

    @staticmethod
    def events_of(user):
        """The events someone submitted, asked for or leads, 2012 ones included."""
        return Q(submitted_by=user) | EventUserPermLogic.asked_or_led(user)

    @staticmethod
    def asked_or_led(user):
        """The same without the ones they only submitted."""
        return Q(contact=user) | Q(positions__person=user, positions__tier='chief') \
            | Q(Event___crew_chief=user)

    def has_perm(self, user_obj, perm, obj=None):
        from events.models import BaseEvent
        if perm not in self.perms or obj is None or not user_obj.is_authenticated or not user_obj.is_active:
            return False
        theirs = BaseEvent.objects.filter(self.events_of(obj) | Q(Event___crew=obj))
        return BaseEvent.objects.filter(pk__in=theirs.values('pk')).filter(
            (self.events_of(user_obj) if user_obj.is_lnl else self.asked_or_led(user_obj))
            | Q(lnl_contact=user_obj)).exists()


class IntraOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of the same client."""
    field_name = ['orgusers__associated_users', 'orgowner__associated_users',
                  'orgusers__user_in_charge']
    perms = ('accounts.view_user',)


class AssocOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of a client associated with one of the person's clients. One step only, on purpose."""
    field_name = ['orgusers__associated_orgs__associated_users',
                  'orgowner__associated_orgs__associated_users',
                  'orgusers__associated_orgs__user_in_charge',
                  'orgowner__associated_orgs__user_in_charge']
    perms = ('accounts.view_user',)


PERMISSION_LOGICS = (
    ('accounts.User', EventUserPermLogic()),
    ('accounts.User', IntraOrgPermLogic()),
    ('accounts.User', AssocOrgPermLogic()),
)
