"""Get a scratch database ready for check_page: bring it up to this code and sign someone in.

check_page runs this in its own process. It prints one line of JSON: who was signed in, and the session cookie.
"""
import json
import sys

import django

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.core.management import call_command  # noqa: E402


def find_user(username):
    """The named user, or the first superuser when no name is given."""
    users = get_user_model().objects.filter(is_active=True)
    if username:
        user = users.filter(username=username).first()
        if user is None:
            sys.exit('There is no active user called %s in this database.' % username)
        return user
    user = users.filter(is_superuser=True).order_by('pk').first()
    if user is None:
        sys.exit('This database has no active superuser. Make one (manage.py createsuperuser) or name a user with --as.')
    return user


def main(username):
    """Migrate, sign the user in and print the cookie."""
    call_command('migrate', verbosity=0, interactive=False)
    if username == 'anonymous':
        print(json.dumps({'user': 'nobody (signed out)', 'cookie': None}))
        return
    user = find_user(username)
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.create()
    print(json.dumps({'user': user.get_username(), 'cookie': {'name': settings.SESSION_COOKIE_NAME,
                                                             'value': session.session_key}}))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '')
