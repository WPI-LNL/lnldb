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

Radio IDs
---------

The People area's *Radios* tab has two views: *Radio IDs* and *Checkout* (below).

``/db/members/mdc/`` (``accounts.views.mdc``, template ``users_mdc.html``) lists every member's radio ID (MDC) and
the name a radio shows for it. *Members* keeps the list to *Active and officers* or to *Alumni* (``?who=active`` or
``alumni``, ``views.MDC_WHO``), and a file downloaded then holds the same people; LNL's own radios are in every one. Its
*Download for radios* menu has two files, both needing ``accounts.view_member``:

- *Motorola XTS/APX call list* (``mdc_raw``, template ``users_mdc_raw.csv``): one call list named ``LNL``, each
  entry the first four characters of the MDC and ``User.mdc_name`` (12 upper-case characters).
- *Motorola XPR contacts for CPS2* (``mdc_xpr_raw``): CPS2's contact import, written with ``csv`` so a comma in a
  name stays in its cell. Each member is an MDC private call: the full name cut to 16 characters, the call ID
  ``0x`` plus the first four characters of the MDC, and the MDC system ``LNL MDC 1200`` (``XPR_MDC_SYSTEM``), which
  must match the system's name in the XPR codeplug. CPS2 needs both header rows and every column, empty or not
  (``XPR_CONTACT_COLUMNS``).

Members without an MDC are left out of both. LNL's own radios (``Radio``), such as spares that aren't any one member's,
follow the members in the table and in both files: the radio name is the radio's name in capitals, cut to 12 characters
(``Radio.mdc_name``), and the XPR contact name is its name cut to 16. Whoever has ``accounts.edit_mdc`` (the Repeater
Manager group) adds, changes and removes them on *Edit radios* (``/db/members/mdc/radios/``,
``accounts.views.radios``), opened from the Checkout view; the admin has them too. Radios only read an MDC's first four
characters, so the form refuses a radio whose first four match a member's or another radio's
(``accounts.models.mdc_key``). Radios are compared by what the table holds once saved, so an MDC can move from one
radio to another, or two can swap, in one save (``forms.RadioFormSet``), and the Radio IDs page warns of any MDC two people or radios share, which can happen
when a member's own MDC is edited. A radio the radio log has, or one that is out, can't be removed
(``forms.RadioFormSet``); untick *Can be checked out* instead.

Repeater guidelines
-------------------

Members agree to the LNL Repeater Guidelines (on the wiki, ``settings.REPEATER_GUIDELINES_URL``) before using LNL's
radios and repeater; this replaced the paper form (``docs/plans/radios.md``, R10 to R13).
``User.repeater_agreement`` holds the answer: not asked, *Not now*, agreed (dated in ``repeater_agreed_on``) or agreed
on paper. ``User.repeater_ok`` is true for either kind of agreed.

- New members are asked in onboarding and may choose *Not now*. Anyone in LNL can answer later on
  ``/db/members/mdc/agreement/`` (``accounts.views.repeater_agreement``), which Checkout links to.
- Migration ``accounts`` 0030 counted everyone who already had an MDC as agreed on paper.
- Anyone in LNL still *Not asked* sees a notice at the top of Home at every visit, with *Read and agree* and *Not
  now*, until they answer (``events.views.indices.admin``, R17). That covers people already here with no MDC, and new
  members who left onboarding before its last step.
- One agreement lasts: nothing asks again when the guidelines change. The Repeater Manager (``accounts.edit_mdc``)
  can change anyone's answer on their profile.
- Radio IDs lists, for whoever has ``accounts.edit_mdc``, the Officers, Active and Away members who agreed and have no
  MDC (``views.waiting_for_mdc``), and those never asked (``views.not_agreed``; *Not now* isn't listed). Home counts
  both for the Repeater Manager.

Members' radios
---------------

``Radio`` holds members' own radios beside LNL's (``docs/plans/radios.md``, R14 to R16). One with an ``owner`` is a
member's: it has a manufacturer, model and serial number, sends its owner's MDC and has none of its own, and never
goes in the MDC files, the Radio IDs page, Edit radios or Checkout. Code that means LNL's radios asks for
``Radio.objects.lnl()``. ``accounts/radios.py`` holds the rules, and each step is a ``RadioChange`` with the note left
on it, which can't be edited.

- *My radios* (``/db/members/mdc/mine/``, anyone in LNL) lists a member's radios with their status. *Add a radio* asks
  for the manufacturer, model, serial number, whether they need help programming it and a note, with the paper form's
  acknowledgment ticked; it records their agreement to the repeater guidelines if they hadn't given it. The radio
  waits for approval and the Repeater Manager group is told.
- The owner retires a radio at once. A transfer to another member, who must be in LNL and have agreed, waits for the
  Repeater Manager, since the radio is reprogrammed with the new owner's MDC; the Repeater Manager group is told.
- *Requests* (``/db/members/mdc/requests/``, ``accounts.edit_mdc``) lists what waits, each with Approve and Turn down
  and a note, then every member's radio in use with its owner's MDC, and the log. The owner is told of each decision,
  and for a transfer the new owner too, by their notification preferences (``events.tell.tell_always``).
- Home's Radios box counts members' radios to approve.
- Neither log (``RadioChange``, nor ``RadioMove`` for LNL's radios) can be edited or deleted on its own. Deleting a
  radio in the admin takes its logs with it, after the confirmation page lists them (``RadioAdmin`` and migration
  ``accounts`` 0032); that is the deliberate way to remove a radio added by mistake.

Radio checkout
--------------

LNL's radios ticked *Can be checked out* (``Radio.checkout``) are taken from the multi unit charger and brought back on
*Checkout* (``/db/members/mdc/checkout/``, ``accounts.views.radio_checkout``), as key rings are in the lockbox
(:doc:`access`). The plan is ``docs/plans/radios.md``. ``accounts/radios.py`` holds the rules:

- Anyone with ``accounts.use_radio`` may check a radio in or hand it off. Active, Officer, Alumni and Repeater
  Manager have it (migration ``accounts`` 0028 and ``fixtures/groups.json``). Only a member of Active, Officer or
  Alumni who has agreed to the repeater guidelines can take one out or be handed one (``radios.may_hold``).
- Checking out or in asks the person to tick the other radios they can see in the charger: those marked for checkout
  that nobody holds. Each one not ticked is saved as missing on that log entry, and shows *Missing* on the Checkout
  view until a later check ticks it (``radios.flagged``). A hand-off happens away from the charger and checks nothing.
- ``Radio.holder`` and ``since`` say who has a radio and since when; nobody means it is in the charger. They change only
  through ``radios.move``, which locks the row, and the admin shows them read only.
- Each move is a ``RadioMove`` in the radio log on the same page, narrowed to one radio or one person by a click. The
  log can't be edited, in the admin either.
- Radios have no owner, so unlike key rings nobody is told of a move and nothing is sent however long a radio is out.
  The Repeater Manager sees the counts on Home (:doc:`data`, "Radios").
- The first check that finds a radio missing tells everyone in the Repeater Manager group (``radios.MANAGERS``), each
  in the ways they chose for *News about events you crew* in Preferences, or by email if they ticked neither
  (``events.tell.tell_always``, as the lockbox does). A radio still missing at later checks isn't told again.

New members
-----------

Home (``events.views.indices.admin``) sends an LNL member who hasn't been onboarded to the welcome page
(``/onboarding/``, ``accounts.onboarding.new_member_welcome``) on their first visit only. It leads to the profile
wizard (``/onboarding/wizard/``, ``OnboardingWizard``), which asks for their details, their contact information,
and then whether they agree to the LNL Repeater Guidelines (below), a step left out for someone who already has. The
phone number isn't checked. Finishing sets ``User.onboarded``. Until then, the
members' pages show a "finish your profile" banner linking to the wizard.

WPI IDs
-------

A person's WPI ID (``User.student_id``, shown as *Student ID*) is how a card swipe at check-in finds them
(``events.views.crew``), and it goes on the card access request sheets. WPI's Microsoft directory keeps it as
``employeeId``, and ``accounts/graph.py`` fills it in from there:

- **When a WPI login makes a new account** (``SAML2_AUTH`` ``TRIGGER.CREATE_USER``, ``graph.fill_wpi_id``), once. The
  directory is asked by ``onPremisesSamAccountName``, which is the login's username (the ``username`` claim on
  Entra's single sign-on app; the email is ``mail``). If it can't be reached, the person still signs in, and the ID
  stays blank for onboarding or an officer to fill.
- **When a people picker makes an account** from the directory (``graph.search_or_create_users``), from the same answer.
  The account's username is the person's ``onPremisesSamAccountName``, as a login's is, so their first login finds the
  account the picker made (ignoring case) instead of making a second; someone without one can't log in through WPI and
  isn't offered. An account that already had the username is left alone, since it may be someone else's.
- **Once, for accounts made before:** ``python manage.py import_wpi_ids``, run on the server, which has the Graph
  app's secret. It reads the whole directory (``graph.everyone``) and gives an account its ID only when the match is
  plain: its username is the person's ``onPremisesSamAccountName`` and its email isn't another person's ``mail``, or,
  with no username match, its email is one person's ``mail`` and no other account's; and the last names agree when
  both are known, so an old account holding a username WPI gave to someone new isn't taken for them. Anything else is
  listed as doubtful (two people, two accounts reaching one person, a different last name), as is an ID already on
  another account. Without ``--save`` it only lists what it would do, each match as username and directory address,
  never the ID. ``--replace`` changes an ID an account already has when the directory's differs; nothing else does.
  It also lists accounts whose username is a directory ``mailNickname`` but nobody's login name, which the pickers made
  before they used the login's username and may be a second account for someone.

A WPI ID is digits only, nine at most (``graph.wpi_id``). No path gives one ID to two accounts, since a swipe would find
the wrong person; the login and the pickers leave it blank and log it, and the import lists it. Onboarding still asks
for the ID, already filled in when the directory had it.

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
