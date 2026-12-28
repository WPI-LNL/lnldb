Accounts
========

People: the one ``User`` model for members and clients, their profiles and preferences, officer positions, the radio IDs
and radios, the Secretary's pages, the new member wizard, and login. Who someone is comes from their groups
(:doc:`/develop/architecture`, "Who someone is"; "Group roles" below).

Profiles
--------

A profile (``/db/members/<id>/detail/``, ``accounts.views.UserDetailView``) opens for the person themselves. A
member's also opens for whoever has ``accounts.view_member``, and a client's or unaffiliated account's for people who
share an event or a client with them, or belong to a client associated with one of theirs, one step only
(``accounts/perms.py``). Sharing an event means both are among whoever submitted
it, asked for it or leads it as a crew chief. Its LNL contact sees those people and is not seen through it, and a
2012 event's crew are seen and see nobody through it. The viewer's own events are read once a request, and again
once an events row has been saved or deleted, so a page of names asks once more for each name.
``accounts.view_user`` opens every profile. A long list that links names asks ``perms.open_profiles`` which of them open, once for the whole list. A profile's hours
and events leave out those hidden from whoever is looking, unless the profile is their own, while its totals count
them all. An event chiefed whose report is its group's, because they are crew chief of the whole group
(``events.reports.writes_for_group``), says *group crew chief* and links the group, since that group owes one report
and counts once in the Hall of Shame.

*Edit profile* (``accounts.views.UserUpdateView``) opens for the person themselves and for whoever holds
``accounts.change_user``, ``accounts.change_membership`` or ``accounts.edit_mdc``. The last two open someone else's
with only their own fields to change. Which fields each may change is in ``accounts.forms.UserEditForm``; the rest are
shown read-only, or left out: the membership fields for anyone who may not change them (but their away date, when they
have one), and on someone else's everything else for whoever may change only the memberships or the MDC. A form sent back
says at its top how many boxes need fixing and in which parts. Making
someone with no group an associate member sends them the welcome email (:doc:`emails`), or says there is no address to send it to. Taking someone out of Officer
empties the position they held, and exec's Slack channel follows who is put in or taken out. *Change officer photo*
(on the profile, ``accounts.views.officer_photos``, ``accounts.change_membership``) sets the headshot the club's website shows.
In the admin, giving a position to someone else shows the new holder's own photo, or none.

The member lists (``accounts.views.BaseUserList`` and a class for each group, template ``users.html``,
``accounts.view_member``) are one page each, by surname, with a find box. The Associate list has a *Still a student*
box (``student_filter``, ``?student=1``), which keeps those whose class year hasn't passed and anyone with none, the
same rule as the people search (``data.search.People.still_students``). The *Unaffiliated* list needs
``accounts.view_user`` instead.

Logging in
----------

``/login/`` (``accounts.views.smart_login``) offers *Sign in with Microsoft* when ``SAML2_ENABLED`` is on, and an
LNLDB password. Someone who ticked *Always send me to Microsoft from now on* (the ``prefer_saml`` cookie) goes
straight there. ``/local/login/`` is the same page, but never sends anyone straight to Microsoft. *Forgot password?*
emails a link to set a new one. *Set an LNLDB password*, on the edit form, is for the person themselves, or
a superuser for anyone (``PasswordSetView``); someone signed out is sent to log in first.

Preferences
-----------

``/my/preferences/`` (``accounts.views.user_preferences``, ``accounts.forms.UserPreferencesForm``, template
``preferences.html``) edits the person's own ``UserPreferences``. The form shows each stored setting as tick boxes:

- ``cc_add_subscriptions`` is the *News about events you crew* row's two boxes. It decides every crew notice
  (``events.tell.ways``); card access, key ring, radio and missed check-out messages follow it too, but fall back to
  email when both are off (``tell_always``). Someone who asked only for Slack, and whom Slack can't find by their
  email address, gets the email instead (``tell_now``, and the crew email in ``events/signals.py``).
- ``cc_report_reminders`` and ``event_edited_notification_methods`` store ``email``, ``slack`` or ``all``, so their
  rows refuse to save with neither box ticked.
- ``event_edited_field_subscriptions`` always includes location, *Setup complete by*, *Starts* and *Ends*
  (``EVENT_FIELDS_ALWAYS``); the page shows them as fixed ticks. ``services`` is any save of the event's services page.
- ``crew_invites`` (*Events I'm on the crew of*, ticked at first) decides whether the invite job sends their calendar
  entries for the events they crew, each in an email of its own (``events/invites.py``).
- Meeting invites are on while any ``meeting_invite_subscriptions`` are ticked, or ``meeting_invites_all``; there is no
  separate switch (accounts migration 0043 dropped the old ``meeting_invites`` column). ``meeting_invites_all`` (*Every kind of meeting, new kinds
  too*, off at first) sends invites for every kind, kinds made later included. While it is ticked the page shows every
  kind ticked and locked (``static/js/meeting-invites.js``), and the form keeps the kinds already saved, so unticking it
  brings back the person's own picks. ``meetings.views.send_invite`` sends to anyone with ``meeting_invites_all``, or
  with the meeting's kind ticked. Someone who may not see meetings (``meetings.view_mtg``)
  is offered, and sent, only the kinds on the public calendar. When the page has no kinds to offer it draws no
  *Every kind* box either, so saving it keeps ``meeting_invites_all`` as it was.

*Crew chiefs needed*, LNL News and account notices are shown as fixed ticks: they are not stored here, and only
*Crew chiefs needed* has one in the Slack column. Light and dark mode are the top bar's switch, kept in the browser.
Saving returns to the same page.

Who can change what
-------------------

A profile's edit page (``accounts.views.UserUpdateView``, ``forms.UserEditForm``) opens for the person themselves and
for whoever may change any part of it: ``accounts.change_user`` for their details, ``accounts.change_membership`` for
groups, away date and officer title, and ``accounts.edit_mdc`` for the radio ID and the repeater guidelines answer.
Someone with only the last two gets only those fields. A locked person (``User.locked``) can change nothing of their
own, on the profile or in onboarding.

Usernames and emails are how people log in, so more is asked of them, on the site and in the admin. Only a superuser
changes a username, even their own. ``User.may_change_login`` says whose email someone may change:

- everyone may change their own;
- a superuser may change anyone's;
- someone else with ``accounts.change_user`` may change a member's or a client's, but not that of a superuser, an
  officer, another staff account or anyone with an LNLDB password, since *Forgot password?* writes to it. The profile
  form says so under the box.

A password is stricter: only the person themselves or a superuser sets one (``User.may_set_password``), on the site and
in the admin.

In the admin, only a superuser uses *Add user*, and only a superuser may change, deactivate or delete a superuser. Groups and staff status are read only there
without ``accounts.change_membership``, and only a superuser may add, change or delete a group itself (whoever has
``auth.change_group`` may look). Django's admin needs staff status, which is ticked there by hand for each officer.
Taking someone out of the Officer group on their profile takes it away again, unless they are a superuser, and says so;
it can be ticked again in the admin.

In the admin, people are found by name, nickname, username, email, WPI ID or radio ID, and wherever a person is asked
for, a name is typed. Someone who has crewed (hours, a place on a crew, a check-in or a report, ``admin.who_crewed``)
can't be deleted by anyone, because the events' crews would lose them: their page says so, and *Active* is unticked
instead. People have no old versions to put back, since each would copy their details, and every sign-in would make one;
*History* still says who changed what. Groups, officer positions, radios and the membership settings do have them.

*Impersonate* on a profile lets a superuser act as that person. ``accounts/acting.py`` writes it to the admin's log when
it begins and when it ends, by *stop impersonating* or by logging out: who, as whom and when. A superuser reads it under
*Log entries* in the admin, or in that person's *History* there; the log is read only. Someone who goes on from one
person to another is named as themselves throughout. Whoever has such a row can't be deleted, because Django deletes a
person's log with them: untick *Active* instead. A login that runs out, or one replaced by another login, has no row
for its end.

A profile shows someone's phone number, address and WPI box to themselves, to whoever has ``accounts.view_user``, and,
for people in LNL, to whoever may open the profile. People of the same client see each other's profile without them.

An account made without a password (by a people picker, a WPI login or *Add user*) has an unusable one, so its person
logs in with WPI, and can set a password from their profile. For someone with no WPI login, a superuser sets their first
one, on *Add user*, from the profile or in the admin. After that, *Forgot password?* works for them.

**A deactivated account counts nowhere,** whatever groups it is still in. ``helpers.challenges.still_here`` is the one
filter that says so, and everything that counts, offers or tells people asks it: the people pickers, the lists of
officers, active, associate and Away members, the Secretary's suggestions and count, a meeting's active members and
invites, who may take or be given a radio, key ring or temp ID, the reminder jobs, the training list, CPD authorization
and the projectionist grid. Records keep them: *All*, *Alumni* and *Inactive* mark them as deactivated, the Radio IDs
page and its files keep an ID that is still theirs (*Active and officers* and *Alumni* don't), and a past meeting,
training or event shows who was there. A box that already holds one shows them and saves.

Edit profile asks for a first name from whoever may change it; an account with none is refused nothing else. An officer
title saved for someone outside the Officer group is kept, with a warning that they have no officer permissions.

**Two people on one record:** Edit profile, Edit meeting, a training session, one person's training, someone's card
access, a film showing, a meeting's file, a projectionist's license and PITs, a term's weekly meetings and the *Edit
radios* table carry marks of what each box held (``data/since_opened.py``). A box this
person didn't touch keeps what someone else saved meanwhile, and only a box both changed stops the save, once. The radio table does it
row by row, with the message on the box (``forms.RadioForm``).

Group roles
-----------

The site finds a group by the job it does, its **role**, never by its name, so a group can be renamed and nothing else
changes. *Group roles* in the admin (``accounts.GroupRole``) says which group is Active, Officer, Associate, Away,
Inactive, Alumni and Repeater Manager, one group each, and which are Facilities Liaisons and Authorized Callers for the
page Campus Police read, any number each. A superuser changes them there, in the list; whoever may look at groups may
look. A change reaches every worker within a minute.

- **In code,** ask ``helpers.challenges.has_role(user, Role.ACTIVE, ...)`` about a person and
  ``with_role(Role.ACTIVE, ..., path='person__')`` in a query. ``has_role`` reads the person's groups, prefetched or
  not, and compares them with the roles kept in memory for a minute (``ROLE_SECONDS``), so it adds no query to a page.
  What a permission already says is asked of the permission: who may take a key ring or a radio.
- **A group with a role can't be deleted.** The admin says which role it has; give that role to another group first. A
  role that needs a group can only be moved to another, never deleted. A group that a link or a section of Home is shown
  to can't be deleted either, because with no group left everyone would see it.
- **A role with no group is nobody's.** Nobody counts as one, so nobody is let in by it: the people pickers refuse
  everyone but superusers, the officers API answers as it does with no officers, and the member list says that no group
  is set. The Secretary's page warns that its numbers are wrong, and Home tells superusers. Saving someone's groups
  with no Officer group leaves officer titles, staff status and Slack alone and says so, and with no Associate group
  says that no welcome email was sent.
- **A group made with a role's name takes the role** if no group has it (``GroupRole.take_up``), so a database or a test
  that makes its groups by hand works. Renaming a group never does. ``fixtures/groups.json`` brings the roles with the
  groups, and migration 0039 gave them to the groups that had the names.

Radio IDs
---------

The People area's *Radios* tab has four views: *Radio IDs*, *Checkout*, *My radios* and *Requests* (each below), and
shows the ones the person may open.

``/db/members/mdc/`` (``accounts.views.mdc``, template ``users_mdc.html``) lists every member's radio ID (MDC) and
the name a radio shows for it. *Members* keeps the list to *Active and officers* or to *Alumni* (``?who=active`` or
``alumni``, ``mdc.MDC_WHO``), and a file downloaded then holds the same people; LNL's own radios are in every one. Its
*Download for radios* menu has two files, both needing ``accounts.view_member``:

- *Motorola XTS/APX call list* (``mdc_raw``, template ``users_mdc_raw.csv``): one call list named ``LNL``, each
  entry the first four characters of the MDC and ``User.mdc_name`` (12 upper-case characters).
- *Motorola XPR contacts for CPS2* (``mdc_xpr_raw``): CPS2's contact import, written with ``csv`` so a comma in a
  name stays in its cell. Each member is an MDC private call: the full name cut to 16 characters, the call ID
  ``0x`` plus the first four characters of the MDC, and the MDC system ``LNL MDC 1200`` (``mdc.XPR_MDC_SYSTEM``), which
  must match the system's name in the XPR codeplug. CPS2 needs both header rows and every column, empty or not
  (``mdc.XPR_CONTACT_COLUMNS``). The lists and the file format are ``accounts/mdc.py``.

Members without an MDC are left out of both. LNL's own radios (``Radio``), such as spares that aren't any one
member's, follow the members in the table and in both files: the radio name is the radio's name in capitals, cut to 12
characters (``Radio.mdc_name``), and the XPR contact name is its name cut to 16. Whoever has ``accounts.edit_mdc``
(the Repeater Manager and Officer groups; migration ``accounts.0037`` gives it to an Officer group from before) adds, changes and removes them on *Edit radios* (``/db/members/mdc/radios/``,
``accounts.views.radios``), opened from the Checkout view; the admin has them too. Radios only read an MDC's first
four characters, so the form refuses a radio whose first four match a member's or another radio's
(``accounts.models.mdc_key``). Radios are compared by what the table holds once saved, so an MDC can move from one
radio to another, or two can swap, in one save (``forms.RadioFormSet``); a radio someone else added since the table was
opened counts too. The Radio IDs page warns of any MDC two
people or radios share, which can happen when a member's own MDC is edited. A radio the radio log has, or one that is
out, can't be removed (``forms.RadioFormSet``); untick *Can be checked out* instead.

Repeater guidelines
-------------------

Members agree to the LNL Repeater Guidelines (on the wiki, linked from *Club details*) before using LNL's
radios and repeater; this replaced the paper form (``docs/plans/radios.md``, R10 to R13).
``User.repeater_agreement`` holds the answer: not asked, *Not now*, agreed (dated in ``repeater_agreed_on``), agreed
on paper or *Revoked*. ``User.repeater_ok`` is true for either kind of agreed.

- *Revoked* is for the Repeater Manager to take repeater access away: whoever has ``accounts.edit_mdc`` sets it on
  *Edit profile*, and gives access back there by choosing another answer. The person can't agree again themselves
  (``radios.record_agreement``), and someone whose own access is revoked can't change their own answer even with that
  permission; a superuser can. They can't take a radio out, be handed one, add their own or have one approved, and the
  pages that would ask them to agree say to ask the Repeater Manager. Radio IDs lists them. It changes nothing about
  radios they already have.

- New members are asked in onboarding and may choose *Not now*. Anyone in LNL can answer later on
  ``/db/members/mdc/agreement/`` (``accounts.views.repeater_agreement``), which Checkout links to.
- Migration ``accounts`` 0030 counted everyone who already had an MDC as agreed on paper.
- Anyone in LNL still *Not asked* sees a notice at the top of Home at every visit, with *Read and agree* and *Not
  now*, until they answer (``events.views.indices.admin``, R17). That covers people already here with no MDC, and new
  members who left onboarding before its last step.
- One agreement lasts: nothing asks again when the guidelines change. Someone with ``accounts.edit_mdc`` can change
  anyone's answer, and their MDC, on *Edit profile*. The Repeater Manager group has that permission and not
  ``accounts.change_user`` (``fixtures/groups.json`` and migration ``accounts`` 0028), so its members change only those
  two fields there.
- Radio IDs lists, for whoever has ``accounts.edit_mdc``, the Officers, Active and Away members who agreed and have no
  MDC (``mdc.waiting_for_mdc``), and those never asked (``mdc.not_agreed``; *Not now* isn't listed). Home counts
  both for the Repeater Manager.

Members' radios
---------------

``Radio`` holds members' own radios beside LNL's (``docs/plans/radios.md``, R14 to R16). One with an ``owner`` is a
member's: it has a manufacturer, model and serial number, sends its owner's MDC and has none of its own, and never
goes in the MDC files, the Radio IDs page, Edit radios or Checkout. Code that means LNL's radios asks for
``Radio.objects.lnl()``. ``accounts/radios.py`` holds the rules, and each step is a ``RadioChange`` with the note left
on it, which can't be edited.

- *My radios* (``/db/members/mdc/mine/``, anyone in LNL) lists a member's radios with their status. *Add radio* asks
  for the manufacturer, model, serial number, whether they need help programming it and a note, with the paper form's
  acknowledgment ticked; it records their agreement to the repeater guidelines if they hadn't given it. The radio
  waits for approval and the Repeater Manager group is told.
- The owner retires a radio at once. A transfer to another member, who must be in LNL and have agreed, waits for the
  Repeater Manager, since the radio is reprogrammed with the new owner's MDC; the Repeater Manager group is told.
- *Requests* (``/db/members/mdc/requests/``, ``accounts.edit_mdc``) lists what waits, each with *Approve* and
  *Decline*, which take a note, then every member's radio in use with its owner's MDC, and the log. The owner is told of
  each decision, and for a transfer the new owner too, by their notification preferences
  (``events.tell.tell_always``).
- Home's Radios box counts members' radios to approve.
- Neither log (``RadioChange``, nor ``RadioMove`` for LNL's radios) can be edited or deleted on its own. Deleting a
  radio in the admin takes its logs with it, after the confirmation page lists them (``RadioAdmin`` and migration
  ``accounts`` 0032); that is the deliberate way to remove a radio added by mistake.

Radio checkout
--------------

LNL's radios ticked *Can be checked out* (``Radio.checkout``) are taken from the multi unit charger and brought back on
*Checkout* (``/db/members/mdc/checkout/``, ``accounts.views.radio_checkout``), as key rings are in the lockbox
(:doc:`access`). The plan is ``docs/plans/radios.md``. ``accounts/radios.py`` holds the rules; the form that ticks the
charger, what a check found missing and the log's table are shared with the lockbox (``helpers/moves.py``,
``partials/_move_log.html``):

- Anyone with ``accounts.use_radio`` may check a radio in or hand it off. Active, Officer, Alumni and Repeater
  Manager have it (migration ``accounts`` 0028 and ``fixtures/groups.json``). Only someone with it who has also agreed
  to the repeater guidelines can take one out or be handed one (``radios.may_hold``).
- Checking out or in asks the person to tick the other radios they can see in the charger: those marked for checkout
  that nobody holds. Each one not ticked is saved as missing on that log entry, and shows *Missing* on the Checkout
  view until a later check ticks it (``radios.flagged``). One brought back after the page was opened isn't, since the
  page didn't ask about it. A hand-off happens away from the charger and checks nothing.
- ``Radio.holder`` and ``since`` say who has a radio and since when; nobody means it is in the charger. They change only
  through ``radios.move``, which locks the row, and the admin shows them read only.
- Each move is a ``RadioMove`` in the radio log on the same page, narrowed to one radio or one person by a click. The
  log can't be edited, in the admin either.
- LNL's radios have no owner, so unlike key rings nobody is told of a move and nothing is sent however long a radio is
  out. The Repeater Manager sees the counts on Home (:doc:`data`, "Radios").
- The first check that finds a radio missing tells everyone with the Repeater Manager role, each
  in the ways they chose for *News about events you crew* in Preferences, or by email if they ticked neither
  (``events.tell.tell_always``, as the lockbox does). A radio still missing at later checks isn't told again.

New members
-----------

Home (``events.views.indices.admin``) sends an LNL member who hasn't been onboarded to the welcome page
(``/onboarding/``, ``accounts.onboarding.new_member_welcome``) at their first visit to Home after each login, until
they finish. It leads to the profile wizard (``/onboarding/wizard/``, ``OnboardingWizard``), which
asks for their details, their contact information, and then whether they agree to the LNL Repeater Guidelines (above),
a step left out for someone who already has or whose access was revoked. Each step says which it is ("Step 2 of 3"), and the last one's button
says Finish. Each step's details are saved to the profile as it is passed (``process_step``), so leaving with *Maybe
later* keeps them; the answer to the guidelines is saved at Finish. *Back* posts to the wizard (formtools'
``wizard_goto_step``), so the browser never lands on a posted page. Opening the wizard again in a second tab starts at
the first step with what was typed so far, which is kept with the login until it is finished. An address already on
file is shown as text, with a link to *Edit profile* to change it, and not asked again. The phone number isn't checked.
Finishing sets ``User.onboarded`` and points them to *Crew wanted*.
Someone whose profile is locked is sent back to Home instead, and so is anyone who isn't an LNL member: class year,
WPI box, WPI ID and the guidelines are a member's, as on the profile form. An address is saved from whichever of its
four boxes are filled.

Anyone whose profile has no first name, last name or email (``User.is_complete``) sees a banner on every page saying
they haven't finished it. It links to the wizard for a member who hasn't been onboarded, and to *Edit profile* for
everyone else.

WPI IDs
-------

A person's WPI ID (``User.student_id``) is how a card swipe at check-in finds them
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
  When two people found have the same name, each shows with their username. The name put in the box while the arrow keys move through the list is plain text (``get_result``), so a nickname's quotes show as quotes. The picker asks the directory only when nobody here matches, three letters or more were typed and the request is
  the box's own (jQuery's ``X-Requested-With`` header; the address opened any other way searches accounts only), and a search
  that found nobody is remembered for five minutes, because the page waits while the directory answers.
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

A WPI ID is digits only, nine at most (``graph.wpi_id``). One typed in onboarding or on *Edit profile* has all nine,
counted as it was typed; the directory's can be shorter, and one left as it was still saves. The admin takes a shorter
one. No path gives one ID to two accounts, since a swipe would find
the wrong person: the login and the pickers leave it blank and log it, the import lists it, and the profile, onboarding
and the admin refuse it (``graph.typed_wpi_id``). A person can fill in their own, on their profile or in onboarding, only
while it is blank. After that it takes ``accounts.change_user``, so an officer corrects a wrong one.

``STUDENT_AUTO_ID`` (off unless set) is an older source: a server whose own accounts are WPI's fills in a blank ID
from them (``accounts/ldap.py``).

The Secretary page
------------------

The Secretary tab (the ``change_membership`` permission) has two views. *Membership* (``/db/members/secretary/``,
``accounts.views.secretary_dashboard``) has the numbers a vote needs and who may be due a change of membership, under a
line naming any term whose meeting rooms still need booking. Who may be due a change comes from
``accounts.membership.membership_changes``, which the Secretary's *Active status changes* on Home counts too. The
numbers, the PIT level and the kind of meeting are *Membership settings* in the admin (``MembershipSettings``, one row),
which start as the figures below, and the page states the ones in use:

- **To activate:** associates who in the last 17 weeks worked 5 different events, at least one in each category ticked
  *Required for activation* in the admin, and came to 3 meetings of any kind, and who hold PIT 1 or higher. Those
  missing only the PIT or a category are listed apart. With no PIT level chosen, none is needed.
- **To deactivate:** Active members not on Away who in the last 8 weeks have fewer than 4 entries of hours and came to
  fewer than 4 General meetings. Either one is enough to stay off the list. With no kind of meeting chosen, every kind
  counts.
- **To make associate:** people in no group with any hours or meeting in those last 8 weeks.
- **On away status:** every Away member, with the end date or *no end date*. Nothing ends it for them.

The first two count hours only on events whose kind has *Counts for activity* ticked. A row of hours with none in it, as
an old check-in left, counts for none of these.

Every list is by last name. These are suggestions: nobody's group changes until someone changes it on their profile.

*Terms and meetings* (``/db/members/secretary/terms/``, ``accounts/secretary.py``) shows one academic year
(``?year=2026`` for 2026 to 2027): a card for each term with its days of classes, its weekly meetings
(``meetings.TermMeeting``, see :doc:`meetings`) and the calendar notes in the days it counts, and above them *Rooms to
book*. Its pages change a term's days of classes, a term's meetings, and add a new year's terms. Each needs
``events.change_term`` as well as ``change_membership``, and adding a year needs ``events.add_term`` too; events
migration 0079 gave the Officer group both terms permissions. Making a weekly meeting's meetings for the term needs
``meetings.create_mtg`` as well, and moving them after a change ``meetings.edit_mtg`` (:doc:`meetings`). The edit buttons show only to someone who has them.
Notes are added and changed on the Calendar page's own pages, which come back here.

The Hall of Shame (``/db/members/shame/``, ``accounts.view_member``) lists active members with a crew chief report due on an
event that is over, and how many are missing. No menu or page links to it.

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

-----

Membership suggestions
----------------------
.. automodule:: accounts.membership
    :members:
    :undoc-members:

-----

Radio IDs and files
-------------------
.. automodule:: accounts.mdc
    :members:
    :undoc-members:

-----

Radios
------
.. automodule:: accounts.radios
    :members:
    :undoc-members:

-----

Terms and meetings
------------------
.. automodule:: accounts.secretary
    :members:
    :undoc-members:

-----

WPI directory
-------------
.. automodule:: accounts.graph
    :members:
    :undoc-members:

-----

Acting as someone
-----------------
.. automodule:: accounts.acting
    :members:
    :undoc-members:

-----

Object permissions
------------------
.. automodule:: accounts.perms
    :members:
    :undoc-members:

-----

Lookups
-------
.. automodule:: accounts.lookups
    :members:
    :undoc-members:
