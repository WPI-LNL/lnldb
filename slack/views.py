"""Slack messages, as Block Kit blocks: the welcome message, crew chief and report notifications, and event
edit notices. Each function returns the blocks; ``slack.api.slack_post`` sends them."""
from django.shortcuts import reverse
from django.utils import timezone
from django.utils.formats import date_format

from .api import lookup_user, user_profile


def welcome_message():
    """
    Blocks for the Welcome Message. This message will be displayed to new users joining the Slack workspace.
    Generated using the Block Kit Builder (https://app.slack.com/block-kit-builder)
    """

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "Welcome to the LNL Slack!",
                "emoji": False
            }
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": 'We use Slack for most day-to-day talk. A few things to get you started:'
            }
        },
        {
            "type": "divider"
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Default channels*\n\n• #general: LNL news for the whole club.\n\n• #random: anything "
                        "off-topic.\n\n• #work-announcements: setups and strikes."
            }
        },
        {
            "type": "divider"
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Tips*\n\n>*Reply in threads.* It keeps everyone's notifications down.\n\n>Mention "
                        "someone to get their attention, such as @lnl for the LNL Laptop.\n\n>To reach everyone in a "
                        "channel, use @here; save @channel for what can't wait."
            }
        },
        {
            "type": "divider"
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": 'Need help?',
                        "emoji": False
                    },
                    "style": "primary",
                    "url": "https://lnl.wpi.edu/help",
                    "action_id": "welcome-help"
                }
            ]
        }
    ]
    return blocks


def cc_add_notification(position):
    """
    Blocks for the notice that someone is on an event's crew, as a crew chief or assigned crew.
    Generated using the Block Kit Builder (https://app.slack.com/block-kit-builder)

    :param position: their crew row, a ``Position``
    """
    if position.is_chief:
        text = "You've been added as a crew chief to the event *%s*." % position.event.event_name
    else:
        text = "You've been added to the crew of the event *%s*: %s." % (position.event.event_name, position.job)
    if position.call_time:
        text += " Be there at *%s*." % date_format(timezone.localtime(position.call_time), 'M j, Y \\a\\t g:i A')

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": text
            }
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": "Event Details",
                        "emoji": False
                    },
                    "style": "primary",
                    "url": "https://lnl.wpi.edu" + reverse("events:detail", args=[position.event.pk]),
                    "action_id": "cc-add-%s" % position.event.pk
                },
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": ":calendar:  Add to calendar",
                        "emoji": True
                    },
                    "url": "https://lnl.wpi.edu" + reverse("events:ics", args=[position.event.pk]),
                    "action_id": "ics-download-%s" % position.event.pk
                },
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": ":page_facing_up:  Submit CC Report",
                        "emoji": True
                    },
                    "url": "https://lnl.wpi.edu" + reverse("my:report", args=[position.event.pk]),
                    "action_id": "cc-report-%s" % position.event.pk
                }
            ]
        }
    ]
    if not position.is_chief:
        blocks[-1]["elements"].pop()  # only crew chiefs write a report

    return blocks


def cc_report_reminder(reminder):
    """
    Blocks for a missing crew chief report reminder
    Generated using the Block Kit Builder (https://app.slack.com/block-kit-builder)

    :param reminder: a ``ReportReminder``, or anything with an ``event``
    """

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "CC Report Reminder",
                "emoji": False
            }
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "You still owe a CC report for *%s*.\n\nWrite it and enter your crew's hours soon after the "
                        "event, while you still remember it. Billing the event waits for the report."
                        % reminder.event.event_name
            }
        },
        {
            "type": "divider"
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": ':page_facing_up:  Write report',
                        "emoji": True
                    },
                    "style": "primary",
                    "url": "https://lnl.wpi.edu" + reverse("my:report", args=[reminder.event.pk]),
                    "action_id": "cc-report-%s" % reminder.event.pk
                }
            ]
        }
    ]

    return blocks


def event_edited_notification(event, triggered_by, fields_changed):
    """
    Blocks for an event edited Slack notification.
    Generated using the Block Kit Builder (https://app.slack.com/block-kit-builder)

    :param event: The event object
    :param triggered_by: The user that edited the event
    :param fields_changed: What the form calls each field that changed
    """

    user = triggered_by.get_full_name()
    slack_user = user_profile(lookup_user(triggered_by.email))
    if slack_user['ok']:
        user = "@" + slack_user['user']['name']

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "%s just edited this event" % user
            }
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Fields changed*: %s\n\n> *%s*\n> _%s_\n> *Start*: %s\n> *End*: %s\n> *Services*: %s\n"
                        "> *Client*: %s" % (', '.join(fields_changed), event.event_name, event.location,
                                            date_format(timezone.localtime(event.datetime_start), 'M j, Y, g:i A'),
                                            date_format(timezone.localtime(event.datetime_end), 'M j, Y, g:i A'),
                                            event.service_categories,
                                            event.org_to_be_billed)
            }
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": "View Event",
                        "emoji": False
                    },
                    "style": "primary",
                    "url": "https://lnl.wpi.edu" + reverse('events:detail', args=[event.pk]),
                    "action_id": "edited-event-%s" % str(event.pk)
                }
            ]
        }
    ]

    return blocks
