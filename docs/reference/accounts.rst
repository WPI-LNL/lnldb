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

MDC numbers
-----------

``/db/members/mdc/`` (``accounts.views.mdc``, template ``users_mdc.html``) lists every member's radio ID (MDC) and
the name a radio shows for it. Its *Download for radios* menu has two files, both needing ``accounts.view_member``:

- *Motorola XTS/APX call list* (``mdc_raw``, template ``users_mdc_raw.csv``): one call list named ``LNL``, each
  entry the first four characters of the MDC and ``User.mdc_name`` (12 upper-case characters).
- *Motorola XPR contacts for CPS2* (``mdc_xpr_raw``): CPS2's contact import, written with ``csv`` so a comma in a
  name stays in its cell. Each member is an MDC private call: the full name cut to 16 characters, the call ID
  ``0x`` plus the first four characters of the MDC, and the MDC system ``LNL MDC 1200`` (``XPR_MDC_SYSTEM``), which
  must match the system's name in the XPR codeplug. CPS2 needs both header rows and every column, empty or not
  (``XPR_CONTACT_COLUMNS``).

Members without an MDC are left out of both.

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
