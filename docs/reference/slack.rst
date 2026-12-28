Slack
=====

This module connects the LNLDB with our Slack workspace using the Slack API. This integration relies on our own custom
app (a bot) which has already been installed into the workspace. It sends people the notices they asked to get on
Slack, welcomes new members, adds and removes officers on the exec channel, shows on a profile whether someone is on
Slack (a row the page fetches once it is shown, ``accounts.views.slack_line``, so a slow Slack never holds the page
up), and receives Slack's event callbacks.

Slack signs every event callback with the app's signing secret. ``slack.api.handle_event`` checks that signature and
its timestamp (five minutes at most) and refuses anything that doesn't verify. While ``SLACK_SIGNING_SECRET`` is not
set it refuses every callback, so new members get no welcome until the server has it (see :doc:`../develop/deploy`).
An event Slack sends again because our answer took over three seconds (``X-Slack-Retry-Reason: http_timeout``) is only
answered, so nobody is welcomed twice; one sent again after an error is handled. A signed callback that can't be read
(not JSON, or missing the part an event should have) is answered 200, because Slack sends again whatever gets any other
answer, and logged as an error. So is a welcome or a join that Slack refuses.

The welcome is the ``slack-welcome`` letter (:doc:`emails`), whose words officers change under People, *Emails*:
``slack.views.welcome_message`` makes its subject the heading, draws a line at each ``---`` and adds the button to the
help pages. Its body is in Slack's own formatting, sent as typed.

When ``SLACK_AUTO_JOIN`` is on (it is off unless the server sets it), the bot joins each new public channel as it is
made (``slack.api.handle_event``).

What people type (an event's name, a place) is shown in a message as it was typed. ``slack.api.typed`` escapes it for a
block, and ``slack_post`` does it for a plain ``text``, so only blocks can hold a named link or a mention.

API Methods
-----------
.. automodule:: slack.api
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: slack.views
    :members:
    :undoc-members:
