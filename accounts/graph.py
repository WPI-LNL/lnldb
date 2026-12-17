"""Looking people up in WPI's Microsoft directory (Graph API), for the people pickers. Used by
``accounts.lookups.UserLookup`` when nobody in the LNLDB matches."""
import functools
import logging

import requests
import msal

from django.contrib.auth import get_user_model
from django.conf import settings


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
    Microsoft refuses; the reason is printed."""
    result = None

    # account=None: the token is for the app, not for a signed-in person.
    app = _app()
    result = app.acquire_token_silent([settings.GRAPH_API_SCOPE], account=None)

    if not result:
        print("No suitable token exists in cache. Let's get a new one from AAD.")
        result = app.acquire_token_for_client(scopes=[settings.GRAPH_API_SCOPE])

    if "access_token" in result:
        return result['access_token']
    else:
        print(result.get("error"))
        print(result.get("error_description"))
        print(result.get("correlation_id"))  # Microsoft asks for this in bug reports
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
            '$select': 'givenName,surname,mail,mailNickname,employeeId,OnPremisesExtensionAttributes',
            #'$search': f'displayName:{q}'
            '$search': "\"displayName:" + q.replace('"', '') + "\""
        },
        timeout=10
    )
    return results

def search_or_create_users(q):
    """Search WPI's directory and make an account for each person found who doesn't have one yet, so they can be
    picked (as a client contact or a meeting attendee) before they ever log in. Finds nobody, and logs why, when the
    directory can't be asked."""
    objs = []
    try:
        answer = search_users(q)
        answer.raise_for_status()
        found = answer.json()["value"]
    except (OSError, ValueError, KeyError):  # what requests and msal raise, an answer that isn't JSON, or one with no list
        logger.exception("WPI's directory could not be searched")
        return objs
    for graph_u in found:
        if graph_u.get('givenName', '') is not None and graph_u.get('surname', '') is not None:
            try:
                # Graph only provides the final two digits of the class year
                class_year = int('20' + (graph_u.get('onPremisesExtensionAttributes') or {}).get('extensionAttribute2'))
            except (ValueError, TypeError):
                class_year = None
            given_name = graph_u.get('givenName', '')
            last_name = graph_u.get('surname', '')
            u, created = get_user_model().objects.get_or_create(
                username=graph_u['mailNickname'],
                defaults={
                    'email': graph_u.get('mail') or graph_u['mailNickname'] + "@wpi.edu",
                    'first_name': given_name,
                    'last_name': last_name,
                    'class_year': class_year,
                }
            )
            objs.append(u)
    return objs
