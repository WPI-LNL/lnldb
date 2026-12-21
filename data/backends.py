"""``PermissionShimBackend``: makes a global permission count for every object.

Django's own ``ModelBackend`` answers ``user.has_perm('events.x')`` but says no to ``user.has_perm('events.x', event)``,
because it has no object rules. django-permission's backend answers the object form from ``*/perms.py``. This shim sits
between them in ``AUTHENTICATION_BACKENDS``: asked about an object, it answers with the global permission. So an
officer with ``events.edit_event_text`` passes ``has_perm('events.edit_event_text', event)`` for any event, and a crew
chief without it passes only for their own events.
"""


class PermissionShimBackend:
    """See the top of this file."""

    def has_perm(self, user, perm, obj=None):
        """For an object, the user's global permission; without one, nothing (ModelBackend answers that)."""
        return obj is not None and user.has_perm(perm)

    def has_module_perms(self, user_obj, app_label):
        return False

    def authenticate(self, request, **credentials):
        """Never logs anyone in; this backend only answers permission checks."""
        return None
