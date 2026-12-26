"""What ``AUTHENTICATION_BACKENDS`` adds to Django: a limit on wrong passwords, and permissions on objects.

``SignInLimitBackend`` refuses a sign-in after too many wrong passwords. It covers every page with a password box
(``/login/``, ``/local/login/`` and the admin's), because they all ask the backends. Signing in through Microsoft doesn't.

``PermissionShimBackend`` makes a global permission count for every object. Django's own ``ModelBackend`` answers
``user.has_perm('events.x')`` but says no to ``user.has_perm('events.x', event)``, because it has no object rules.
django-permission's backend answers the object form from ``*/perms.py``. This shim sits between them in
``AUTHENTICATION_BACKENDS``: asked about an object, it answers with the global permission. So an officer with
``events.edit_event_text`` passes ``has_perm('events.edit_event_text', event)`` for any event, and a crew chief without
it passes only for their own events. The shim also keeps a permission's rules to objects of the permission's own model.

``in_order`` has the rules asked in the order ``*/perms.py`` lists them, cheapest first.
"""
import hashlib
import unicodedata

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_login_failed
from django.core.cache import caches
from django.core.exceptions import PermissionDenied, ValidationError
from django.dispatch import receiver
from permission.utils.handlers import registry

#: How many tries one address has for one name, and the seconds they are counted over.
TRIES, TRIES_WITHIN = 10, 15 * 60
WAIT = "Too many tries. Wait 15 minutes, then try again."


def _tries_key(what, request, name):
    # Without case or accents, as MySQL matches a username
    name = unicodedata.normalize('NFKD', str(name)).encode('ascii', 'ignore').decode().lower()
    typed = '%s %s %s' % (what, request.META.get('REMOTE_ADDR'), name)
    return 'tries-' + hashlib.sha256(typed.encode()).hexdigest()


def _counts():
    """Where tries are counted: a cache of their own (``CACHES`` in the settings), so nothing else the site keeps can
    push a count out. The shared one where a settings file has none."""
    return caches['tries'] if 'tries' in settings.CACHES else caches['default']


def count_try(what, request, name):
    """Count a try at ``what`` (``login`` or ``reset``) for a username or email. Counted by name and address together, so
    nobody can use up someone else's."""
    # shortcut: the cache is one per server process, so each process counts its own; a shared cache would count them all
    key = _tries_key(what, request, name)
    counts = _counts()
    counts.add(key, 0, TRIES_WITHIN)
    try:
        counts.incr(key)
    except ValueError:  # the count ran out between the two lines
        counts.set(key, 1, TRIES_WITHIN)


def too_many_tries(what, request, name):
    return _counts().get(_tries_key(what, request, name), 0) >= TRIES


def _signs_in_as(name):
    """The username of the account a typed name signs in to, or the name as typed when it is nobody's. The database
    decides which spellings are one name (MySQL takes more letters for each other than ``_tries_key`` can know), so
    every spelling of one account's name shares one count."""
    accounts = get_user_model()._default_manager
    try:
        return accounts.get_by_natural_key(name).get_username()
    except get_user_model().DoesNotExist:
        return name


class SignInLimitBackend(ModelBackend):
    """Stops a sign-in with ``WAIT`` on the form, and leaves checking the password to ``ModelBackend``, the next one. It is
    a ``ModelBackend`` too because Microsoft's sign-in gives people the first backend, which then has to know them."""

    def authenticate(self, request, username=None, **credentials):
        if request and username and too_many_tries('login', request, _signs_in_as(username)):
            raise ValidationError(WAIT, code='too_many_tries')


@receiver(user_login_failed)
def count_wrong_password(sender, credentials, request=None, **kwargs):
    if request and credentials.get('username'):
        count_try('login', request, _signs_in_as(credentials['username']))


class _InOrder(dict):
    """A model's rules in the order they were added. django-permission keeps them in a set, whose order differs from one
    server process to the next, and so did what a page cost."""
    add = dict.setdefault


def in_order(logics):
    """Has the rules in a ``PERMISSION_LOGICS`` asked in the order it lists them, in every process. The first one that says
    yes ends the question, so list the ones that ask the database least first. Returns it."""
    for name, _ in logics:
        model = apps.get_model(name)
        if not hasattr(model, '_permission_logics'):
            model._permission_logics = _InOrder()
    return logics


class PermissionShimBackend:
    """See the top of this file."""

    def has_perm(self, user, perm, obj=None):
        """For an object, the user's global permission; without one, nothing (ModelBackend answers that). A permission
        with object rules is a permission on one model, and asked of any other kind of object the rules are never
        reached: they would read the wrong object, and the answers they keep for a request are told apart by the
        object's key alone."""
        if obj is None:
            return False
        if user.has_perm(perm):
            return True
        rules = [handler for handler in registry.get_handlers() if perm in handler.get_supported_permissions()]
        if rules and all(handler.model and not isinstance(obj, handler.model) for handler in rules):
            raise PermissionDenied  # ends the question: no backend after this one is asked
        return False

    def has_module_perms(self, user_obj, app_label):
        return False

    def authenticate(self, request, **credentials):
        """Never logs anyone in; this backend only answers permission checks."""
        return None
