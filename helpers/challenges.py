"""Quick checks on who someone is.

The site asks for a group by its **role**, never by its name: ``accounts.GroupRole``, edited in the admin, says which
group is Active, Officer and so on, so a group can be renamed freely. Ask ``has_role`` about a person whose groups may
be loaded already, and ``with_role`` in a query. A role with no group is nobody's: both say no."""
import time

from django.db.models import Q, TextChoices


class Role(TextChoices):
    """What the site needs a group for. The label is also the name of the group that takes the role by itself, when it
    is made while no group has the role (``accounts.models.GroupRole.take_up``)."""
    ACTIVE = 'active', 'Active'
    OFFICER = 'officer', 'Officer'
    ASSOCIATE = 'associate', 'Associate'
    AWAY = 'away', 'Away'
    INACTIVE = 'inactive', 'Inactive'
    ALUMNI = 'alumni', 'Alumni'
    REPEATER_MANAGER = 'repeater-manager', 'Repeater Manager'
    FACILITIES_LIAISON = 'facilities-liaison', 'Facilities Liaison'
    AUTHORIZED_CALLER = 'authorized-caller', 'Authorized Caller'


#: The roles that make someone an LNL member. Anyone with none of them is a client or unaffiliated.
MEMBER_ROLES = (Role.ACTIVE, Role.OFFICER, Role.ASSOCIATE, Role.AWAY, Role.INACTIVE, Role.ALUMNI)
#: The roles several groups can have, or none: the two lists Campus Police read. Each of the others needs one group.
SHARED_ROLES = (Role.FACILITIES_LIAISON, Role.AUTHORIZED_CALLER)

#: How long, in seconds, a worker trusts its copy of which group has which role. The one that saves a change drops its
#: copy at once (``accounts/apps.py``); the others follow within this. Who is in a group is always read fresh.
ROLE_SECONDS = 60
_kept = None


def _roles():
    """The pks of each role's groups, by role. Kept, so that asking costs a page no query."""
    global _kept
    kept = _kept
    if kept is None or time.monotonic() - kept[0] >= ROLE_SECONDS:
        from accounts.models import GroupRole
        groups = {}
        for role, group in GroupRole.objects.values_list('role', 'group'):
            groups.setdefault(role, set()).add(group)
        kept = _kept = (time.monotonic(), groups)
    return kept[1]


def forget_roles(**kwargs):
    """Drop the kept copy. A signal handler: a group or a role was saved or deleted."""
    global _kept
    _kept = None


def missing_roles(*roles):
    """The names of those of ``roles`` (all that need a group, when none are given) that no group has."""
    return [Role(role).label for role in roles or Role if role not in SHARED_ROLES and not _roles().get(role)]


def any_has_role(groups, *roles):
    """Whether any of these groups has any of these roles."""
    kept = _roles()
    return any(group.pk in kept.get(role, ()) for group in groups for role in roles)


def has_role(user, *roles):
    """Whether they are in a group with any of these roles. It reads all their groups, so once a page has prefetched
    them (the menus do, for whoever is signed in) every such question is answered without another query."""
    return any_has_role(user.groups.all(), *roles)


def with_role(*roles, path=''):
    """Only people in a group with any of these roles, as a filter. ``path`` leads from the rows to the person, as in
    ``still_here``. With several roles someone can come up once for each, so add ``distinct()``."""
    return Q(**{path + 'groups__roles__role__in': roles})


def still_here(path=''):
    """Only people whose account isn't deactivated, as a filter. ``path`` leads from the rows to the person, such as
    ``person__``. Everything that counts, offers or tells people asks it, whatever groups they are still in. A record of
    the past, such as who came to an old meeting, doesn't."""
    return Q(**{path + 'is_active': True})


def is_officer(user):
    """True if the person is in the Officer group."""
    return bool(user) and has_role(user, Role.OFFICER)


def is_officer_or_superuser(user):
    """An officer, or a site admin who may not be in the Officer group."""
    return bool(user and user.is_authenticated and (user.is_superuser or is_officer(user)))
