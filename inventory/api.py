"""A client for Snipe-IT, where LNL's equipment lives. Nothing calls it now; it is kept so checkout and checkin can
be rebuilt on it (see the root CLAUDE.md). Uses ``SNIPE_URL`` and ``SNIPE_API_KEY``."""
import json
import re
from urllib.parse import quote

import requests
from django.conf import settings

# Snipe-IT's API reference: https://snipe-it.readme.io/reference/api-overview

#: How many seconds to wait for Snipe, so a page built on this can't hang on it.
TIMEOUT = 5


def api_request(method, endpoint, data=None):
    """
    Send a request to Snipe and return its answer as a dict. ``method`` is GET, POST, PUT, PATCH or DELETE,
    ``endpoint`` starts with ``/`` (such as ``/users`` or ``/accessories/1``), and ``data`` is the JSON to send, if any.
    The address is ``SNIPE_URL`` + ``api/v1`` + ``endpoint``, with one slash after ``SNIPE_URL`` whether it ends with one
    or not.

    The answer always has ``status``: ``OK`` with what Snipe sent, or ``error`` with ``messages`` when a setting is
    missing, Snipe can't be reached within ``TIMEOUT``, it answers anything but 200 or something that isn't its JSON,
    or it says so itself. Nothing is raised for those.
    """

    if not settings.SNIPE_URL:
        return {"status": "error", "messages": "SNIPE_URL is not set"}
    if not settings.SNIPE_API_KEY:
        return {"status": "error", "messages": "SNIPE_API_KEY is not set"}

    try:
        response = requests.request(method, '%s/api/v1%s' % (settings.SNIPE_URL.rstrip('/'), endpoint), json=data, headers={
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'Authorization': "Bearer %s" % settings.SNIPE_API_KEY
        }, timeout=TIMEOUT)
    except requests.RequestException:
        return {"status": "error", "messages": "Snipe could not be reached"}

    if response.status_code == 200:
        try:
            data = json.loads(response.text)
        except ValueError:
            data = None
        if not isinstance(data, dict):  # a sign-in page, or anything else that isn't Snipe's API
            return {"status": "error", "messages": "Snipe's answer could not be read"}
        if data.get('status', 'OK') == 'error':
            return data
        data['status'] = 'OK'
        return data
    else:
        return {"status": "error", "messages": "An unknown error occurred - Error %s" % response.status_code}


def all_rows(endpoint):
    """Every row of a list, which Snipe gives a page at a time with ``total`` saying how many there are: the rows, or
    Snipe's error if any page gives one."""
    rows = []
    while True:
        response = api_request('GET', '%s%soffset=%d' % (endpoint, '&' if '?' in endpoint else '?', len(rows)))
        if response['status'] != 'OK':
            return response
        page = response.get('rows') or []
        rows += page
        if not page or len(rows) >= (response.get('total') or 0):
            return rows


def load_rental_clients():
    """The users in Snipe's rental group (rental clients) as ``(id, name)`` pairs, or None when Snipe gives an
    error."""

    rows = all_rows('/users?group_id=3')  # 3 is the rental clients group in LNL's Snipe-IT
    return [(user['id'], user['name']) for user in rows] if isinstance(rows, list) else None


def get_item_info(tag):
    """Details of an item in LNL's inventory, an asset or an accessory, by its asset tag (a string): Snipe's answer
    with ``resource_type`` (``asset`` or ``accessory``) and ``rental_cost`` added. A tag starting ``LNLACC`` is an
    accessory, whose number is its Snipe ID and whose rental cost is kept in its order number. An asset's is its
    ``Rental Price`` custom field. An accessory Snipe gives an error for comes back as that error, without them, and a
    tag of nothing but dots is an error without asking Snipe."""

    if not str(tag).strip('.'):  # nothing, or only dots, which an address folds into the part before it
        return {"status": "error", "messages": "That is not an asset tag"}
    match = re.match('LNLACC([0-9]+)', str(tag))
    if match:
        # Item is an accessory
        item_id = match.group(1)
        response = api_request('GET', '/accessories/%s' % item_id)
        if response['status'] == "OK":
            response['resource_type'] = "accessory"
            response['asset_tag'] = "LNLACC" + str(response.get('id', ""))
            response['rental_cost'] = response.get('order_number') or "0"  # one with no order number rents for nothing
    else:
        # Item is an asset
        response = api_request('GET', '/hardware/bytag/%s' % quote(str(tag), safe=''))
        response['resource_type'] = "asset"
        rental_price = "0"
        try:
            rental_price = response['custom_fields']['Rental Price']['value']
            if rental_price in [None, ""]:
                rental_price = "0"
        except (KeyError, TypeError):  # an error, or an asset with no rental price
            pass
        response['rental_cost'] = rental_price
    return response


def checkout(item_id, renter_id, accessory=False):
    """
    Check an asset or accessory out to a user, by their Snipe IDs, and return the response. ``accessory`` must be True
    for an accessory.
    """

    if accessory:
        return api_request('POST', '/accessories/%d/checkout' % int(item_id), {'assigned_to': renter_id})
    else:
        return api_request('POST', '/hardware/%d/checkout' % int(item_id), {'checkout_to_type': 'user',
                                                                       'assigned_user': renter_id})


def checkedout(tag):
    """Who an accessory is checked out to (its active rentals), by its asset tag (a string starting ``LNLACC``):
    Snipe's rows, or its error. Raises ``ValueError`` for any other tag."""

    match = re.match('LNLACC([0-9]+)', str(tag))
    if not match:
        raise ValueError('This method only works with accessories. Asset tag should start with "LNLACC"')
    return all_rows('/accessories/%s/checkedout' % match.group(1))


def checkin(identifier, accessory=False):
    """
    Check an asset or accessory back in, and return the response. ``identifier`` is the asset's Snipe ID, or for an
    accessory the ID of that checkout (the accessory and user together). ``accessory`` must be True for an accessory.
    """

    if accessory:
        return api_request('POST', '/accessories/%d/checkin' % int(identifier))
    else:
        return api_request('POST', '/hardware/%d/checkin' % int(identifier))
