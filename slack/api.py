"""Talking to Slack: posting messages, looking people and channels up, inviting and removing people, and the
endpoint Slack calls when something happens in the workspace (``handle_event``). Uses ``SLACK_TOKEN``."""
import json
import logging
from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.signature import SignatureVerifier

from . import views


logger = logging.getLogger(__name__)

#: How many seconds to wait for Slack. Several pages ask it something while someone waits for them.
TIMEOUT = 5


def _unreachable():
    """What a call answers when Slack can't be reached or takes too long. No page depends on Slack, so it is logged."""
    logger.warning("Slack could not be reached", exc_info=True)
    return {'ok': False, 'error': 'unreachable'}


# Calls to Slack.

def join_channel(channel):
    """Join a public channel, when the app gets ``not_in_channel`` there. Returns Slack's response, as a dict."""
    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.conversations_join(channel=channel)
        assert response['ok'] is True
        return {'ok': response['ok']}
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def upload(attachment, filename, title=None, message=None, channels=None):
    """
    Upload a file to Slack. ``attachment`` is its path, ``filename`` its name with extension (such as example.pdf),
    ``title`` what Slack shows, ``message`` the text introducing it, and ``channels`` a comma-separated list of channel
    names or IDs (such as C1234567890). Returns Slack's response, as a dict.
    """

    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)
    client.timeout = 600

    try:
        if channels:
            response = client.files_upload(channels=channels, file=attachment, filename=filename,
                                           initial_comment=message, title=title)
        else:
            response = client.files_upload(file=attachment, filename=filename, title=title)
        assert response['ok'] is True
        return {'ok': True, 'file': response['file']}
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def slack_post(channel, thread=None, text=None, content=None, username=None, icon_url=None, attachment=None):
    """
    Post a message on Slack. ``channel`` is the conversation's ID, ``thread`` the timestamp of a message to reply to,
    ``text`` the message (https://api.slack.com/reference/surfaces/formatting) and ``content`` a list of blocks
    (https://api.slack.com/block-kit). Give ``text`` even with ``content``, as a fallback. ``username`` and ``icon_url``
    set the name and picture the bot posts as. ``attachment`` is a file, such as ``{'name': 'Example File', 'filepath':
    '/media/slack/example.pdf'}``. Returns Slack's response, as a dict.
    """

    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    if attachment:
        filename = attachment['filepath'].split('/')[-1]
        return upload(attachment['filepath'], filename, attachment['name'], text, channel)

    if content:
        try:
            if username:
                response = client.chat_postMessage(channel=channel, thread_ts=thread, blocks=content, text=text,
                                                   username=username, icon_url=icon_url)
            else:
                response = client.chat_postMessage(channel=channel, thread_ts=thread, blocks=content, text=text)
            assert response['ok'] is True
            return {'ok': True, 'message': response['message']}
        except SlackApiError as e:
            return e.response
        except OSError:
            return _unreachable()
    elif text:
        try:
            if username:
                response = client.chat_postMessage(channel=channel, thread_ts=thread, text=text, username=username,
                                                   icon_url=icon_url)
            else:
                response = client.chat_postMessage(channel=channel, thread_ts=thread, text=text)
            assert response['ok'] is True
            return {'ok': True, 'message': response['message']}
        except SlackApiError as e:
            return e.response
        except OSError:
            return _unreachable()
    elif not content and not text:
        return {'ok': False, 'error': 'no_text'}


def user_add(channel, users):
    """Invite users (up to 1000 IDs) to a Slack channel the bot is in. Returns Slack's response, as a dict."""

    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.conversations_invite(channel=channel, users=users)
        assert response['ok'] is True
        return {'ok': response['ok']}
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def user_kick(channel, user):
    """Remove a user from a Slack channel the bot is in. Returns Slack's response, as a dict."""

    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.conversations_kick(channel=channel, user=user)
        assert response['ok'] is True
        return {'ok': response['ok']}
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def user_profile(user_id):
    """A Slack user's basic profile, by their ID (such as U123456789), as a dict."""

    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.users_info(user=user_id)
        assert response['ok'] is True
        return response
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def find_user(email):
    """A Slack user as Slack describes them (``id``, ``name`` and so on), found by their email address, or None."""

    if not settings.SLACK_TOKEN:
        return None

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.users_lookupByEmail(email=email)
        assert response['ok'] is True
        return response['user']
    except SlackApiError:
        return None
    except OSError:
        _unreachable()
        return None


def lookup_user(email):
    """A Slack user's ID, found by their email address, or None."""
    user = find_user(email)
    return user['id'] if user else None


def check_presence(user):
    """Whether a Slack user is active now (True) or away (False)."""

    if not settings.SLACK_TOKEN:
        return None

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.users_getPresence(user=user)
        assert response['ok'] is True
        if response['presence'] == 'active':
            return True
        else:
            return False
    except SlackApiError:
        return None
    except OSError:
        _unreachable()
        return None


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
    if not SignatureVerifier(settings.SLACK_SIGNING_SECRET).is_valid_request(request.body, request.headers):
        return HttpResponseForbidden()

    payload = json.loads(request.body)
    if payload['type'] == "url_verification":
        return JsonResponse({"challenge": payload['challenge']})
    elif payload['type'] == "event_callback":
        event = payload['event']
        if event['type'] == "team_join":
            slack_post(event['user']['id'], text="Welcome to LNL!", content=views.welcome_message())
        elif event['type'] == "channel_created":
            if settings.SLACK_AUTO_JOIN:
                join_channel(event['channel']['id'])
        return HttpResponse()
    return HttpResponse("Not implemented")
