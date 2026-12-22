"""Quick checks on who someone is."""

#: The groups that make someone an LNL member. Anyone in none of them is a client or unaffiliated.
MEMBER_GROUPS = ('Alumni', 'Active', 'Officer', 'Associate', 'Away', 'Inactive')


def in_group(user, *names):
    """Whether they are in any of these groups. It reads all their groups, so once a page has prefetched them (the menus
    do, for whoever is signed in) every such question is answered without another query."""
    return any(group.name in names for group in user.groups.all())


def is_officer(user):
    """True if the person is in the Officer group."""
    return bool(user) and in_group(user, 'Officer')


def is_officer_or_superuser(user):
    """An officer, or a site admin who may not be in the Officer group."""
    return bool(user and user.is_authenticated and (user.is_superuser or is_officer(user)))
