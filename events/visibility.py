"""Who can see an event.

Each event has a visibility, and this module is the only place that reads it. Lists, calendars, feeds, search, the API
and the event page all ask here, so one rule decides everywhere:

- **Public**: anyone, including the website's API and the public calendar.
- **Members**: people signed in who can see events (``events.view_events``).
- **Involved**: the event's crew, its client and contact, and officers.
- **Officers**: officers. Every event starts here, until it is confirmed.

Officers means ``events.view_hidden_event``. Whatever the visibility, the people tied to an event (``events/perms.py``)
still see it on its own page and on their ``/my/`` pages; visibility decides who else does.
"""
from django.db import models

from events.states import OFF


class Visibility(models.TextChoices):
    """Who finds an event, from most people to fewest. The module says what each one means."""
    PUBLIC = 'public', 'Public'
    MEMBERS = 'members', 'Members'
    INVOLVED = 'involved', 'Involved only'
    OFFICERS = 'officers', 'Officers only'


#: What any member who can see events finds in lists, calendars and search.
LISTED = (Visibility.PUBLIC, Visibility.MEMBERS)


def visible_to(user, events, path=''):
    """The events this person finds in a list: the Public ones only, for someone who can't see events. ``path`` is the way
    to the event when the rows are something else, for example ``'event__'`` for hours."""
    if user.has_perm('events.view_hidden_event'):
        return events
    return events.filter(**{path + 'visibility__in': LISTED if user.has_perm('events.view_events') else (Visibility.PUBLIC,)})


def public_q(path=''):
    """What makes an event one anyone may see without signing in, for a filter or a count of only those."""
    return models.Q(**{path + 'visibility': Visibility.PUBLIC, path + 'costs_billed': False}) \
        & ~models.Q(**{path + 'state__in': OFF})


def public(events, path=''):
    """The events anyone may see without signing in. A canceled event drops off the public calendar and the API."""
    return events.filter(public_q(path))


def is_hidden(event):
    """True if a member needs a tie to the event, or ``view_hidden_event``, to see it."""
    return event.visibility not in LISTED


def can_view(user, event):
    """Whether this person may open the event's page, and everything that shows the same details."""
    if not user.has_perm('events.view_events', event):
        return False
    return not is_hidden(event) or user.has_perm('events.view_hidden_event', event)
