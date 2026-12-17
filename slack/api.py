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

def delete_file(id):
    """Delete a file from Slack."""
    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    response = client.files_delete(file=id)
    return response['ok']


def load_channels(archived=False):
    """
    Get a list of all the public channels in Slack

    :param archived: Boolean - Include archived channels

    :returns: Response object (Dictionary)
    """
    if not settings.SLACK_TOKEN:
        return {'ok': False, 'error': 'config_error'}

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.conversations_list(exclude_archived=not archived)
        assert response['ok'] is True

        channels = []
        for channel in response['channels']:
            channels.append((channel['id'], channel['name']))

        return {'ok': True, 'channels': channels}
    except SlackApiError as e:
        return e.response
    except OSError:
        return _unreachable()


def channel_info(channel_id):
    """
    Retrieves all the information about a channel

    :param channel_id: The ID of the channel
    :return: Channel details (Dictionary)
    """

    if not settings.SLACK_TOKEN:
        return None

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.conversations_info(channel=channel_id)
        assert response['ok'] is True
        return response['channel']
    except SlackApiError:
        return None
    except OSError:
        _unreachable()
        return None


def join_channel(channel):
    """
    If the app gets the 'not_in_channel' error when accessing a public channel, call this method

    :param channel: The channel to join
    :returns: Response object (Dictionary)
    """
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
    Upload a new file to Slack

    :param attachment: File path to the file
    :param filename: Filename with file extension (i.e. example.pdf)
    :param title: Title of the file to display in Slack
    :param message: The message text introducing the file in the specified ``channels``
    :param channels: Comma-separated list of channel names or ids where the file should be posted (i.e. C1234567890)
    :returns: Response object (Dictionary)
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
    Post a message on Slack

    The `text` parameter is not required when the `content` parameter is provided, however including it is still
    highly recommended.

    :param channel: The identifier of the Slack conversation to post to
    :param thread: The timestamp of another message to post this message as a reply to
    :param text: Message text (Formatting: https://api.slack.com/reference/surfaces/formatting)
    :param content: List of valid blocks data (https://api.slack.com/block-kit)
    :param username: Name displayed by the bot
    :param icon_url: The URL to an image / icon to display next to the message (profile picture)
    :param attachment: Dictionary with file details - {'name': 'Example File', 'filepath': '/media/slack/example.pdf'}
    :returns: Response object (Dictionary)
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
    """
    Invite users to join a slack channel. The bot must be a member of the channel.

    :param channel: The identifier of the Slack channel to invite the users to
    :param users: The identifiers of the specified users (List of up to 1000)
    :return: Response object (Dictionary)
    """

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
    """
    Remove a user from a slack channel. The bot must be a member of the channel.

    :param channel: The identifier of the Slack channel to remove users from
    :param user: The identifier of the specified user
    :return: Response object (Dictionary)
    """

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
    """
    Get basic user profile information

    :param user_id: The identifier for the user in Slack (i.e. U123456789)
    :return: Slack user info (Dictionary)
    """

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


def lookup_user(email):
    """
    Will search for a user in the Slack workspace using their email address

    :param email: The email address for the user
    :return: The identifier for the user in Slack (`None` if the search returns nothing)
    """

    if not settings.SLACK_TOKEN:
        return None

    client = WebClient(token=settings.SLACK_TOKEN, timeout=TIMEOUT)

    try:
        response = client.users_lookupByEmail(email=email)
        assert response['ok'] is True
        return response['user']['id']
    except SlackApiError:
        return None
    except OSError:
        _unreachable()
        return None


def check_presence(user):
    """
    Gets user presence information from Slack ("active" or "away")

    :param user: The identifier of the specified user
    :return: True if user is currently active, False if user is away
    """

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


