"""Who may see another person's profile (``accounts.view_user`` on that person), beyond officers.

Whoever submitted, asked for or leads an event sees the others who did, and so do people of the same client, or of a
client associated with it (one step only). They open the profiles of people outside LNL: a member's needs
``accounts.view_member`` (``views.UserDetailView``). The rules work like those in ``events/perms.py``.
"""
from django.contrib.auth import get_user_model
from django.db.models import prefetch_related_objects
from permission.logics import PermissionLogic

from data.backends import in_order
from events.perms import AssocUsersCustomPermissionLogic, _kept
from helpers.challenges import MEMBER_ROLES, with_role


def may_open_profile(viewer, person, is_member=None):
    """Whether the profile of ``person`` opens for ``viewer``: yourself, anyone for someone with ``accounts.view_user``,
    a member for someone with ``accounts.view_member``, and anyone else for someone with ``accounts.view_user`` on them.
    The profile page and every link to it ask here. ``is_member`` is for a caller that already knows whether the person
    is a member. ``data.search.People.visible`` keeps the same rule as a queryset."""
    if viewer == person or viewer.has_perm('accounts.view_user'):
        return True
    if person.is_lnl if is_member is None else is_member:
        return viewer.has_perm('accounts.view_member')
    # The two rules for people of the same client walk the person's clients seven ways between them. Read here once,
    # they are also there for the profile page to list.
    prefetch_related_objects([person], 'orgowner', 'orgusers')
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
    members = get_user_model().objects.filter(with_role(*MEMBER_ROLES), pk__in=pks)
    return set(members.values_list('pk', flat=True)) | (pks & {viewer.pk})


class EventUserPermLogic(PermissionLogic):
    """People tied to the same event: whoever submitted it, is its contact or leads it, or is its LNL contact, sees the
    others but the LNL contact, and a 2012 event's crew. Having submitted it counts only for a viewer who is
    still a member (``events.perms.EventCreatorPermLogic``).

    So being an event's LNL contact lets someone see, and never be seen; a 2012 event's crew are seen, and see nobody
    by it. Leading means a crew chief's row on the event: someone only assigned to it is not tied to it. Someone signed
    out or deactivated sees nobody, and a deactivated person is still seen.

    The viewer's events are read once and kept on the viewer, as the event rules keep an event's rows
    (``events.perms._kept``): for the request, and read again once an events row has been saved or deleted. Each side
    is one query that reads every way by that column's own index, where one query joining them all read every
    event."""
    perms = ('accounts.view_user',)

    @staticmethod
    def events_of(user):
        """The events someone submitted, asked for or leads, 2012 ones included, with the two ways that count for one
        side only: each way by its name, as a query for the events' keys."""
        from events.models import BaseEvent, Event, Position
        events, old = BaseEvent.objects.non_polymorphic().order_by(), Event.objects.non_polymorphic().order_by()
        return {
            'submitted': events.filter(submitted_by=user).values_list('pk'),
            'contact': events.filter(contact=user).values_list('pk'),
            'chief': Position.objects.order_by().filter(
                person=user, tier='chief', event__isnull=False).values_list('event_id'),
            'crew_chief': old.filter(crew_chief=user).values_list('pk'),
            'lnl_contact': events.filter(lnl_contact=user).values_list('pk'),  # the viewer's side only
            'crew': old.filter(crew=user).values_list('pk'),  # the other person's side only
        }

    @staticmethod
    def _keys(first, *more):
        return {pk for pk, in first.union(*more)}

    def _mine(self, user_obj):
        """The keys of the events the viewer is tied to: their side of the rule. The ones they submitted count only
        while they are a member of LNL."""
        ways = self.events_of(user_obj)
        if not user_obj.is_lnl:
            del ways['submitted']
        del ways['crew']  # the other person's side only
        return self._keys(*ways.values())

    def has_perm(self, user_obj, perm, obj=None):
        if perm not in self.perms or obj is None or not user_obj.is_authenticated or not user_obj.is_active:
            return False
        mine = _kept(user_obj, 'profile events', lambda: self._mine(user_obj))
        if not mine:
            return False
        ways = self.events_of(obj)
        return not mine.isdisjoint(self._keys(
            ways['submitted'],
            ways['contact'],
            ways['chief'],
            ways['crew_chief'],
            ways['crew'],
        ))


class IntraOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of the same client."""
    field_name = ['orgusers__user_in_charge', 'orgowner__associated_users', 'orgusers__associated_users']
    perms = ('accounts.view_user',)


class AssocOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of a client associated with one of the person's clients. One step only, on purpose."""
    field_name = ['orgusers__associated_orgs__user_in_charge',
                  'orgowner__associated_orgs__user_in_charge',
                  'orgusers__associated_orgs__associated_users',
                  'orgowner__associated_orgs__associated_users']
    perms = ('accounts.view_user',)


# Asked in this order, the one that reads the least first.
PERMISSION_LOGICS = in_order((
    ('accounts.User', EventUserPermLogic()),
    ('accounts.User', IntraOrgPermLogic()),
    ('accounts.User', AssocOrgPermLogic()),
))
