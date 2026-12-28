"""Acting as someone (*Impersonate* on a profile, for superusers) is in the admin's log: who, as whom, and when it began
and ended. The admin lists it under *Log entries* (``data/admin.py``) and in the person's *History*."""
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from hijack.signals import hijack_ended, hijack_started

BEGAN, ENDED = "Began acting as them.", "Stopped acting as them."


def _log(by, people, what):
    LogEntry.objects.log_actions(by, people, CHANGE, what)


def _first(request, by):
    """The id of whoever is at the keyboard: a superuser acting as a superuser can go on to act as someone else."""
    return (request.session.get('hijack_history') or [by.pk])[0]


@receiver(hijack_started)
def began(sender, request, hijacker, hijacked, **kwargs):
    _log(_first(request, hijacker), [hijacked], BEGAN)


@receiver(hijack_ended)
def ended(sender, request, hijacker, hijacked, **kwargs):
    _log(_first(request, hijacker), [hijacked], ENDED)


@receiver(user_logged_out)
def logged_out(sender, request, user, **kwargs):
    """Logging out ends it too, for everyone they were acting as. The last of them is read from the session: ``user`` is
    None once that account is deactivated or deleted."""
    history = request.session.get('hijack_history')
    if history:
        ids = [int(pk) for pk in [*history[1:], request.session[SESSION_KEY]]]
        people = get_user_model().objects.in_bulk(ids)
        _log(history[0], [people[pk] for pk in ids if pk in people], ENDED)
