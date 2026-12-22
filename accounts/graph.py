"""Looking people up in WPI's Microsoft directory (Graph API): for the people pickers, used by
``accounts.lookups.UserLookup`` when nobody in the LNLDB matches, and for each person's WPI ID, which the directory
keeps as ``employeeId`` (``fill_wpi_id``, run when a WPI login makes a new account)."""
import functools
import hashlib
import logging
import re

import requests
import msal

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .ldap import get_student_id


logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=None)
def _app():
    """The LNLDB as Microsoft knows it. Made when first needed: making it asks Microsoft's sign-in service, and the site
    has to start when that can't be reached."""
    return msal.ConfidentialClientApplication(
        settings.GRAPH_API_CLIENT_ID, authority=settings.GRAPH_API_AUTHORITY,
        client_credential=settings.GRAPH_API_SECRET,
    )


def acquire_graph_access_token():
    """A Microsoft Graph token for the LNLDB itself (not for a person), from the cache or a new one. None if
    Microsoft refuses; the reason is logged."""
    # account=None: the token is for the app, not for a signed-in person.
    app = _app()
    result = app.acquire_token_silent([settings.GRAPH_API_SCOPE], account=None)

    if not result:
        result = app.acquire_token_for_client(scopes=[settings.GRAPH_API_SCOPE])

    if "access_token" in result:
        return result['access_token']
    # Microsoft asks for the correlation id in bug reports.
    logger.error("Microsoft refused a Graph token: %s: %s (correlation id %s)", result.get("error"),
                 result.get("error_description"), result.get("correlation_id"))
    return None


def search_users(q):
    """Search WPI's directory (Microsoft Graph) by display name."""
    token = acquire_graph_access_token()
    results = requests.get(
        settings.GRAPH_API_ENDPOINT,
        headers={
            'Authorization': f'Bearer {token}',
            'ConsistencyLevel': 'eventual'
        },
        params={
            '$select': 'givenName,surname,mail,onPremisesSamAccountName,employeeId,OnPremisesExtensionAttributes',
            '$search': "\"displayName:" + q.replace('"', '') + "\""
        },
        timeout=10
    )
    return results


def search_or_create_users(q):
    """Search WPI's directory and make an account for each person found who doesn't have one yet, so they can be
    picked (as a client contact or a meeting attendee) before they ever log in. The account's username is the
    directory's ``onPremisesSamAccountName``, as a WPI login's is, so their first login finds it; someone without one
    can't log in through WPI and is left out. Finds nobody, and logs why, when the directory can't be asked. A search
    that found nobody is remembered for five minutes, so the same miss doesn't make the next request wait again."""
    objs = []
    missed = 'graph-miss-' + hashlib.sha1(q.strip().lower().encode()).hexdigest()
    if cache.get(missed):
        return objs
    try:
        answer = search_users(q)
        answer.raise_for_status()
        found = answer.json()["value"]
    except (OSError, ValueError, KeyError):  # what requests and msal raise, an answer that isn't JSON, or one with no list
        logger.exception("WPI's directory could not be searched")
        return objs
    for graph_u in found:
        username = graph_u.get('onPremisesSamAccountName')
        if username and graph_u.get('givenName', '') is not None and graph_u.get('surname', '') is not None:
            try:
                # Graph only provides the final two digits of the class year
                class_year = int('20' + (graph_u.get('onPremisesExtensionAttributes') or {}).get('extensionAttribute2'))
                if class_year > timezone.localdate().year + 6:  # the furthest ahead User.clean allows
                    class_year -= 100
            except (ValueError, TypeError):
                class_year = None
            given_name = graph_u.get('givenName', '')
            last_name = graph_u.get('surname', '')
            u, created = get_user_model().objects.get_or_create(
                username__iexact=username,  # as the WPI login finds an account
                defaults={
                    'username': username,
                    'email': graph_u.get('mail') or username + "@wpi.edu",
                    'first_name': given_name,
                    'last_name': last_name,
                    'class_year': class_year,
                    'password': make_password(None),  # they log in with WPI
                }
            )
            if created:  # an existing account with this username may not be this person
                _keep_wpi_id(u, wpi_id(graph_u.get('employeeId')))
            objs.append(u)
    if not objs:
        cache.add(missed, 1, 300)
    return objs


def wpi_id(value):
    """A WPI ID as the LNLDB stores it (a number), from the directory's ``employeeId``, or None if it isn't one: blank,
    anything but the digits 0 to 9, or more than nine of them."""
    value = str(value or '').strip()
    return int(value) if re.fullmatch('[0-9]{1,9}', value) and int(value) > 0 else None


def taken(user, number):
    """Whether another account already has this WPI ID. A card swipe finds people by it, so two can't share one."""
    return get_user_model().objects.filter(student_id=number).exclude(pk=user.pk).exists()


def typed_wpi_id(user, typed):
    """A WPI ID typed into a form for this person, as the LNLDB stores it, or None when left blank. Refuses one that
    isn't an ID or is on another account. The one they already have always passes, so the rest of the form saves."""
    if not typed:
        return None
    number = wpi_id(typed)
    if number is None:
        raise ValidationError("A WPI ID is digits only, nine at most.")
    if number != user.student_id and taken(user, number):
        raise ValidationError("That WPI ID is already on another account. Ask an officer to correct it.")
    return number


def wpi_id_for_form(user, typed, lookup=True):
    """``typed_wpi_id``, and when it is left blank the ID WPI's servers have for them, if ``SYNC_STUDENT_ID`` is on,
    ``lookup`` allows it and no other account has that ID. The profile form and the new member wizard both ask this."""
    number = typed_wpi_id(user, typed)
    if not number and lookup and settings.SYNC_STUDENT_ID:
        found = wpi_id(get_student_id(user.username))
        if found and not taken(user, found):
            return found
    return number


def _keep_wpi_id(user, number):
    """Fill in a person's WPI ID when they have none. One they have is never changed here."""
    if number and not user.student_id:
        if taken(user, number):
            logger.warning("WPI ID for %s is already on another account; left blank", user.username)
            return
        user.student_id = number
        user.save(update_fields=['student_id'])


def employee_id(username):
    """The WPI ID the directory has for a username, or None. A WPI login's username is the directory's
    ``onPremisesSamAccountName`` (the ``username`` claim on Entra's single sign-on app)."""
    if not settings.GRAPH_API_ENDPOINT:
        return None
    answer = requests.get(
        settings.GRAPH_API_ENDPOINT,
        # Filtering on onPremisesSamAccountName is one of Graph's advanced queries, which need these two
        headers={'Authorization': f'Bearer {acquire_graph_access_token()}', 'ConsistencyLevel': 'eventual'},
        params={'$select': 'employeeId', '$count': 'true',
                '$filter': "onPremisesSamAccountName eq '%s'" % username.replace("'", "''")},
        timeout=5,
    )
    answer.raise_for_status()
    found = answer.json()['value']
    return wpi_id(found[0].get('employeeId')) if len(found) == 1 else None


def fill_wpi_id(identity):
    """When a WPI login makes a new account (``SAML2_AUTH`` ``TRIGGER.CREATE_USER``), fill in its WPI ID from the
    directory, once. Accounts made before come from ``import_wpi_ids``. Never stops the login."""
    try:
        # Its own transaction: the login runs in one, and a failed save here would break the rest of it
        with transaction.atomic():
            user = get_user_model().objects.filter(username__iexact=identity.get('username')).first()
            if user is not None and not user.student_id:
                _keep_wpi_id(user, employee_id(user.username))
    except Exception:  # the directory, the network or the database; the person still signs in
        logger.exception("WPI ID could not be read from the directory")


def everyone():
    """Every person in WPI's directory, with what ``import_wpi_ids`` matches on and their ``employeeId``, a page of 999
    at a time. Raises if the directory can't be read, since a run with half the directory would be wrong."""
    headers = {'Authorization': f'Bearer {acquire_graph_access_token()}'}
    address, params = settings.GRAPH_API_ENDPOINT, {
        '$select': 'onPremisesSamAccountName,mailNickname,mail,givenName,surname,employeeId', '$top': '999'}
    found = []
    while address:
        answer = requests.get(address, headers=headers, params=params, timeout=60)
        answer.raise_for_status()
        page = answer.json()
        found.extend(page['value'])
        address, params = page.get('@odata.nextLink'), None  # the next page's address carries its own query
    return found
