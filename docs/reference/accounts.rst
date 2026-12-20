Accounts
========

This module is used to maintain user accounts and profile information.

Preferences
-----------

``/my/preferences/`` (``accounts.views.user_preferences``, ``accounts.forms.UserPreferencesForm``, template
``preferences.html``) edits the person's own ``UserPreferences``. The form shows each stored setting as tick boxes:

- ``cc_add_subscriptions`` is the *News about events you crew* row's two boxes. It decides every crew notice
  (``events.tell.ways``); card access messages fall back to email when both are off (``tell_always``).
- ``cc_report_reminders`` and ``event_edited_notification_methods`` store ``email``, ``slack`` or ``all``, so their
  rows refuse to save with neither box ticked.
- ``event_edited_field_subscriptions`` always includes location, setup time, start time and end time
  (``EVENT_FIELDS_ALWAYS``); the page shows them as fixed ticks. ``services`` is any save of the event's services page.
- ``meeting_invites`` is set on save from whether any ``meeting_invite_subscriptions`` are ticked, or
  ``meeting_invites_all``, so there is no separate switch. ``meeting_invites_all`` (*Every kind of meeting, new kinds
  too*, off at first) sends invites for every kind, kinds made later included. While it is ticked the page shows every
  kind ticked and locked (``static/js/meeting-invites.js``), and the form keeps the kinds already saved, so unticking it
  brings back the person's own picks. ``meetings.views.send_invite`` sends to anyone with ``meeting_invites_all``, or with ``meeting_invites`` and
  the meeting's kind ticked.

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

Members without an MDC are left out of both. LNL's own radios (``Radio``), such as spares that aren't any one member's,
follow the members in the table and in both files: the radio name is the radio's name in capitals, cut to 12 characters
(``Radio.mdc_name``), and the XPR contact name is its name cut to 16. Officers with ``accounts.edit_mdc`` add, change and
remove them on *LNL radios* (``/db/members/mdc/radios/``, ``accounts.views.radios``); the admin has them too. Radios
only read an MDC's first four characters, so the form refuses a radio whose first four match a member's or another
radio's (``accounts.models.mdc_key``), and the MDC page warns of any MDC two people or radios share, which can happen
when a member's own MDC is edited.

New members
-----------

Home (``events.views.indices.admin``) sends an LNL member who hasn't been onboarded to the welcome page
(``/onboarding/``, ``accounts.onboarding.new_member_welcome``) on their first visit only. It leads to the profile
wizard (``/onboarding/wizard/``, ``OnboardingWizard``), which asks for their details and then their contact
information. The phone number isn't checked. Finishing sets ``User.onboarded``. Until then, the
members' pages show a "finish your profile" banner linking to the wizard.

WPI IDs
-------

A person's WPI ID (``User.student_id``, shown as *Student ID*) is how a card swipe at check-in finds them
(``events.views.crew``), and it goes on the card access request sheets. WPI's Microsoft directory keeps it as
``employeeId``, and ``accounts/graph.py`` fills it in from there:

- **At every WPI login** (``SAML2_AUTH`` ``TRIGGER.BEFORE_LOGIN``, ``graph.fill_wpi_id``), when the person has none: a
  new account starts with it, and an old one gets it at its next login. The directory is asked by ``mailNickname``,
  the username. If it can't be reached, the person still signs in, and it is tried again at the next login.
- **When a people picker makes an account** from the directory (``graph.search_or_create_users``), from the same answer.
- **Once, from a file**, for accounts made before: ``python manage.py import_wpi_ids <file>`` reads Microsoft Entra's
  list of users (*Users*, *Download users*, as a CSV with ``employeeId``). It says what it would do, and saves only with
  ``--save``; an ID an account already has is changed only with ``--replace``. The file holds everyone's WPI ID, so copy
  it to the server only to run this, and delete it afterwards.

None of these change an ID a person already has, and none give an ID to a second account (two people with one ID would
make a swipe find the wrong person); that is logged and left for an officer. Onboarding still asks for it, already
filled in when the directory had it.

The Secretary page
------------------

The Secretary tab (the ``change_membership`` permission) has two views. *Membership* (``/db/members/secretary/``,
``accounts.views.secretary_dashboard``) has the numbers a vote needs and who may be due a change of membership, under a
line naming any term whose meeting rooms still need booking. Who may be due a change comes from
``accounts.views.membership_changes``, which the Secretary's *Active status changes* on Home counts too. *Terms and meetings* (``/db/members/secretary/terms/``,
``accounts/secretary.py``) shows one academic year (``?year=2026`` for 2026 to 2027): a card for each term with its days
of classes, its weekly meetings (``meetings.TermMeeting``, see :doc:`meetings`) and the calendar notes in the days it
counts, and above them *Rooms to book*. Its pages change a term's days of classes, a term's meetings, and add a new
year's terms. Each needs ``events.change_term`` as well as ``change_membership``, and adding a year needs
``events.add_term`` too; officers have all three (events migration 0079). The edit buttons show only to someone who has
them. Notes are added and changed on the Calendar page's own pages, which come back here.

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

-----

Onboarding
----------
.. automodule:: accounts.onboarding
    :members:
    :undoc-members:
