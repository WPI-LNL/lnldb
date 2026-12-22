"""What ``AUTHENTICATION_BACKENDS`` adds to Django: a limit on wrong passwords, and permissions on objects.

``SignInLimitBackend`` refuses a sign-in after too many wrong passwords. It covers every page with a password box
(``/login/``, ``/local/login/`` and the admin's), because they all ask the backends. Signing in through Microsoft doesn't.

``PermissionShimBackend`` makes a global permission count for every object. Django's own ``ModelBackend`` answers
``user.has_perm('events.x')`` but says no to ``user.has_perm('events.x', event)``, because it has no object rules.
django-permission's backend answers the object form from ``*/perms.py``. This shim sits between them in
``AUTHENTICATION_BACKENDS``: asked about an object, it answers with the global permission. So an officer with
``events.edit_event_text`` passes ``has_perm('events.edit_event_text', event)`` for any event, and a crew chief without
it passes only for their own events.
"""
import hashlib
import unicodedata

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_login_failed
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.dispatch import receiver

#: How many tries one address has for one name, and the seconds they are counted over.
TRIES, TRIES_WITHIN = 10, 15 * 60
WAIT = "Too many tries. Wait 15 minutes, then try again."


def _tries_key(what, request, name):
    # Without case or accents, as MySQL matches a username
    name = unicodedata.normalize('NFKD', str(name)).encode('ascii', 'ignore').decode().lower()
    typed = '%s %s %s' % (what, request.META.get('REMOTE_ADDR'), name)
    return 'tries-' + hashlib.sha256(typed.encode()).hexdigest()


def count_try(what, request, name):
    """Count a try at ``what`` (``login`` or ``reset``) for a username or email. Counted by name and address together, so
    nobody can use up someone else's."""
    # shortcut: the cache is one per server process, so each process counts its own; a shared cache would count them all
    key = _tries_key(what, request, name)
    cache.add(key, 0, TRIES_WITHIN)
    cache.incr(key)


def too_many_tries(what, request, name):
    return cache.get(_tries_key(what, request, name), 0) >= TRIES


class SignInLimitBackend(ModelBackend):
    """Stops a sign-in with ``WAIT`` on the form, and leaves checking the password to ``ModelBackend``, the next one. It is
    a ``ModelBackend`` too because Microsoft's sign-in gives people the first backend, which then has to know them."""

    def authenticate(self, request, username=None, **credentials):
        if request and username and too_many_tries('login', request, username):
            raise ValidationError(WAIT, code='too_many_tries')


@receiver(user_login_failed)
def count_wrong_password(sender, credentials, request=None, **kwargs):
    if request and credentials.get('username'):
        count_try('login', request, credentials['username'])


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
