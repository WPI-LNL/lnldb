===========================
How the LNLDB Fits Together
===========================

This page is the map: what each app holds, how a request becomes a page, who is allowed to do what, and how the apps
depend on each other. Read it before your first change. :doc:`contribute` covers setup and the rules for changes, and
:doc:`front-end` covers how pages look.

The apps
========

One Django app per area. Templates for all of them are in ``site_tmpl/``, not inside the apps.

.. list-table::
   :header-rows: 1

   * - App
     - What it holds
   * - ``events``
     - Events, clients (``Organization``), services and price lists, crew chiefs, hours, check-in, crew chief reports,
       the post-event survey, calendars, and Home. The app most of the site depends on. See :doc:`../reference/events`.
   * - ``finance``
     - The Treasurer's books: bills and multi-bills, the Workday import queue, funds, SGA funding requests and
       budgets, encumbrances, balances and reports. See :doc:`../reference/finance` and ``finance/CLAUDE.md``.
   * - ``analytics``
     - Event analytics: what LNL did, who for, what it was worth, what was hired in, when demand comes and how the
       crew works, read from events, finance's bulk prices, trainings and PIT levels, never the ledger. See
       :doc:`../reference/analytics`.
   * - ``accounts``
     - People (the ``User`` model), Preferences, officer positions, member lists, the radio (MDC) lists, login.
   * - ``members``
     - Trainings: types, sessions and each person's record.
   * - ``meetings``
     - Meetings, attendance, minutes, attachments, meeting notices and crew lists.
   * - ``projection``
     - Projectionists, their licences and PIT levels, and adding a term's film showings at once.
   * - ``data``
     - What the whole site shares: navigation (``navigation.py``), search (``search.py``), Home's quick links and
       sections, template tags, the permission shim, redirects.
   * - ``pages``
     - Custom pages written in the admin, onboarding screens, the new member wizard.
   * - ``emails``
     - Building and sending emails (``generators.py``), and web versions of meeting notices.
   * - ``pdfs``
     - Workorder, quote and bill PDFs.
   * - ``slack``
     - Posting to Slack and the endpoint Slack calls.
   * - ``api``
     - Public, read-only endpoints for the club's website.
   * - ``devices``
     - Shared laptop passwords and who looked them up.
   * - ``inventory``
     - Only a Snipe-IT client, kept so equipment checkout can be rebuilt on it.
   * - ``helpers``
     - View mixins, form widgets, reversion comments, test helpers.
   * - ``spotify``
     - Empty; kept until production applies the migration that drops its tables.

The project itself is ``lnldb/``: settings, the URL map, WSGI, and the date formats.

From address to page
====================

``lnldb/urls.py`` mounts each app's URLs:

- ``/db/...`` is the members' side: ``/db/events/``, ``/db/clients/``, ``/db/meetings/``, ``/db/finance/``, ``/db/analytics/``,
  ``/db/members/`` and so on. ``/db/`` itself is Home.
- ``/my/...`` is a person's own pages (their events, workorders, Preferences).
- ``/list/`` is the calendars, ``/api/`` the public API, ``/admin/`` Django's admin.
- ``/<slug>/`` is a custom page from the admin. It is the last pattern, so it never hides another page.

Most views are functions. Each checks permission itself (see below), builds a context, and renders a template from
``site_tmpl/``. Every members' page extends ``base.html``, which draws the app shell: the top bar, the area's tab row,
and the page header. The shell comes from one map, ``data/navigation.py``, read by the ``data.navigation.shell``
context processor. A page never builds its own menu; give a new page a ``Link`` in that map, with the same
permission the page checks. :doc:`front-end` has the details.

Who can do what
===============

Permissions are the part of the code most worth understanding before a change. There are two layers, and most
views ask both at once.

1. **Django's own permissions**, given to groups in the admin (Officer, Active, and so on). They are global: an
   officer with ``events.approve_event`` can approve any event.
2. **Object permissions**, from ``*/perms.py`` (django-permission). They give a permission on one object to the people
   tied to it: a crew chief gets ``events.edit_event_text`` on their own event, a client's owner gets
   ``events.edit_org`` on their own client. ``events/perms.py`` lists who gets what.

A view asks ``request.user.has_perm('events.edit_event_text', event)``. Three backends answer
(``AUTHENTICATION_BACKENDS`` in settings):

- Django's ``ModelBackend`` answers only the global question, so it says no to anything with an object.
- ``data.backends.PermissionShimBackend`` answers the object question with the global permission. This is what lets
  an officer pass an object check for every event.
- django-permission's backend answers from the object rules.

So ``has_perm(perm, obj)`` is true for anyone with the global permission or tied to that object, and
``has_perm(perm)`` only for the global permission. ``User.has_perm`` also lets active superusers through everything.

Two more pieces build on this:

- **Forms that change by person.** ``data.forms.FieldAccessForm`` makes each field editable, read-only or hidden
  depending on the person's permissions on the object. The event form, client form and profile form use it.
- **View mixins** in ``helpers/mixins.py``: ``HasPermMixin`` (global permission) and ``HasPermOrTestMixin`` (the
  view's own test, usually an object permission, or else the global permission).

Who someone is
==============

Everyone has one ``accounts.User``. Groups say what they are: Active, Officer, Associate, Away, Inactive and Alumni are
LNL members (``User.is_lnl``). Anyone in none of them is a client or an unaffiliated account. Accounts are made the
first time someone logs in with WPI (SAML), or when they are picked from the WPI directory in a people picker
(``accounts/lookups.py``), so a client contact or a meeting attendee can be added before they ever log in.

History
=======

django-reversion keeps a history of the models registered with ``@reversion.register``. Its middleware wraps every
POST in one revision, and ``helpers.revision.set_revision_comment`` adds a comment such as "Approved - Fields changed:
description". A model saved through a view must be registered, or saving fails with ``RegistrationError``. Event and
client pages show this history.

How the apps depend on each other
=================================

- **Events is the hub.** Finance, meetings, accounts, pdfs, emails, slack and the API all read the events models.
  Events reads finance in a few places (Home's billing counts, the event page's money summary and next step, the
  Workday form), each with an import inside the function, because finance already imports events. The one
  top-level import is ``events/admin.py``, which shows bills on an event in the admin.
- **Finance owns billing.** Bills and multi-bills are ``finance.models.Billing`` and ``MultiBilling``, pointing at
  ``events.BaseEvent``. Once an event is reviewed, its billing is finance's. Before changing the events models, read
  ``docs/plans/events-overhaul-dependencies.md``.
- **Analytics reads events and finance**, and nothing imports it. It prices shows with ``finance.activity``, draws its
  reports with finance's report pieces, and asks ``finance.models.client_type_answer`` what sort of client an event was
  for, so its figures and finance's can't disagree. Its Crew page also reads hours, check-ins and crew chiefs from
  events, trainings from ``members`` and PIT levels from ``projection``, and asks ``events.reports.duties`` who owes a
  report.
- **Meetings** list events in notices and use ``events.cal`` for invites.
- **Accounts** imports ``events.Organization`` and ``meetings.MeetingType`` for preferences and profiles.
- **data** is imported by everything for navigation, template tags and forms, and imports from other apps only
  inside functions.

Old code still in the tree
==========================

Some code is no longer used but hasn't been removed yet. Docstrings mark it as unused. The main pieces:

- The 2012 ``Event`` model and its forms, kept so old events still open.
- django-watson registrations in ``accounts``, ``events`` and ``meetings``: nothing searches through it.
- The ``spotify`` app, until production applies its last migration.

``docs/plans/dead-code-cleanup.md`` tracks what goes next. The root ``CLAUDE.md`` lists features that were removed on
purpose and must not come back.

Where to read next
==================

- :doc:`contribute`: setup, tests, dependencies, migrations.
- :doc:`front-end`: the look, the app shell, light and dark mode.
- :doc:`dev-data`: data to develop with.
- The reference page for the app you are changing, under Reference.
- ``CLAUDE.md`` at the root and in each app that has one: the rules that are easy to break.
