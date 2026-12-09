Slack
=====

This module connects the LNLDB with our Slack workspace using the Slack API. This integration relies on our own custom
app (a bot) which has already been installed into the workspace. It posts notifications, welcomes new members, manages
channel membership and receives Slack's event callbacks; it no longer handles message reports or RT tickets.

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
