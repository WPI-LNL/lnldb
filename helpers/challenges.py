"""Quick checks on who someone is."""


def is_officer(user):
    """True if the person is in the Officer group."""
    if user:
        return user.groups.filter(name="Officer").count() != 0
    else:
        return False
