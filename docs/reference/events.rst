Events
======

Events are what LNL is asked to do, and everything recorded about doing it: the request, the services and their
price, the crew chiefs and crew, hours and check-in, crew chief reports, attachments, and the client's survey. Most of
the site points at an event, and finance bills from it. Before changing the event models, read
``docs/plans/events-overhaul-dependencies.md``: finance's money records depend on them.

Words used here
---------------

- **Event**: a booking. In code, a ``BaseEvent`` row.
- **Client**: who the event is for. In code and URLs, an ``Organization`` (or org).
- **Service**: something LNL charges for, at a level, such as L2 or S1. Services belong to a **category**
  (Lighting, Sound, Projection, Rigging, Power, Misc).
- **Extra**: an add-on to a service, such as a mirror ball, charged per item.
- **One-off**: a charge or credit typed in for one event (``EventArbitrary``).
- **Rental**: gear hired from outside and passed on to the client (``Rental``).
- **Crew chief** (CC): the person running one service at an event (``EventCCInstance``).
- **CC report**: a crew chief's write-up after the event (``CCReport``).
- **Occurrence**: one part of a multi-part event, such as a rehearsal, with its own times (``EventOccurrence``).

Two event models
----------------

``BaseEvent`` holds what every event has (name, client, contact, place, times, flags and status) and has two
subclasses through django-polymorphic:

- ``Event2019`` is every event made since the 2019 price list. Its services are ``ServiceInstance`` rows, each with
  the client's notes for it.
- ``Event`` ("2012 Event") is the model before that. It is kept so old events still open; nothing makes new ones. Its
  services are three fixed levels (``lighting``, ``sound``, ``projection``) plus ``otherservices``.

``BaseEvent.objects`` returns the right subclass. Code that only applies to one checks
``isinstance(event, Event2019)``: pricing, the Workday fields, check-in, occurrences. Everything that points at an
event (crew chiefs, hours, reports, attachments, bills) points at ``BaseEvent``.

An event's life
---------------

1. **Requested.** An officer makes it with *New event* (``events.views.mkedrm.eventnew``), or the client asks by
   email or the workorder (the workorder is being rebuilt with the events overhaul). ``event_status`` is a free label
   (Pre-Request, Prospective, Incoming, Confirmed, Post Event; ``EVENT_STATUSES`` in settings) that only sorts the
   lists.
2. **Approved** or **denied** by the VP (``flow.approval``, ``flow.denial``). Approving can change the services and
   times, warns about the client's unpaid bills and delinquent clients, and emails the VP list. It never adds the
   contact to the client; an officer does that on the client's page. Denying cancels and closes the event, and can email the reason to the contact.
3. **Crewed.** Crew chiefs are added per category (``flow.assigncc``); each is told by email, Slack or both
   (``events/signals.py``), as their preferences say. Crew check in and out (``flow.checkin``, ``flow.checkout``,
   or ID swipes at the door with ``flow.bulk_checkin``), and checking out records their hours. Check-in is on the
   event (``events/checkin.py``): it opens at the earliest start among the event, its occurrences and any chief setup
   time, and closes five hours after the latest end. Plan setup as an occurrence named "Setup", so setup crew can check
   in to it; a chief's own setup time and place are optional.
4. **Reported.** Each chief writes a CC report, until ``CCR_DAY_DELTA`` days (30) after the event ends. Officers can
   remind one chief or all of them (``flow.reviewremind``, ``flow.remindall``).
5. **Reviewed for billing** (``flow.review``): the clients and client to bill are confirmed. Empty hours rows are
   dropped, and anyone still checked in is checked out.
6. **Billed and paid.** From here finance takes over: the Billing page, bills, multi-bills, the client's Workday form
   (``flow.WorkdayEntry``) and payments. See :doc:`finance`.
7. **Closed** (``flow.close``): done and locked. A closed event refuses every change until it is reopened
   (``flow.reopen``). **Cancelled** (``flow.cancel``) can happen at any point before.

``BaseEvent.status`` turns the flags and bills into the one word lists show (Awaiting Approval, Approved, Awaiting
Review, To Be Billed, Awaiting Payment, Paid, Closed, Cancelled). ``events.progress.next_step`` says the same thing as
a sentence for the top of the event page, including who it is waiting on. ``events.progress.tab_flags`` puts the same
thing on the tab it concerns: crew chiefs still needed on Crew before the event, reports still due on Reports after it.

Price
-----

A 2019 event's price comes from, in order:

- each service and extra at the event's ``Pricelist`` price, or the item's own ``base_cost`` (or ``cost``) when the
  event has no price list or the list has no price for it;
- discounts and fees. Old events use one rule: 15% off lighting, sound, rigging and power services plus all extras,
  when lighting and sound are both booked. Events with ``uses_new_discounts`` (every event made since) use
  ``applied_discounts`` and ``applied_fees`` instead, each at the price list's percentage, on the categories it
  names. Saving an event adds any discount whose ``required_categories`` it now has
  (``mkedrm.check_automatic_discounts``);
- rentals, plus the price list's rental fee (15% by default) on those marked for it;
- one-offs.

``Event2019.is_sga_funded`` charges the client only for rentals (without the fee) and one-offs: LNL's own services come
to $0. Prices are read live from the price list, so editing one changes every event on it, billed ones included. The
admin warns when a price list is used by billed events, and takes a tick to change it anyway; *Save as new* makes a
copy with the new prices instead. ``cost_total`` is the figure billed. Finance reads ``cost_total`` and its parts, so changing any of these
properties changes bills.

Who can do what
---------------

Permissions come from two places, and most views check both:

- **Django's own permissions** (groups in the admin) apply to every event. ``events.approve_event`` lets an officer
  approve any event.
