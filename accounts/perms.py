"""Who may see another person's profile (``accounts.view_user`` on that person), beyond officers.

Whoever submitted, asked for or leads an event sees the others who did, and so do people of the same client, or of a
client associated with it (one step only). They open the profiles of people outside LNL: a member's needs
``accounts.view_member`` (``views.UserDetailView``). The rules work like those in ``events/perms.py``.
"""
from django.db.models import Q
from permission.logics import PermissionLogic

from events.perms import AssocUsersCustomPermissionLogic


class EventUserPermLogic(PermissionLogic):
    """People tied to the same event: whoever submitted it, is its contact or leads it, or is its LNL contact, sees the
    others but the LNL contact, and a 2012 event's crew."""
    perms = ('accounts.view_user',)

    @staticmethod
    def events_of(user):
        """The events someone submitted, asked for or leads, 2012 ones included."""
        return Q(submitted_by=user) | Q(contact=user) | Q(positions__person=user, positions__tier='chief') \
            | Q(Event___crew_chief=user)

    def has_perm(self, user_obj, perm, obj=None):
        from events.models import BaseEvent
        if perm not in self.perms or obj is None or not user_obj.is_authenticated or not user_obj.is_active:
            return False
        theirs = BaseEvent.objects.filter(self.events_of(obj) | Q(Event___crew=obj))
        return BaseEvent.objects.filter(pk__in=theirs.values('pk')).filter(
            self.events_of(user_obj) | Q(lnl_contact=user_obj)).exists()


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
