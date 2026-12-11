"""Who hears about each status change, and what they are told. ``NOTICES`` is the whole list: a new message for a change goes
there, never in a view.

``workflow.move`` hands every change to ``announce``, which sends once the change is saved for good. A message that can't be
sent is logged and never undoes the change. A test tells nobody.

The crew and anyone following an event hear by email, Slack or both, as their preferences say. The client hears only when
the officer ticked the box for it.
"""
from collections import namedtuple

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from events.models import StatusChange, get_host
from events.states import OFF, PATH, UNDECIDED, State

#: Who a notice goes to.
EXEC, CONTACT, CREW, FOLLOWERS = 'exec', 'contact', 'crew', 'followers'

#: One change of status: the event, the statuses, who made it (None for a scheduled job), why, which side called it off,
#: and whether the client should be told.
Change = namedtuple('Change', 'event before to by reason called_off_by tell_contact')

#: ``to``: one of the four above. ``when``: for which changes. ``subject`` and ``body`` can use {event}, {when}, {by},
#: {reason}, {status} and {reply}.
Notice = namedtuple('Notice', 'to when subject body')


def _confirmed(change):
    return change.to == State.CONFIRMED and change.before in UNDECIDED


def _back_on(change):
    return change.before in OFF and change.to in PATH and change.to not in (State.REVIEWED, State.CLOSED)


def _by_the_client(change):
    return change.to == State.CANCELLED and change.called_off_by == StatusChange.CLIENT \
        and change.by is not None and not change.by.has_perm('events.cancel_event')


NOTICES = [
    Notice(EXEC, _confirmed, 'Event confirmed: {event}', '"{event}", on {when}, has been confirmed.'),
    Notice(CONTACT, lambda change: change.to == State.DECLINED and change.tell_contact, 'We can\'t do {event}',
           'Sorry, but we can\'t do your event "{event}".\n{reason}\nQuestions? Reply to this email.'),
    Notice(CREW, lambda change: change.to == State.CANCELLED, 'Event cancelled: {event}',
           '"{event}", on {when}, has been cancelled. You are still listed on it in case it is reopened.'),
    Notice(EXEC, _by_the_client, 'Event cancelled by the client: {event}', '{by} cancelled "{event}", on {when}.\n{reason}'),
    Notice(CONTACT, lambda change: change.to == State.CANCELLED and change.tell_contact, 'Event cancelled: {event}',
           'The event "{event}" has been cancelled by {by}. If that isn\'t right, reply to this email{reply}.'),
    Notice(CREW, _back_on, 'Event back on: {event}',
           '"{event}", on {when}, is back on. You are still assigned to it.'),
    # Everyone in a position who asked in their preferences to hear about the status. The crew hear of these two anyway.
    Notice(FOLLOWERS, lambda change: change.to != State.CANCELLED and not _back_on(change),
           '{event} is {status}', '"{event}", on {when}, is now {status}.'),
]


def announce(change):
    """Send a change's notices once it is saved for good. ``robust`` is what logs one that fails and goes on."""
    if change.event.is_test or change.before == change.to:
        return
    for notice in NOTICES:
        if notice.when(change):
            transaction.on_commit(lambda notice=notice: _send(notice, change), robust=True)


def _send(notice, change):
    from emails.generators import DefaultLNLEmailGenerator

    event = change.event
    words = {
        'event': event.event_name, 'when': timezone.localtime(event.datetime_start).strftime('%A, %B %d, %Y').replace(' 0', ' '),
        'by': change.by or 'The site', 'reason': 'Reason: %s' % change.reason if change.reason else '',
        'status': State(change.to).label.lower(),
        'reply': ' or write to them at %s' % change.by.email if change.by and change.by.email else ''}
    subject, body = notice.subject.format(**words), notice.body.format(**words)
    link = '\n\n%s%s' % (get_host(), reverse('events:detail', args=[event.pk]))
    if notice.to == EXEC:
        DefaultLNLEmailGenerator(subject=subject, to_emails=[settings.EMAIL_TARGET_VP_DB], body=body + link).send()
    elif notice.to == CONTACT:
        if event.contact and event.contact.email:
            DefaultLNLEmailGenerator(subject=subject, to_emails=[event.contact.email], body=body,
                                     bcc=[settings.EMAIL_TARGET_VP_DB], reply_to=[settings.EMAIL_TARGET_VP]).send()
    elif notice.to == CREW:
        tell_crew(event, subject, body + link)
    else:
        followers = {position.person: following(position.person, change.by)
                     for position in event.positions.filter(person__isnull=False).select_related('person')}
        _tell(followers, subject, body + link)


def following(person, by):
    """How someone wants to hear that the status of an event they are on changed: some of ``email`` and ``slack``, or
    nothing."""
    from accounts.models import UserPreferences
    prefs, _ = UserPreferences.objects.get_or_create(user=person)
    if 'event_status' not in (prefs.event_edited_field_subscriptions or []) or person == by and prefs.ignore_user_action:
        return []
    how = prefs.event_edited_notification_methods
    return ['email', 'slack'] if how == 'all' else [how]


def tell_crew(event, subject, body):
    """Tell everyone in a position on an event or signed up for it, as each one's preferences say. A test tells nobody."""
    from events.signals import ways_to_tell
    if event.is_test:
        return
    people = {row.person for row in [*event.positions.filter(person__isnull=False).select_related('person'),
                                     *event.signups.select_related('person')]}
    _tell({person: ways_to_tell(person) for person in people}, subject, body)


def _tell(people, subject, body):
    """One email to everyone who wants one, without showing them each other's addresses, and Slack to the rest."""
    from emails.generators import DefaultLNLEmailGenerator
    from slack.api import lookup_user, slack_post

    emails = sorted({person.email for person, ways in people.items() if 'email' in ways and person.email})
    if emails:
        DefaultLNLEmailGenerator(subject=subject, to_emails=[], bcc=emails, body=body).send()
    for person, ways in people.items():
        if 'slack' in ways:
            slack_user = lookup_user(person.email)
            if slack_user:
                slack_post(slack_user, text=body)
