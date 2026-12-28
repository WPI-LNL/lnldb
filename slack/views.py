"""Slack messages, as Block Kit blocks: the welcome message, crew chief and report notifications, and event
edit notices. Each function returns the blocks; ``slack.api.slack_post`` sends them. A block's ``mrkdwn`` text holds what
people typed only through ``typed``."""
import re

from django.shortcuts import reverse

from emails import letters

from .api import find_user, typed

#: Where the buttons lead. ``events.models.get_host`` won't do: it answers http:// where no HTTPS setting is on.
SITE = "https://lnl.wpi.edu"

DIVIDER = {"type": "divider"}

#: The longest header and section Slack takes; it refuses a whole message over either.
HEADER_MAX, SECTION_MAX = 150, 3000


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


def welcome_message():
    """
    Blocks for the message to someone who joins the Slack workspace: the ``slack-welcome`` letter officers edit
    (``emails/letters.py``), a line drawn at each ``---``, and a button to the help pages.
    """
    subject, body = letters.words('slack-welcome')
    blocks = [_header(' '.join(subject.split())[:HEADER_MAX])]
    for part in re.split(r'^[ \t]*-{3,}[ \t]*$', body.replace('\r\n', '\n'), flags=re.M):
        text = part.strip()
        for start in range(0, len(text), SECTION_MAX):
            blocks.append(_section(text[start:start + SECTION_MAX]))
        blocks.append(DIVIDER)
    return blocks + [_buttons(_button("Need help?", "/help", "welcome-help", primary=True))]


def cc_add_notification(position):
    """
    Slack blocks telling someone they are on an event's crew, as a crew chief or assigned crew. ``position`` is their
    crew row.
    """
    event = position.event
    if position.is_chief:
        text = "You've been added as a crew chief to the event *%s*." % typed(event.event_name)
    else:
        text = "You've been added to the crew of the event *%s*: %s." % (typed(event.event_name), typed(position.job))
    if position.call_time:
        from data.templatetags.lnldb_tags import short_when
        text += " Call time: *%s*." % short_when(position.call_time)

    # The calendar invite comes by email from the invite job (events/invites.py)
    buttons = [_button("Event details", reverse("events:detail", args=[event.pk]), "cc-add-%s" % event.pk, primary=True)]
    if position.is_chief:  # only crew chiefs write a report
        buttons.append(_button(":page_facing_up:  Write report", reverse("my:report", args=[event.pk]),
                               "cc-report-%s" % event.pk))
    return [_section(text), _buttons(*buttons)]


def cc_report_reminder(reminder):
    """
    Slack blocks reminding a crew chief of a missing report. ``reminder`` is a ``ReportReminder``, or anything with an
    ``event``.
    """
    event = reminder.event
    return [
        _header("CC report reminder"),
        _section("Your CC report for *%s* isn't in yet.\n\nWrite it and enter your crew's hours soon after the "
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
    from data.templatetags.lnldb_tags import short_when
    user = triggered_by.get_full_name()
    slack_user = find_user(triggered_by.email)
    if slack_user:
        user = "@" + slack_user['name']

    return [
        _section("%s edited this event" % typed(user)),
        _section("*Fields changed*: %s\n\n> *%s*\n> _%s_\n> *Start*: %s\n> *End*: %s\n> *Services*: %s"
                 % (typed(', '.join(fields_changed)), typed(event.event_name), typed(event.location),
                    short_when(event.datetime_start), short_when(event.datetime_end), typed(event.service_categories))
                 # An event with no client has no Client line.
                 + ("\n> *Client*: %s" % typed(event.org_to_be_billed) if event.org_to_be_billed else "")),
        _buttons(_button("View event", reverse('events:detail', args=[event.pk]), "edited-event-%s" % event.pk,
                         primary=True)),
    ]
