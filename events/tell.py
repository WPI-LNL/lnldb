"""Telling people something about an event, by email, Slack or both, as each person's preferences say.

``tell``, ``tell_exec`` and ``tell_president`` send once the change that caused them is saved for good. A message that
can't be sent is logged, and never undoes the change or breaks the page. ``tell_now``, ``tell_exec_now`` and
``tell_hp_now`` are for scheduled jobs, which send at once and want to know when it fails, so they can try again.

Someone who asked only for Slack gets the email when Slack can't find them. Who hears about a change of status is the
list in ``events/notices.py``. The email sent to someone put on a crew, chief or assigned, is in ``events/signals.py``,
and their calendar invites in ``events/invites.py``.
"""
from django.db import transaction

from data.models import ClubDetails
from events.models import get_host


def later(send):
    """Call ``send`` once the current change is saved, or now if nothing is being saved. ``robust`` is what logs one that
    fails and goes on."""
    transaction.on_commit(send, robust=True)


def ways(person):
    """How someone wants to hear about the events they crew: some of ``email`` and ``slack``, or nothing."""
    from accounts.models import UserPreferences
    return UserPreferences.objects.get_or_create(user=person)[0].cc_add_subscriptions or []


def preferences_of(people):
    """``{person: their preferences}`` for some people, read once for all of them. Anyone with none yet gets theirs made,
    as asking for one person's does."""
    from accounts.models import UserPreferences
    people = list(people)
    known = {prefs.user_id: prefs for prefs in UserPreferences.objects.filter(user__in=people)} if len(people) > 1 else {}
    return {person: known.get(person.pk) or UserPreferences.objects.get_or_create(user=person)[0] for person in people}


def following(person, by, changed, prefs=None):
    """How someone wants to hear that an event they are on was changed ``by`` someone: some of ``email`` and ``slack``, or
    nothing. Only when they follow one of the fields in ``changed`` (their names, or ``event_status``), and not about what
    they did themselves if they turned that off. ``prefs`` are their preferences, from a caller that has read them for
    everyone it tells (``preferences_of``)."""
    if prefs is None:
        prefs = preferences_of([person])[person]
    if person == by and prefs.ignore_user_action or not set(changed) & set(prefs.event_edited_field_subscriptions or []):
        return []
    how = prefs.event_edited_notification_methods
    return ['email', 'slack'] if how == 'all' else [how]


def link_to(page):
    """The full address of something with a page of its own."""
    return get_host() + page.get_absolute_url()


def line_about(event):
    """One event on a line of its own, for an email that lists several."""
    return '- %s, %s: %s' % (event.event_name, event.datetime_short, link_to(event))


def tell(people, subject, body):
    """``tell_now``, once the current change is saved."""
    people = _with_ways(people)
    if people:
        later(lambda: tell_now(people, subject, body))


def tell_always(people, subject, body):
    """``tell`` for what isn't a crew notice (card access): someone who asked for neither way still gets the email."""
    tell({person: ways(person) or ['email'] for person in people}, subject, body)


def tell_now(people, subject, body):
    """Tell some people, each in the ways they asked for. ``people`` is a list, or ``{person: ways}`` when something other
    than ``ways`` decides. Several who want email get one, without seeing each other's addresses."""
    people = _with_ways(people)
    addresses = sorted({person.email for person, wants in people.items() if 'email' in wants and person.email})
    try:
        if addresses:
            _email(addresses, subject, body)
    finally:  # Slack still gets it when the mail server doesn't
        # Someone who asked only for Slack, and Slack doesn't know their address, gets the email instead of nothing
        missed = sorted(person.email for person, wants in people.items()
                        if 'slack' in wants and not slack(person, body) and 'email' not in wants and person.email)
        if missed:
            _email(missed, subject, body)


def tell_exec(subject, body):
    """Email the VP's list, once the current change is saved."""
    later(lambda: tell_exec_now(subject, body))


def tell_president(subject, body):
    """Email the President's list, who is in charge of keys and card access, once the current change is saved."""
    later(lambda: _email([ClubDetails.load().president_email], subject, body))


def tell_exec_now(subject, body):
    """Email the VP's list."""
    _email([ClubDetails.load().vp_list_email], subject, body)


def tell_hp_now(subject, body):
    """Email the Head Projectionist's list, for what is only about films."""
    _email([ClubDetails.load().hp_email], subject, body)


def _with_ways(people):
    """``{person: ways}``, without the deactivated accounts, which nobody is told anything through."""
    if isinstance(people, dict):
        return {person: wants for person, wants in people.items() if person.is_active}
    people = [person for person in people if person.is_active]
    return {person: prefs.cc_add_subscriptions or [] for person, prefs in preferences_of(people).items()}


def _email(addresses, subject, body):
    from emails.generators import DefaultLNLEmailGenerator
    to, bcc = (addresses, []) if len(addresses) == 1 else ([], addresses)
    DefaultLNLEmailGenerator(subject=subject, to_emails=to, bcc=bcc, body=body).send()


def slack(person, text, **details):
    """Send someone a Slack message, if they are on it, and return whether Slack took it. ``details`` can hold its blocks
    (``content``)."""
    from slack.api import lookup_user, slack_post
    user = lookup_user(person.email)
    return bool(user and slack_post(user, text=text, **details).get('ok'))