- **Object permissions** (``events/perms.py``, django-permission) apply to one event or client because of how a
  person is tied to it. A view asks ``user.has_perm('events.edit_event_text', event)`` and gets yes if the person has
  the global permission or is, for example, a crew chief of that event.

The ties, in short:

.. list-table::
   :header-rows: 1

   * - Person
     - Gets on that event or client
   * - Crew chief
     - View, edit text and times, attachments, reports, hours, billing details, charges, sensitive notes, cancel
   * - Contact, submitter, client's associated people
     - View, edit text and times, attachments, reports, fund and billing details, cancel
   * - Client's owner
     - The above, plus flags and changing the contact and client
   * - Anyone with hours on it
     - View, add a report, upload images
   * - People of the client being billed
     - Bill it, edit the client's billing, view it
   * - Client's associated people (on the client)
     - View it, its events and members, create events, start a transfer
   * - Client's owner (on the client)
     - The above, plus edit it, its billing and its people

The event edit form (``InternalEventForm2019``) is a ``FieldAccessForm`` (``data/forms.py``): each field is editable,
read-only or hidden depending on these permissions, so one form serves a chief, the VP and the Treasurer. Changing an
event's services takes ``events.adjust_event_charges`` on it, like its other charges, because services set the price;
anyone else who can open the form sees them as text.

``flow.check_can_view`` is the rule for seeing an event. The event page, the edit page and the calendar file use it.

Sensitive and test events
-------------------------

- ``sensitive``: only people tied to the event, or with ``events.view_hidden_event``, see it. Lists, calendars, Home,
  meeting notices and the approval warning leave it out or count it without its name.
- ``test_event``: kept out of feeds, notices and edit emails; seen only with ``events.view_test_event``.
- Lists, calendars and Home apply both rules through ``events.views.list.visible_events``.
  ``events.event_view_sensitive`` is a different permission: it shows the internal notes, not hidden events.

Pages
-----

.. list-table::
   :header-rows: 1

   * - Address
     - What
     - Code
   * - ``/db/events/``
     - The event list, one status at a time (``?status=``), with dates (``?from=``, ``?to=``) and a calendar view
       (``?view=calendar``). Old per-status addresses redirect here.
       ``?projection=`` picks a side: ``hide`` (Event Production) leaves out events that are only projection,
       ``only`` (Projection) shows every event with a projection service, and the choice is remembered in a cookie.
     - ``views/list.py``
   * - ``/db/events/view/<id>/``
     - The event page (template ``uglydetail.html``)
     - ``flow.viewevent``
   * - ``/db/events/mk/``, ``/db/events/edit/<id>/``
     - New and edit
     - ``views/mkedrm.py``
   * - ``/db/clients/``
     - Clients: list, page, forms, transfers, billing checks
     - ``views/orgs.py``
   * - ``/my/...``
     - A person's own events, workorders, clients, reports, hours, office hours, and the client's survey
     - ``views/my.py``
   * - ``/list/``
     - The public event list, the ``.ics`` feeds, and the calendar JSON
     - ``cal.py``
   * - ``/db/``
     - Home: what the person can act on, built from sections
     - ``views/indices.py``, ``home.py``

Every list marks an event that has a projection service with a purple bar at its left
(``models.events_with_projection``), and so do the calendars.

Who may open each list status is set by ``EVENT_VIEWS`` in ``data/navigation.py``, which also draws the tab row.

Before review, the event page's Billing tab offers the bill as a quote or as an estimate. They are the same document
with a different word in the corner (``pdfs.views.document_word``); after review it is the invoice.

Pages and emails say what kinds of service an event has ("Lighting, Sound", ``BaseEvent.service_categories``), in the
order set on the categories in the admin. A service's short name (L1, S2) is an old code and is never shown.

Files
-----

An event's files (``EventAttachment``) are private. They are stored under a random name in the private folder
(``data/storage.py``), and ``flow.download_attachment`` sends one, under the name it was uploaded with, to anyone who
can see the event. Deleting or replacing a file removes it from the server too.

Calendars
---------

Anything shown on a calendar has the ``cal_*`` methods (``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``,
``cal_location``, ``cal_link``, ``cal_guid``): events, crew chief setups (``EventCCInstance``), occurrences and
meetings. ``events.cal`` turns them into subscribable feeds, calendar JSON for the list views, and invites
(``generate_ics``) for crew chief emails and meeting invites.

Old code still here
-------------------

These stay until the events overhaul replaces them; nothing live calls them:

- ``EventManager`` and ``consume_workorder_formwiz`` in ``models.py``, and all of ``managers.py``: the old workorder
  wizard's back end.
- ``WorkorderSubmit``, ``CrewChiefAssign``, ``EventMeetingForm`` and ``WorkorderRepeatForm`` in ``forms.py``; the
  extras widgets in ``widgets.py`` and ``fields.py``.
- The django-watson registrations in ``apps.py``. Site search is ``data/search.py``.

Known oddities
--------------

- Rentals are not in the price of an event on the old discount system, so an SGA-funded one pays only for its
  one-offs.
- No template uses the ``@123`` link filters (``at_event_linking``).

Models
------
.. automodule:: events.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: events.views.flow
    :members:
    :undoc-members:

.. automodule:: events.views.indices
    :members:
    :undoc-members:

.. automodule:: events.views.list
    :members:
    :undoc-members:

.. automodule:: events.views.mkedrm
    :members:
    :undoc-members:

.. automodule:: events.views.my
    :members:
    :undoc-members:

.. automodule:: events.views.orgs
    :members:
    :undoc-members:

-----

Permissions
-----------
.. automodule:: events.perms
    :members:

-----

Forms
-----
.. automodule:: events.forms
    :members:
    :undoc-members:

-----

Calendars
---------
.. automodule:: events.cal
    :members:
