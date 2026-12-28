"""Who hears about each status change, and what they are told. ``NOTICES`` is the whole list: a new message
for a change goes there, never in a view.

``workflow.move`` hands every change to ``announce``, which sends once the change is saved for good. A message that can't be
sent is logged and never undoes the change. A test tells nobody.

The crew and anyone following an event hear by email, Slack or both, as their preferences say. The client is never emailed
from here: a decline or a cancellation is told to them by a person (maintainer's choice, 2026-12-17).
"""
from collections import namedtuple

from django.utils import timezone
from django.utils.formats import date_format

from events.crew import coming_chiefs
from events.states import OFF, PATH, UNDECIDED, State
from events.tell import following, later, link_to, tell, tell_exec_now, tell_now
from events.visibility import is_hidden

#: Who a notice goes to.
EXEC, CREW, FOLLOWERS = 'exec', 'crew', 'followers'

#: One change of status: the event, the statuses, who made it (None for a scheduled job) and why.
Change = namedtuple('Change', 'event before to by reason')

#: ``to``: one of the three above. ``when``: for which changes. ``subject`` and ``body`` can use {event}, {when}, {by},
#: {reason} and {status}.
Notice = namedtuple('Notice', 'to when subject body')


def _confirmed(change):
    return change.to == State.CONFIRMED and change.before in UNDECIDED


def _called_off(change):
    """Off now, and it wasn't before. Undoing the review of a canceled event's costs goes back to Canceled, but the crew
    heard about that when it happened."""
    return change.to == State.CANCELLED and change.before != State.REVIEWED


def _declined(change):
    return change.to == State.DECLINED


def _back_on(change):
    return change.before in OFF and change.to in PATH and change.to not in (State.REVIEWED, State.CLOSED)


NOTICES = [
    Notice(EXEC, _confirmed, 'Event confirmed: {event}', '"{event}", on {when}, has been confirmed.'),
    Notice(CREW, _called_off, 'Event canceled: {event}',
           '"{event}", on {when}, has been canceled. You are still listed on it in case it is reopened.'),
    Notice(CREW, _declined, 'Event declined: {event}',
           'LNL has declined "{event}", on {when}. You are still listed on it in case it is reopened.'),
    Notice(EXEC, _called_off, 'Event canceled: {event}', '{by} canceled "{event}", on {when}.\n{reason}'),
    Notice(CREW, _back_on, 'Event back on: {event}',
           '"{event}", on {when}, is back on. You are still assigned to it.'),
    # The crew chiefs who asked in their preferences to hear about the status, as with any edit (edits.py). The whole
    # crew hears of an event called off or back on anyway.
    Notice(FOLLOWERS, lambda change: change.to not in OFF and not _back_on(change),
           '{event} is {status}', '"{event}", on {when}, is now {status}.'),
]


def announce(change):
    """Send a change's notices once it is saved for good (``events/tell.py``)."""
    if change.event.is_test or change.before == change.to:
        return
    for notice in NOTICES:
        if notice.when(change):
            later(lambda notice=notice: _send(notice, change))


def _send(notice, change):
    event = change.event
    words = {
        'event': event.event_name, 'when': date_format(timezone.localtime(event.datetime_start), 'l, F j, Y'),
        'by': change.by or 'The site', 'reason': 'Reason: %s' % change.reason if change.reason else '',
        'status': State(change.to).label.lower()}
    subject, body = notice.subject.format(**words), notice.body.format(**words)
    linked = '%s\n\n%s' % (body, link_to(event))
    if notice.to == EXEC:
        tell_exec_now(subject, linked)
    elif notice.to == CREW:
        tell_now(crew_of(event), subject, linked)
    else:
        tell_now({chief.person: following(chief.person, change.by, ['event_status'])
                  for chief in coming_chiefs(event)}, subject, linked)


def crew_of(event):
    """Everyone in a position on an event or signed up for it."""
    return {row.person for row in [*event.positions.filter(person__isnull=False).select_related('person'),
                                   *event.signups.select_related('person')]}


def tell_crew(event, subject, body, but=()):
    """Tell an event's crew something, all ``but`` some of them, as each one's preferences say. A test tells nobody, and
    someone who signed up before the event was hidden from them isn't told."""
    if not event.is_test:
        people = {person for person in crew_of(event) - set(but)
                  if not is_hidden(event) or person.has_perm('events.view_hidden_event', event)}
        tell(people, subject, '%s\n\n%s' % (body, link_to(event)))
