"""Talking to Slack: posting messages, looking people and channels up, inviting and removing people, and the
endpoint Slack calls when something happens in the workspace (``handle_event``). Uses ``SLACK_TOKEN``.

``slack.views`` imports this module, never the other way at the top: see ``handle_event``."""
import json
import logging
from html import escape
from http.client import HTTPException

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.signature import SignatureVerifier


logger = logging.getLogger(__name__)

#: How many seconds to wait for Slack. Several pages ask it something while someone waits for them.
TIMEOUT = 5


def _unreachable():
    """What a call answers when Slack can't be reached or takes too long. No page depends on Slack, so it is logged."""
    logger.warning("Slack could not be reached", exc_info=True)
    return {'ok': False, 'error': 'unreachable'}


def typed(text):
    """What someone typed (an event's name, a place), for a message to show as it reads: Slack takes ``<`` and ``>`` for
    links and mentions, and asks for these three characters to be escaped."""
    return escape(str(text), quote=False)


# Calls to Slack.

def _call(method, timeout=TIMEOUT, **arguments):
    """Ask Slack something: ``method`` is the ``WebClient`` method, ``arguments`` what it takes. Returns Slack's response,
    or a dict like one, with ``ok`` False and the ``error``, when there is no token or Slack can't be reached."""
    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}
    try:
        return getattr(WebClient(token=settings.SLACK_TOKEN, timeout=timeout), method)(**arguments)
    except SlackApiError as error:
        return error.response
    except (OSError, HTTPException):  # an answer cut off half way, or that isn't HTTP, is no OSError
        return _unreachable()


def join_channel(channel):
    """Join a public channel, when the app gets ``not_in_channel`` there. Returns Slack's response."""
    return _call('conversations_join', channel=channel)


def upload(attachment, filename, title=None, message=None, channels=None):
    """
    Upload a file to Slack. ``attachment`` is its path, ``filename`` its name with extension (such as example.pdf),
    ``title`` what Slack shows, ``message`` the text introducing it, and ``channels`` a comma-separated list of channel
    names or IDs (such as C1234567890). Returns Slack's response.
    """
    shared = {'channels': channels, 'initial_comment': message} if channels else {}
    return _call('files_upload', timeout=600, file=attachment, filename=filename, title=title, **shared)


def slack_post(channel, thread=None, text=None, content=None, username=None, icon_url=None, attachment=None):
    """
    Post a message on Slack. ``channel`` is the conversation's ID, ``thread`` the timestamp of a message to reply to,
    ``text`` the message as plain words, shown as they are typed, and ``content`` a list of blocks
    (https://api.slack.com/block-kit), for anything with links or formatting. Give ``text`` even with ``content``, as a
    fallback. ``username`` and ``icon_url``
    set the name and picture the bot posts as. ``attachment`` is a file, such as ``{'name': 'Example File', 'filepath':
    '/media/slack/example.pdf'}``. Returns Slack's response.
    """
    if text:
        text = typed(text)
    if attachment:
        filename = attachment['filepath'].split('/')[-1]
        return upload(attachment['filepath'], filename, attachment['name'], text, channel)
    if not content and not text:
        return {'ok': False, 'error': 'no_text'}
    sender = {'username': username, 'icon_url': icon_url} if username else {}
    return _call('chat_postMessage', channel=channel, thread_ts=thread, blocks=content or None, text=text, **sender)


def user_add(channel, users):
    """Invite users (up to 1000 IDs) to a Slack channel the bot is in. Returns Slack's response."""
    return _call('conversations_invite', channel=channel, users=users)


def user_kick(channel, user):
    """Remove a user from a Slack channel the bot is in. Returns Slack's response."""
    return _call('conversations_kick', channel=channel, user=user)


def find_user(email):
    """A Slack user as Slack describes them (``id``, ``name`` and so on), found by their email address, or None."""
    answer = _call('users_lookupByEmail', email=email)
    return answer['user'] if answer.get('ok') else None


def lookup_user(email):
    """A Slack user's ID, found by their email address, or None."""
    user = find_user(email)
    return user['id'] if user else None


def check_presence(user):
    """Whether a Slack user is active now (True) or away (False), or None when Slack didn't say."""
    answer = _call('users_getPresence', user=user)
    return answer['presence'] == 'active' if answer.get('ok') else None


# What Slack sends us.

@csrf_exempt
@require_POST
def handle_event(request):
    """
    Event endpoint for the Slack API. Slack will send POST requests here whenever certain events have been triggered.

    Only requests signed with the Slack app's signing secret (``SLACK_SIGNING_SECRET``) are acted on, as Slack's
    "Verifying requests from Slack" asks: the address is public and CSRF-exempt, so anyone could otherwise make the
    bot message people or join channels. While the secret is not set, every request is refused.
    """
    if not settings.SLACK_SIGNING_SECRET:
        logger.error("A Slack event was refused because SLACK_SIGNING_SECRET is not set")
        return HttpResponseForbidden()
    try:
        signed = SignatureVerifier(settings.SLACK_SIGNING_SECRET).is_valid_request(request.body, request.headers)
    except (ArithmeticError, TypeError, ValueError):  # a timestamp or signature the check itself can't read
        signed = False
    if not signed:
        return HttpResponseForbidden()

    try:
        payload = json.loads(request.body)
        if payload['type'] == "url_verification":
            return JsonResponse({"challenge": payload['challenge']})
        if payload['type'] != "event_callback":
            return HttpResponse("Not implemented")
        # Slack sends an event again when we take over 3 seconds to answer, and our own call to Slack may take longer.
        # The first try is still being handled, so this one is only answered. A retry after an error is handled.
        if request.headers.get('X-Slack-Retry-Reason') == 'http_timeout':
            return HttpResponse()
        event = payload['event']
        kind = event['type']
        new_member = event['user']['id'] if kind == "team_join" else None
        new_channel = event['channel']['id'] if kind == "channel_created" else None
    except (ValueError, TypeError, LookupError):
        # Not JSON, or without the part it should have. Slack sends again whatever isn't answered 200, and the same
        # body would fail the same way, so it is answered, and logged as the error it is: someone may have no welcome.
        logger.exception("A signed Slack request could not be read")
        return HttpResponse()
    if new_member:
        from .views import welcome_message  # here, because slack.views imports this module
        answer = slack_post(new_member, text="Welcome to LNL!", content=welcome_message())
    elif new_channel and settings.SLACK_AUTO_JOIN:
        answer = join_channel(new_channel)
    else:
        return HttpResponse()
    if not answer.get('ok'):
        logger.error("Slack did not do what a %s event asks for: %s", kind, answer.get('error'))
    return HttpResponse()
