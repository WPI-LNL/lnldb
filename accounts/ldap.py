"""Looking people up in WPI's LDAP directory. The people pickers use the Microsoft directory (``graph.py``) now;
this is still used by the ``scrape_ldap`` command and for student IDs."""
import subprocess

import ldap3

try:
    from django.contrib.auth import get_user_model
    from django.conf.settings import CCC_PASS
except:
    # Without the password the search runs anonymously and may return less.
    CCC_PASS = None

NAME_LENGTH = 30  # the length of User.first_name and last_name

server_pool = ldap3.ServerPool(('ldaps://admin.wpi.edu'), active=True, exhaust=True)


def get_ldap_settings():
    """Connection settings: read-only, bound as LNL's directory account when its password is set."""
    conn_args = {}
    conn_args['client_strategy'] = ldap3.SYNC
    conn_args['read_only'] = True
    conn_args['raise_exceptions'] = True
    if CCC_PASS:
        conn_args['user'] = 'wpieduPersonUUID=a7188b7da454ce4e2396e0e09abd3333,ou=People,dc=WPI,dc=EDU'  # LNL's directory account
        conn_args['password'] = CCC_PASS
    return conn_args


def fill_in_user(user):
    """Fill in a person's missing name, email and class year from LDAP. Doesn't save."""
    if user.first_name and user.last_name:
        return user
    conn_args = get_ldap_settings()

    with ldap3.Connection(server_pool, **conn_args) as conn:
        conn.search(search_base='ou=People,dc=wpi,dc=edu', search_filter=("(uid=%s)" % user.username), search_scope=ldap3.LEVEL, attributes=('givenName', 'sn', 'mail', 'wpieduPersonClass'), paged_size=1)
        resp = conn.response
    if len(resp):
        resp = resp[0]['attributes']
        if not user.first_name:
            user.first_name = resp.get('givenName', [''])[0][0:NAME_LENGTH - 1]
        if not user.last_name:
            user.last_name = resp.get('sn', [''])[0][0:NAME_LENGTH - 1]
        if not user.email:
            user.email = (resp.get('mail') or [None])[0] or user.username + "@wpi.edu"
        if not user.class_year:
            try:
                class_year = resp.get('wpieduPersonClass', [None])[0]
            except IndexError:
                class_year = None
            try:
                class_year = int(class_year)
            except (ValueError, TypeError):
                class_year = None
            if class_year:
                user.class_year = class_year
    return user


def get_student_id(username):
    """
    Obtain a user's Student ID number from the server (if tied into the WPI network).

    :param username: The user's username (WPI network username)
    :return: Student ID number
    """
    try:
        # A list, never a command line: a username is only text
        uid = subprocess.run(['id', '-u', '--', username], capture_output=True, text=True).stdout.strip()
        if uid not in ['', None]:
            return uid
    except:
        print('Unable to obtain id for ' + username)
    return None
