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
     - Events, clients (``Organization``), services and price lists, crew chiefs and calls for them, hours, check-in,
       crew chief reports, GBM slides, the post-event survey, calendars, and Home. The app most of the site depends
       on. Its models and forms are packages split by subject; import from ``events.models`` and ``events.forms``.
       See :doc:`../reference/events`.
   * - ``finance``
     - The Treasurer's books: bills and multi-bills, the Workday import queue, funds, SGA funding requests and
       budgets, encumbrances, balances and reports. See :doc:`../reference/finance` and ``finance/CLAUDE.md``.
   * - ``analytics``
     - Charts and reports for officers, a tab for each topic: how many events, when, who for and what they booked, what
       the work was worth, and the crew. It reads events and their prices through finance, and keeps only what charges
       were for (its rules, and what people said), what buying each sort of equipment would cost, the milestones on its
       charts, what a volunteer's hour is valued at, how many members each group had on a day and the reports somebody kept a copy of. See :doc:`../reference/analytics` and
       ``analytics/CLAUDE.md``.
   * - ``accounts``
     - People (the ``User`` model), Preferences, officer positions, member lists, radio IDs, LNL's own radios and
       their checkout, members' own radios, the Secretary's pages, the new member wizard, login. See
       :doc:`../reference/accounts`.
   * - ``members``
     - Trainings: types, sessions and each person's record, and the CPD authorization page. See
       :doc:`../reference/members`.
   * - ``access``
     - Card access: LNL's levels in WPI's system and who holds each, why and until when; temp IDs and cards; the
       lockbox. See :doc:`../reference/access`.
   * - ``meetings``
     - Meetings, attendance, minutes, files, meeting notices and crew lists.
   * - ``projection``
     - Projectionists, their licenses and PIT levels, film showings (one at a time or a term's at once), and the public
       films page.
   * - ``data``
     - What the whole site shares: navigation (``navigation.py``), search (``search.py``), Home's quick links and
       sections, template tags, the permission shim, redirects, the scheduled jobs (``jobs.py``), and where uploads
       and static files are kept (``storage.py``). See :doc:`../reference/data`.
   * - ``emails``
     - Building and sending emails (``generators.py``), the letters officers edit on the site (``letters.py``), the
       preview of every email, and web versions of meeting notices.
   * - ``pdfs``
     - Quote, estimate and bill PDFs.
   * - ``slack``
     - Posting to Slack and the endpoint Slack calls.
   * - ``api``
     - Public, read-only endpoints for the club's website.
   * - ``devices``
     - Shared laptop passwords and who looked them up.
   * - ``inventory``
     - Only a Snipe-IT client, kept so equipment checkout can be rebuilt on it.
   * - ``helpers``
     - View mixins, form widgets, reversion comments, the read-only admin, safe ``?next=`` links, and which special
       groups someone is in (``challenges.py``).
   * - ``spotify`` and ``pages``
     - Empty; kept until production applies the migrations that drop their tables. The public pages ``pages`` held
       moved to the static website; its new member wizard is in ``accounts``.

The project itself is ``lnldb/``: settings, the URL map, WSGI, and the date formats.

From address to page
====================

``lnldb/urls.py`` mounts each app's URLs:

- ``/db/...`` is the members' side: ``/db/events/``, ``/db/clients/``, ``/db/meetings/``, ``/db/finance/``, ``/db/analytics/``,
  ``/db/members/`` and so on. ``/db/`` itself is Home.
- ``/my/...`` is a person's own pages (their events, requests, Preferences).
- ``/list/`` is the calendars, ``/films/`` the public films page, ``/api/`` the public API, ``/admin/`` Django's admin.
  Every API answer to a ``GET`` carries an ``ETag`` and ``Cache-Control: no-cache``, and a caller that sends the
  ``ETag`` back in ``If-None-Match`` gets a ``304`` with no body while the answer is the same and would be a ``200`` or
  a ``204`` (``api.views.Unchanged``).
- The public website (the club's pages, its pictures and styles under ``/assets/``) is a separate static site in its
  own repository, served beside this one in production. LNLDB never loads anything from it.

Most views are functions. Each checks permission itself (see below), builds a context, and renders a template from
``site_tmpl/``. Every members' page extends ``base_admin.html``, which builds on ``base.html`` to draw the app shell:
the top bar, the area's tab row, and the page header. The shell comes from one map, ``data/navigation.py``, read by the
``data.navigation.shell`` context processor. A page never builds its own menu; give a new page a ``Link`` in that map,
with the same permission the page checks. :doc:`front-end` has the details.

``data/middleware.py`` works on every request: it compresses pages, sends an old address on to its new one
(``ResizedRedirect``, edited in the admin), draws the page for a wrong request method, and tells the browser to drop
the pages it fetched ahead whenever something is sent to be saved.

Who can do what
===============

There are two layers of permission, and most views ask both at once.

1. **Django's own permissions**, given to groups in the admin (Officer, Active, and so on). They are global: an
   officer with ``events.approve_event`` can approve any event.
2. **Object permissions**, from ``*/perms.py`` (django-permission). They give a permission on one object to the people
   tied to it: a crew chief gets ``events.edit_event_text`` on their own event, a client's owner gets
   ``events.edit_org`` on their own client. ``events/perms.py`` lists who gets what.

A view asks ``request.user.has_perm('events.edit_event_text', event)``. The backends in ``AUTHENTICATION_BACKENDS``
(settings) answer:

- Django's ``ModelBackend`` answers only the global question, so it says no to anything with an object.
  ``data.backends.SignInLimitBackend`` before it answers the same, and is there for signing in: after ten wrong passwords for
  a username from one address, that address can't sign in as that username until 15 minutes after the first wrong one.
  The counts have a cache of their own (``CACHES['tries']``), one in each server process.
- ``data.backends.PermissionShimBackend`` answers the object question with the global permission. This is what lets
  an officer pass an object check for every event. It also ends the question there when a permission that has object
  rules is asked of another model's object, so an event's rules are only ever asked about an event.
- django-permission's backend answers from the object rules.

So ``has_perm(perm, obj)`` is true for anyone with the global permission or tied to that object, and
``has_perm(perm)`` only for the global permission. ``User.has_perm`` also lets active superusers through everything:
without asking the backends, which would load every permission for them, except where permission names are checked
(``PERMISSION_CHECK_PERMISSION_PRESENCE``, on with ``DEBUG``), where the backends are asked first so that a mistyped
permission name still fails for a superuser.

Two more pieces build on this:

- **Forms that change by person.** ``data.forms.FieldAccessForm`` makes each field editable, read-only or hidden
  depending on the person's permissions on the object. The event, client, meeting and profile forms use it.
- **View mixins** in ``helpers/mixins.py``: ``HasPermMixin`` (global permission) and ``HasPermOrTestMixin`` (the
  view's own test, usually an object permission, or else the global permission).

An address the browser sent, such as ``?next=``, is followed only through ``helpers.util.own_page``, which allows pages
of this site. The admin's front page and shared pieces are in :doc:`/reference/data`, "The Django admin". Checking a thing out of a
box and back, with the box ticked each time (the lockbox's key rings and the charger's radios), shares
``helpers/moves.py``.

Who someone is
==============

Everyone has one ``accounts.User``. Groups say what they are: Active, Officer, Associate, Away, Inactive and Alumni are
LNL members (``User.is_lnl``). Code asks by role, never by a group's name (``helpers/challenges.py``; the accounts
reference, "Group roles"). Anyone in none of them is a client or an unaffiliated account. Accounts are made the
first time someone logs in with WPI (SAML), or when they are picked from the WPI directory in a people picker
(``accounts/lookups.py``, which asks Microsoft through ``accounts/graph.py``), so a client contact or a meeting
attendee can be added before they ever log in. When Microsoft refuses or is slow, the picker finds nobody; the site
doesn't need it to start.

History
=======

django-reversion keeps a history of the models registered with ``@reversion.register``. Its middleware
(``data.middleware.UndoFailedRevisionMiddleware``) wraps every request but GET, HEAD and OPTIONS in one revision and one
transaction, and undoes it all when the answer is a server error (500 and up), so nobody has to guess what was saved. A view whose
saved work should stay when an email can't be sent catches that error and says so. Files already stored and emails
already sent aren't undone. ``helpers.revision.set_revision_comment`` adds a comment such as "Approved - Fields changed:
Description", naming each field by its label on the form. A model that isn't registered saves without a word and gets no
history, so register one whose changes people will want to look back at. ``RegistrationError`` comes only when code adds
an unregistered model to a revision itself, or a registered model follows it. Event and client pages show this history.

The admin can also put an old version back (*History*) or a deleted record (*Recover deleted*), through
``helpers.admin.VersionAdmin``. It puts back that one record, with the rows its admin names in ``goes_back_with``, and
leaves alone whatever else was saved in the same request. A field that isn't on the person's form, or that was added
since, keeps what it has now. An admin with a rule of its own checks it in ``go_back`` and raises ``cannot_open``: an
event that is still here is never put back. An entry whose money has changed since goes back with a warning.

How the apps depend on each other
=================================

- **Events is the hub.** Finance, analytics, meetings, projection, accounts, access, pdfs, emails, slack and the API all
  read the events models.
  Events reads finance too (Home's billing counts, the event page's money, next step and what it counts as, reviewing
  and closing an event, groups, clients), with the import inside the function, because finance already imports events. Three files
  import it at the top: ``events/admin.py``, ``events/views/mkedrm.py`` and the ``price_drift`` command.
- **Finance owns billing.** Bills and multi-bills are ``finance.models.Billing`` and ``MultiBilling``, pointing at
  ``events.BaseEvent``. Once an event is reviewed, its billing is finance's. Before changing the events models, read
  ``docs/plans/events-overhaul-dependencies.md``. Finance also says what sort of client an event counts as
  (``finance.models.client_type_answer``), from the client's category (``events.ClientCategory``) and then the Workday
  fund. It keeps the categories in its cache, and ``finance/apps.py`` drops them when one is saved.
- **Analytics reads events and finance, and projection's and members' training records, and none of them imports analytics.**
  Finance only links to its reports. Copying an event sends a signal (``events.copying.charge_copied``), and analytics
  listens so a copied charge keeps what a person said it was for. Its charts take prices and client types from
  ``finance/activity.py``, terms from ``events/terms.py`` and fiscal years from finance, so a figure has one answer
  everywhere. What it shows of the Workday ledger is yearly totals from ``finance/calculators.py``, to people who can see
  the books.
- **Meetings** list events in notices and use ``events.cal`` for invites.
- **Accounts** imports ``events.Organization`` and ``meetings.MeetingType`` for preferences and profiles.
- **data** is imported by everything for navigation, template tags and forms, and imports from other apps only
  inside functions.

Old code still in the tree
==========================

Some code is no longer used but hasn't been removed yet. Docstrings mark it as unused. The main pieces:

- The 2012 ``Event`` model and its forms, kept so old events still open.
- django-watson registrations in ``events`` and ``meetings``: nothing searches through it.
- The ``spotify`` and ``pages`` apps, until production applies the migrations that drop their tables.

``docs/plans/dead-code-cleanup.md`` tracks what goes next. The root ``CLAUDE.md`` lists features that were removed on
purpose and must not come back.

Where to read next
==================

- :doc:`contribute`: setup, tests, dependencies, migrations.
- :doc:`front-end`: the look, the app shell, light and dark mode.
- :doc:`dev-data`: data to develop with.
- The reference page for the app you are changing, under Reference.
- ``CLAUDE.md`` at the root and in each app that has one: the rules that are easy to break.
