"""Slack messages, as Block Kit blocks: the welcome message, crew chief and report notifications, and event
edit notices. Each function returns the blocks; ``slack.api.slack_post`` sends them. A block's ``mrkdwn`` text holds what
people typed only through ``typed``."""
from html import escape

from django.shortcuts import reverse
from django.utils import timezone
from django.utils.formats import date_format

from .api import lookup_user, user_profile

#: Where the buttons lead. ``events.models.get_host`` won't do: it answers http:// unless SECURE_SSL_REDIRECT is set.
SITE = "https://lnl.wpi.edu"

DIVIDER = {"type": "divider"}


def _header(text):
    return {"type": "header", "text": {"type": "plain_text", "text": text, "emoji": False}}


def _section(text):
    """A paragraph, in Slack's own markdown."""
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _button(text, address, action_id, primary=False):
    """A button to a page of the site; ``primary`` makes it the green one. Slack turns a ``:name:`` in its words into an
    emoji."""
    return {"type": "button", "text": {"type": "plain_text", "text": text, "emoji": ':' in text},
            **({"style": "primary"} if primary else {}), "url": SITE + address, "action_id": action_id}


def _buttons(*buttons):
    return {"type": "actions", "elements": list(buttons)}


def typed(text):
    """What someone typed (an event's name, a place), for a message to show as it reads: Slack takes ``<`` and ``>`` for
    links and mentions, and asks for these three characters to be escaped."""
    return escape(str(text), quote=False)


def welcome_message():
    """
    Blocks for the Welcome Message. This message will be displayed to new users joining the Slack workspace.
    Generated using the Block Kit Builder (https://app.slack.com/block-kit-builder)
    """
    return [
        _header("Welcome to the LNL Slack!"),
        _section("We use Slack for most day-to-day talk. A few things to get you started:"),
        DIVIDER,
        _section("*Default channels*\n\n• #general: LNL news for the whole club.\n\n• #random: anything "
                 "off-topic.\n\n• #work-announcements: setups and strikes."),
        DIVIDER,
        _section("*Tips*\n\n>*Reply in threads.* It keeps everyone's notifications down.\n\n>Mention "
                 "someone to get their attention, such as @lnl for the LNL Laptop.\n\n>To reach everyone in a "
                 "channel, use @here; save @channel for what can't wait."),
        DIVIDER,
        _buttons(_button("Need help?", "/help", "welcome-help", primary=True)),
    ]


def cc_add_notification(position):
    """
    Slack blocks telling someone they are on an event's crew, as a crew chief or assigned crew. ``position`` is their
    crew row. Made with the Block Kit Builder (https://app.slack.com/block-kit-builder).
    """
    if position.is_chief:
        text = "You've been added as a crew chief to the event *%s*." % typed(position.event.event_name)
    else:
        text = "You've been added to the crew of the event *%s*: %s." % (typed(position.event.event_name), typed(position.job))
    if position.call_time:
        text += " Be there at *%s*." % date_format(timezone.localtime(position.call_time), 'M j, Y \\a\\t g:i A')

    event = position.event
    buttons = [_button("Event Details", reverse("events:detail", args=[event.pk]), "cc-add-%s" % event.pk, primary=True),
               _button(":calendar:  Add to calendar", reverse("events:ics", args=[event.pk]),
                       "ics-download-%s" % event.pk)]
    if position.is_chief:  # only crew chiefs write a report
        buttons.append(_button(":page_facing_up:  Submit CC Report", reverse("my:report", args=[event.pk]),
                               "cc-report-%s" % event.pk))
    return [_section(text), _buttons(*buttons)]


def cc_report_reminder(reminder):
    """
    Slack blocks reminding a crew chief of a missing report. ``reminder`` is a ``ReportReminder``, or anything with an
    ``event``. Made with the Block Kit Builder (https://app.slack.com/block-kit-builder).
    """
    event = reminder.event
    return [
        _header("CC Report Reminder"),
        _section("You still owe a CC report for *%s*.\n\nWrite it and enter your crew's hours soon after the "
                 "event, while you still remember it. Billing the event waits for the report." % typed(event.event_name)),
        DIVIDER,
        _buttons(_button(":page_facing_up:  Write report", reverse("my:report", args=[event.pk]),
                         "cc-report-%s" % event.pk, primary=True)),
    ]


def event_edited_notification(event, triggered_by, fields_changed):
    """
    Slack blocks saying who edited an event and which fields changed, named as the form names them. Made with the Block
    Kit Builder (https://app.slack.com/block-kit-builder).
    """
    user = triggered_by.get_full_name()
    slack_user = user_profile(lookup_user(triggered_by.email))
    if slack_user['ok']:
        user = "@" + slack_user['user']['name']

    return [
        _section("%s just edited this event" % typed(user)),
        _section("*Fields changed*: %s\n\n> *%s*\n> _%s_\n> *Start*: %s\n> *End*: %s\n> *Services*: %s\n"
                 "> *Client*: %s" % (typed(', '.join(fields_changed)), typed(event.event_name), typed(event.location),
                                     date_format(timezone.localtime(event.datetime_start), 'M j, Y, g:i A'),
                                     date_format(timezone.localtime(event.datetime_end), 'M j, Y, g:i A'),
                                     typed(event.service_categories), typed(event.org_to_be_billed))),
        _buttons(_button("View Event", reverse('events:detail', args=[event.pk]), "edited-event-%s" % event.pk,
                         primary=True)),
    ]
