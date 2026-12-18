Data
====

This module holds what the whole site shares: navigation, search, Home's quick links and sections, template tags,
form tools, the permission shim, redirects and website notices.

Quick links
-----------

The row of links at the top of Home comes from ``QuickLink``, edited in the admin site (*Data > Quick links*). Each
link has a name, an address, a Bootstrap Icons name, a colour, an order and a *Shown* switch. Its groups decide who
sees it: a link with no groups shows to every LNL member, and one with groups only to members of one of them. People
outside LNL never see quick links. ``QuickLink.objects.visible_to(user)`` applies these rules, and Home's view
(``events.views.indices.admin``) passes the result to ``admin.html``.

A full address (``https://...``) opens in a new tab; a page on the LNLDB (``/db/...``) opens in place. The colour
tints the chip behind the icon and is mixed toward the text colour for the icon, so any colour stays readable in
light and dark mode. People with ``data.change_quicklink`` get an *Edit links* link beside the row. Migration
``data/migrations/0011_quicklink.py`` seeded the links Home used to have written into its template.

Home sections
-------------

``events/home.py`` builds Home from sections, each with its own rule for who it is for (the docstring there lists
them). Each sits in a place: the check-in bar at the top; the main column (to do after your events, your next
events, next meeting, needs a chief, waiting for approval, and a client's upcoming requests); the side column
(billing and money, this term); and the foot (what is on in the next few days, ``LANDING_TIMEDELTA`` hours rounded
to days).

``HomeSection`` (admin: *Data > Home sections*) has one row per section, seeded by ``data/migrations/0012_homesection.py``. A
row can take its section off Home (*Shown*), move it within its place (*Order*), and keep it to some groups. Groups
only narrow a section: it still needs the permission its own page checks. A section with no row shows in its
default order, so a section added in code appears without a migration. The sections themselves are code
(``HOME_SECTIONS`` in ``data/models.py``), so the admin cannot add or delete rows.

- **Check in** shows while ``events.crew.events_for`` (the check-in page's own rule) has an event, or
  *Check out* while the person is checked in to one.
- **Next meeting** lists up to two meetings in the next two weeks, of the types the person attended in the last six
  months, or General meetings for someone who has attended none. It links to the meeting for people with
  ``meetings.view_mtg_attendance``.
- **This term** counts the person's events crewed, hours and General meetings since the current WPI term began
  (``events.terms.term_for``): the figures the Secretary's dashboard uses to suggest who stays active.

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

-----

Decorators
----------
.. automodule:: data.dates
    :members:
    :undoc-members:
