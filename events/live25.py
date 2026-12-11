"""Looking up an event in 25Live, the university's room scheduler.

The site stores the reservation code people know (``reference_code``) and, for links, 25Live's own ID
(``event_id``), which only 25Live can turn the code into.
"""
import requests

SEARCH = 'https://25live.collegenet.com/25live/data/wpi/run/list/listdata.json'
#: Seconds to wait. Someone is waiting on the page, so a slow 25Live fails the lookup rather than holding them up.
TIMEOUT = 5


class LookupFailed(Exception):
    """25Live didn't answer in time, or not with anything we can read."""


def find_event_id(reference_code):
    """25Live's ID for a reservation code, or None if it knows no such code."""
    try:
        response = requests.get(SEARCH, timeout=TIMEOUT,
                                params={'compsubject': 'event', 'obj_cache_accl': 0, 'name': reference_code})
        rows = response.json()['rows']
        return int(rows[0]['contextId']) if rows else None
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as error:
        raise LookupFailed(str(error)) from error
