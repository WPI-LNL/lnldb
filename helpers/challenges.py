"""Quick checks on who someone is."""


def is_officer(user):
    """True if the person is in the Officer group."""
    if user:
        return user.groups.filter(name="Officer").count() != 0
    else:
        return False


def is_officer_or_superuser(user):
    """An officer, or a site admin who may not be in the Officer group."""
    return bool(user and user.is_authenticated and (user.is_superuser or is_officer(user)))
