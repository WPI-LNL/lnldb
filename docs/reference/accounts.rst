Accounts
========

This module is used to maintain user accounts and profile information.

Preferences
-----------

``/my/preferences/`` (``accounts.views.user_preferences``, ``accounts.forms.UserPreferencesForm``, template
``preferences.html``) edits the person's own ``UserPreferences``. The form shows each stored setting as tick boxes:

- ``cc_add_subscriptions`` is the *You're made crew chief* row's two boxes.
- ``cc_report_reminders`` and ``event_edited_notification_methods`` store ``email``, ``slack`` or ``all``, so their
  rows refuse to save with neither box ticked.
- ``event_edited_field_subscriptions`` always includes location, setup time, start time and end time
  (``EVENT_FIELDS_ALWAYS``); the page shows them as fixed ticks.
- ``meeting_invites`` is set on save from whether any ``meeting_invite_subscriptions`` are ticked, so there is no
  separate switch. ``meetings.views.send_invite`` needs both.

Crew chief requests, LNL News and account notices are shown as fixed ticks: they are not stored here. ``theme`` is
no longer on the page (light and dark mode are the top bar's switch, kept in the browser); the column stays.
Saving returns to the same page.

Models
------
.. automodule:: accounts.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: accounts.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: accounts.forms
    :members:
    :undoc-members:
