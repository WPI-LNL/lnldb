Data
====

This module holds what the whole site shares: navigation, search, Home's quick links and sections, template tags, form
tools, Markdown, the permission shim, the limit on wrong passwords, redirects, website notices, the scheduled jobs and
where files are kept. :doc:`../develop/front-end` explains navigation, search and the template tags.

The Django admin
----------------

``lnldb/admin_site.py`` groups the admin's lists by the job they are for, on its front page and in the menu beside
every list. **To place a new list, add its** ``app.Model`` **to a section in** ``SECTIONS``, or to ``LOGS`` when nobody
changes it there. One that isn't placed shows under *Everything else*, and ``data/tests/test_admin_site.py`` fails until
it is. The front page starts with *Shortcuts* to what is changed most (``OFTEN``), a row of buttons, and with what is changed on the site instead
(``ON_THE_SITE``: emails, bills, charges and so on), and its search narrows the lists by name or section. A list shows only
to whoever may open it. *View on site* stays on the site the admin is on, whatever *Sites* says.

The admin looks like the rest of the site. Its bar has an amber *Admin* tag and a warning in place of the site's areas.
``site_tmpl/admin/base_site.html`` has the bar and the colors (Django's own variables, given LNL's values), and ``static/css/admin.css`` the
shapes. Light or dark is the site's own choice, both ways. ``site_tmpl/admin/pagination.html`` puts the site's pager
(``{% admin_pager %}``) under every list. There are no other admin templates here, and neither is a copy of Django's. ``helpers/admin.py`` holds what the lists share:

- ``VersionAdmin``: every change is in the history, and an old version can be put back.
- ``ReadOnlyAdmin``: a log, which nobody changes there. ``OldRecordAdmin`` is the same for the rows of an event, a client
  or a meeting, which still go when that is deleted.
- ``SuperuserRepairs``: money records changed on finance's pages; only a superuser can change one here.
- ``OneRowMixin``: a page of settings. Its link opens the form, and the row can't be deleted or added twice.
- ``OrderedListAdmin``: a list with an order and an *Active* tick, both changed in the list.
- ``KeepsMixin``: refuses to delete a row the site needs, from its page and from the list. ``kept`` gives the reasons and
  ``instead`` what to do. ``kept_by`` names the relations whose rows a deletion would take along or empty, such as an
  event's crew. ``KeepsPurposeMixin`` keeps every row with a ``purpose``. The page that refuses says what to do instead,
  then why (``site_tmpl/helpers/admin_delete_confirmation.html``).
- ``PicksMixin``: ``autocomplete_fields`` for whoever may open the list they search. Anyone else gets the plain menu, or a
  box for the number where the field is in ``raw_id_fields``.
- ``CopiesMixin`` (part of ``VersionAdmin``): *Duplicate*, on a record's page and beside each row of its list. It opens
  the form for a new record filled in from that one, with the rows under it, and nothing is saved until the form is. What
  only one record can be, such as a purpose or the default, stays with the one copied, and so do its files. ``copies =
  False`` turns it off, as for events, money and other records of what happened.
- ``KEPT_FILES``: the ``formfield_overrides`` of a list or an inline with a private file. Its box names the file as it was
  uploaded, not where it is stored.
- ``titled``: a filter under a title of its own, where the field's name isn't plain words.
- ``flag_action``: sets a field on the ticked rows and records each one, which ``queryset.update`` doesn't.

A list that sets ``name_in_pickers(row)`` says what its rows are called in those pickers, such as an event's name with its
date. No picker has the icon that deletes what is picked, and in a list pickers have no icons (``base_site.html``).

The side menu stays where it was scrolled to on the next page, and moves only when the open list would be out of sight.
A list's filters hide and show from their heading, on every list at once, and the heading says *(on)* while some are in
use. Both are in ``base_site.html``.

The same test opens every list, add page and change page as a superuser, an officer and the AVP, and checks that no list
asks the database more as it grows.

**Who edits what.** Officers edit every list but those a change could break the site with: groups and their roles,
superusers, officer positions, the site's address, and records whose own pages keep them in step (finance's money records,
card access and temp ID requests). The AVP edits every list about events, clients and prices. On an event, the AVP keeps what comes before billing
(reviewing it, its charges, price list, payer and SGA funding, quotes and seeing its prices) and leaves billing,
closing and clients' billing checks to the Treasurer and officers. ``accounts/reference.json`` gives both groups this,
and ``load_reference`` adds it to a database that already has the groups. ``SUPERUSERS`` in
``data/tests/test_admin_site.py`` names what is left out. A new list needs its permissions in the file, or a line there.

Club details
------------

What the club is called on by the outside, and by the site's own mail, is one row in the admin (*Club details*,
``ClubDetails``): the club's address and each officer's, the lists the site emails, the phone, the street address, the
links to the wiki, the website, the photos and Slack, and what Campus Police are asked to do on the authorization page.
Bills, quotes, group documents, multi-bills, the BRF and FRRF PDFs, emails and pages all read it. A PDF
already kept is not drawn again.

Python reads it with ``ClubDetails.load()`` and a template with ``{% club_details as club %}`` (``lnldb_tags``). Never type
one of these addresses into a template: ``data/tests/test_club_details.py`` fails on it.

``load`` is from ``helpers.settings_row.SettingsRow``, which *Event rules* (:doc:`events`) uses too. It reads the row once
a request or scheduled job, and each time in any other command. With no row it gives the fields' defaults. The row can't be deleted, and
there is never a second.

``load_reference`` makes the row from ``data/reference.json``, and fills in only the fields that are empty on a row that
is there. These used to be settings (``EMAIL_TARGET_T`` and the others), which are gone. Some addresses stay in ``lnldb/settings.py``:

- The From addresses, because the mail server only sends from an address it has been set up for.
- ``WEBMASTER_EMAIL``, for error mail, which has to go out when the database is down. ``500.html`` types its address for
  the same reason.

Quick links
-----------

The row of links at the top of Home comes from ``QuickLink``, edited in the admin site (*Home and the website > Quick links*). Each
link has a name, an address, a Bootstrap Icons name, a color, an order and a *Shown* switch. Its groups decide who
sees it: a link with no groups shows to every LNL member, and one with groups only to members of one of them. People
outside LNL never see quick links. ``QuickLink.objects.visible_to(user)`` applies these rules, and Home's view
(``events.views.indices.admin``) passes the result to ``admin.html``.

A full address (``https://...``) opens in a new tab; a page on the LNLDB (``/db/...``) opens in place. The color
tints the chip behind the icon and is mixed toward the text color for the icon, so any color stays readable in
light and dark mode. Links are edited only in the Django admin; Home has no button for it. An old version of a link, a Home section, a
redirect or a website notice can be put back from its *History* there. The links Home starts with are in
``data/reference.json``.

Home sections
-------------

``events/home.py`` builds Home from sections, each with its own rule for who it is for (the docstring there lists
them). Each sits in a place: the check-in bar at the top; the main column (to do after your events, your next
events, next meeting, needs a chief, waiting for approval, and a client's upcoming requests); the side column
(billing and money, this term); and the foot (what is on in the next few days, ``LANDING_TIMEDELTA`` hours rounded
to days).

``HomeSection`` (admin: *Home and the website > Home sections*) has one row per section, from
``data/reference.json``. A row can take its section off Home (*Shown*), move it within its place
(*Order*), and keep it to some groups. Groups only narrow a section: it still needs the permission its own page checks.
A section with no row shows in its default order, so a section added in code appears without a migration. The sections
themselves are code (``HOME_SECTIONS`` in ``data/models.py``), so the admin deletes no row, and adds one only for a
section that has none: a role's section comes with its officer position (in the file's ``installs`` tier), so a
database without the position, such as the tests', has no row for it.

A row can also be tied to officer positions (*Positions*, ``accounts.Officer``), which makes the section that role's
work (``docs/plans/home-by-role.md``). It then shows only to the people who hold one of those positions or stand in
for one (an interim or officer-elect position, whose *Stands in for* names it), in a box of its own at the top of
Home headed with the person's own position title (``.lnl-role``). Nobody else sees it, whatever their permissions;
the page it links to stays open to them. It still needs its page's permission too. ``data/reference.json`` ties
*Requests waiting for an answer* to Vice President and *Billing and money* to Treasurer, and ``accounts``
0016_production_rows set *Stands in for* on each "Interim X" and "X-Elect" position production had to "X", by exact
title and only where a position was found.

For a role that is a group rather than an officer position (Repeater Manager), a row can be tied to *Role groups*
instead. The section then shows only to members of those groups, in a box of its own at the top of Home headed with
the group's name, after the officer position's box. Someone who is an officer and in a role group gets both boxes
(``events.views.indices.admin`` builds them, ``Section.block`` names the group). It still needs its page's
permission. *Groups* only narrows a section in its usual place.

- **Check in** shows while ``events.crew.events_for`` (the check-in page's own rule) has an event, or
  *Check out* while the person is checked in to one.
- **Next meeting** lists up to two meetings in the next two weeks, of the types the person attended in the last six
  months, or for someone who has attended none the kind that keeps a member Active (General, unless *Membership
  settings* in the admin says another). It links to the meeting for people with
  ``meetings.view_mtg_attendance``.
- **This term** counts the person's events crewed, hours and meetings of that kind since the current WPI term began
  (``events.terms.term_for``). It counts every kind of event, so it can differ from the Secretary's dashboard, which
  takes only kinds that count toward activation and looks back a set number of weeks. It is left out on a day no term
  covers.
- **Missing a chief this week** (the Vice President's) is *Needs a chief* for the next week (*Event rules*), as the daily
  ``events-with-no-lead`` email has it, with what each event is missing. It leaves out films by their kind, since a
  film's chief is the Head Projectionist's to find; an event that only books a projection service stays in.
- **Crew wanted** (the Vice President's) lists Event Production's coming events with wanted crew rows nobody fills
  yet, and how many have asked, from the Crew wanted page (``events.interest.openings``). Above
  them, for those who read the answers (``events.see_crew_interest``), it counts the answers to each open call for
  crew chief interest, each linking to its *Answers* page.
- **Card access** (the President's) counts access waiting to go to the SAO (``access.change_access``) and temp ID
  requests waiting for approval (``access.approve_tempidrequest``).

- **No payer yet** (the Treasurer's) lists confirmed events in the next three weeks (*Event rules*) that nobody is down to pay
  for, by the same rule as the weekly ``missing-payers`` email (``events.jobs.without_payer``).
- **Unpaid bills** (the Treasurer's) counts every bill not yet paid in full and the total owed, and lists the five owed
  longest, from ``finance.calculators.billing_receivables``, as the finance dashboard does. It links to the finance
  Events page filtered to *billed, not received*.
- **This fiscal year** (the Treasurer's) adds up the year's events with ``finance.calculators.billing_totals`` (each
  event in the year it ran in, multi-bill shares included): billed, still owed, and *received against bills*, which
  is billed less still owed, so the three always add up. Money received beyond a bill is on the finance pages, not
  here.

- **Films needing details** (the Head Projectionist's) lists, soonest first, each week still waiting for a title
  (``projection.film_showings.placeholders``, for those who may fill them in) and each coming advertised film
  showing with no poster, release year, runtime or rating (``events.home.FILM_DETAILS``; the blurb isn't needed).
- **Projectionists needed** (the Head Projectionist's) lists confirmed films in the next three weeks missing a chief
  (``events.crew.chief_gaps``) or with wanted crew rows nobody fills yet. Films are found by their kind.
- **Film nights this week** (the Head Projectionist's) lists films in the next seven days with their chiefs, as
  *Happening soon* does.
- **Not on the films page yet** (the Head Projectionist's) lists coming film showings with a Public night but
  *Advertise* unticked. A members-only showing has no Public night, so it isn't listed.

- **Meeting notices to write** (the Secretary's) lists meetings in the next week (further, for a type that needs
  longer notice) of a type that needs notice (General and Exec) with no notice written or scheduled: the ``nudge-meeting-notices`` email's rule, further ahead.
  Each has *Write notice*.
- **Attendance to record** and **Minutes to write** (the Secretary's) list meetings of those types from the last 30
  days with nobody marked present, or with no open minutes, each with a button to the meeting's edit page.
- **Active status changes** (the Secretary's) counts the Membership page's suggestions
  (``accounts.membership.membership_changes``): to activate, waiting on the PIT, missing a required category, to
  deactivate, to associate and on Away, each linking to that page, where the names are.

- **Temp IDs to put in** (the Advisor's) lists approved temp IDs, not physical temp IDs, waiting to be put into WPI's
  system, soonest first, each linking to its request: the Temp IDs page's queue.
- **Trainings expiring in the next month** (the Technical Director's) lists active members whose training that counts
  (``members.models.current_standing``) runs out in the next 30 days, soonest first, with the training type.
- **Scheduled jobs** (the Webmaster's) says when the scheduled jobs have stopped (``data.jobs.quiet_since``) and lists
  each job whose last run failed with the first line of its message, linking to the job runs in the admin.
- **Members missing details** (the Webmaster's) lists active members and officers with no WPI ID, first name, last
  name or email, saying which, each linking to the person.

- **Radios** (the Repeater Manager's) counts members' radios and transfers to approve, linking to Requests; LNL's
  radios out of the charger and missing from it, linking to the Checkout view; and radio IDs two people or radios
  share, members who agreed to the repeater guidelines with no radio ID and members who haven't answered, linking to
  Radio IDs (:doc:`accounts`, "Radio checkout"). It needs ``accounts.edit_mdc``. Repeater Manager is a group, not an
  officer position: ``data/reference.json`` keeps the section to the group's role, in its block at the top of Home.

``data/reference.json`` ties the President's, Vice President's, Treasurer's, Head Projectionist's, Secretary's,
Advisor's, Technical Director's and Webmaster's sections to their positions by exact title.

The box above every section that asks a member to read the repeater guidelines isn't a section: it shows to each member
who hasn't answered, at every visit, and the admin can't turn it off (:doc:`accounts`).

Commands for a database's rows
------------------------------
- ``load_reference`` adds the club's lists from each app's ``reference.json`` (``data/reference.py``), after every
  ``migrate``.
- ``devdata`` fills a development database with those and invented rows from each app's ``devdata.py``
  (``data/devdata.py``, :doc:`../develop/dev-data`).
- ``clean_production`` runs once, on deploy day after ``load_reference``: it takes away the grants this release takes
  from Officer and the AVP group, the permissions no code defines and the ``test`` group, links to clients that are
  gone, placeholder descriptions and the tables no code uses. Without ``--apply`` it only prints (:doc:`../develop/deploy`).

Models
------
.. automodule:: data.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: data.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: data.forms
    :members:
    :undoc-members:

.. automodule:: data.since_opened
    :members:

-----

Markdown
--------
An LNL member can put a picture in any Markdown box with the editor's picture button, or by dragging or pasting one in
(``data.views.picture_upload``). It is shrunk to fit 1600 pixels, saved as WebP without its metadata, and kept in the
public store under a name nobody can guess. The site sends it from ``/db/pictures/<name>.webp`` (``data.views.picture``),
so Markdown shows it whatever the store is, and an email can too. Anyone who has the address can open it, so the closed
minutes box says so.

Each picture is a row in the admin's *Pictures in Markdown* (``data.models.Picture``): who uploaded it and when, and
whether any text on the site still uses it. That looks in every text column of every table, so a new Markdown box is
counted without a list to keep, but not in old versions in the history or in emails already sent. Officers can delete
one to take it down, and its address stops working. *Delete the unused ones* deletes the ticked pictures no text uses,
and keeps any uploaded in the last 30 days, since a picture goes up before its form is saved. Nothing deletes pictures
by itself: an email already sent may still show one.

.. automodule:: data.markdown
    :members:

-----

Sign-in and permission backends
-------------------------------
.. automodule:: data.backends
    :members:
    :undoc-members:

-----

Days and moments
----------------
.. automodule:: data.dates
    :members:
    :undoc-members:

-----

Scheduled jobs
--------------
:doc:`../develop/deploy` lists every job and when it runs.

.. automodule:: data.jobs
    :members:

-----

Where files are kept
--------------------
.. automodule:: data.storage
    :members:

-----

Middleware
----------
.. automodule:: data.middleware
    :members:

-----

Pictures
--------
.. automodule:: data.images
    :members:

-----

Phone numbers
-------------
.. automodule:: data.phones
    :members:
