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
- **Service**: something LNL charges for, at a level. Services belong to a **category** (Lighting, Sound, Projection,
  Rigging, Power, Misc).
- **Extra**: an add-on to a service, such as a mirror ball, charged per item.
- **One-off**: a charge or credit typed in for one event (``EventArbitrary``).
- **Rental**: gear hired from outside and passed on to the client (``Rental``).
- **Crew row**: one person on an event's crew (``Position``): a crew chief or named crew, with the departments they cover
  and their roles, or nobody yet while the row is **wanted**.
- **Crew chief** (CC): someone in charge of an event, a crew row whose tier is chief. The **lead** of a department is a
  crew chief marked as in charge of it, which is only a label.
- **Named crew**: someone expected to show up who isn't a chief, such as the LD or an A2.
- **Role**: a job such as LD or A1 (``CrewRole``), in one department.
- **Stagehand**: anyone else, who says they're coming (``CrewSignup``) or just turns up and checks in. They have no row.
- **CC report**: a crew chief's write-up after the event (``CCReport``). A **crew note** (``CrewNote``) is anyone else's.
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

Statuses
--------

``BaseEvent.state`` is where an event stands. The statuses are fixed in ``events/states.py``, because the workflow, the
scheduled jobs and finance depend on exactly these.

.. list-table::
   :header-rows: 1

   * - Status
     - Meaning
     - Can become
   * - Expected
     - We know it is coming; the client hasn't asked yet
     - Requested, Accepted, Confirmed, Cancelled
   * - Requested
     - The client has asked; LNL hasn't answered
     - Accepted, Confirmed, Declined, Cancelled
   * - Accepted
     - LNL will do it; the client hasn't committed
     - Confirmed, Cancelled, back to Requested
   * - Confirmed
     - Both sides are committed
     - Happened, Reviewed (early, with a reason), Cancelled, back to Accepted
   * - Happened
     - Over; waiting on reports, hours and review
     - Reviewed, back to Confirmed
   * - Reviewed
     - Finance's to bill
     - Closed, or back to before the review while it has no bill
   * - Closed
     - Paid, or nothing owed. Locked, except for reports and hours
     - Reviewed (reopen)
   * - Declined
     - LNL said no before saying yes
     - The status it had, or an earlier one (reopen)
   * - Cancelled
     - Called off by either side
     - The same, or Reviewed to bill costs still owed

**Every change goes through** ``events.workflow.move``, which checks the move exists and writes a
``StatusChange`` (who, when, from, to, why). Each move has its own permission; ``workflow.MOVES`` is the table.
``events/views/steps.py`` has the pages, and ``steps.buttons`` decides what the event page offers. Warnings (no payer,
a missing report, an event that isn't over, a bill that isn't paid) never stop a move. Some ask for a reason. The log keeps
the reason and what the person was warned about (``workflow.logged``).

``event.approved``, ``reviewed``, ``closed`` and ``cancelled`` answer from the status and can't be set. A query asks about
``state``; ``events/states.py`` has the filters worth sharing (``UNDER_WAY``, ``WENT_AHEAD``, ``NOT_OFF``, ``LOCKED``). Who
did something and when comes from the log: ``event.confirmed_change``, ``reviewed_change``, ``closed_change`` and
``called_off_change``. Events from before statuses have their old dates and people there; where nothing recorded the day,
``StatusChange.known`` is false.

**Who is told** is a list, ``events/notices.py``: for each change, who hears and what they are told. ``move`` hands it every
change, and the messages go once the change is saved, so one that fails never undoes it. Exec hear of a confirmation and of
a client calling their own event off; the crew hear when it is off or back on; the client hears only if the officer ticks
the box; and anyone on the crew who picked *Status* in their preferences hears of every other change. The crew and those
following hear by email, Slack or both, as they prefer. A test tells nobody, and neither does making many events at once.

``events/tell.py`` does the sending, for these and for everything else the crew are told. ``tell`` and ``tell_exec`` wait
until the change is saved and log a message that fails. Scheduled jobs use ``tell_now``, ``tell_exec_now`` and ``tell_hp_now``
(the Head Projectionist's list), because a job should know when it couldn't send.

An event's life
---------------

1. **Requested.** An officer makes it with *New event* (``events.views.mkedrm.eventnew``), as Requested, or Expected if
   the client hasn't asked yet. ``events/making.py`` has what every new event starts with, however it is made: the default
   price list, and the LNL contact and payer its program or kind names when nobody chose one.
2. **Accepted**, **confirmed** or **declined.** Only officers and the people tied to it see it until it is confirmed
   (``steps.approval``), which shows it to whoever its kind says (see "Who can see an event") unless the officer keeps
   it hidden. Confirming can change the services and times, warns about the client's unpaid bills and delinquent
   clients, and emails the VP list. It never adds the contact to the client; if the client changed, it asks afterwards.
   Declining can email the reason to the contact.
3. **Crewed.** Positions are filled, members sign up, and crew check in and out on the day. See "Crew" below.
4. **Reported.** Each crew chief writes a report. See "Reports" below.
5. **Happened.** A scheduled job sets this once the end has passed (``events/jobs.py``).
6. **Reviewed for billing** (``steps.review``): the clients and client to bill are confirmed. Anyone still
   checked in is marked as having forgotten to check out, which only warns. An event that comes to $0 gets *No bill needed* here.
7. **Billed and paid.** Finance takes over: the Billing page, bills, multi-bills, the client's Workday form
   (``flow.WorkdayEntry``) and payments. See :doc:`finance`.
8. **Closed**, by the Treasurer from the Billing page, or by the scheduled job when there is nothing to bill. Closing it
   from its own page instead warns when its money isn't settled (``finance.billing.money_left``) and asks why.

**Cancelled** can happen any time before it has happened. Officers can cancel any event; the contact and the client's
people can cancel their own, and the VP is told. Whoever is assigned to it is told, and again if it is reopened.

**Not ours, keep on calendar** is for an event that still happens without LNL. It becomes a Placeholder on the same row,
keeps its status, shows on the members' calendar, and drops out of the crew and billing lists and the ones waiting for an
answer. A new event made as a Placeholder shows there at once too, since nobody confirms what LNL isn't doing. Giving one its
old kind back hides it again until it is confirmed (``BaseEvent.follow_kind``).

*Never settled*, in the event list, is the clean-up list: requests whose date passed without an answer.

``BaseEvent.status`` is the word pages and calendars show: the status, and once the event is reviewed, where its bill is
(To Be Billed, Awaiting Payment, Paid, No Bill Needed). ``events.progress.next_step`` says what happens next as a sentence for the top of the
event page. ``events.progress.tab_flags`` puts the same thing on the tab it concerns: crew chiefs still needed on Crew
before the event, reports still due on Reports after it.

Crew
----

``events/crew.py`` has the rules, ``views/crew.py`` the pages.

**The crew.** Three tiers, decided in ``docs/plans/crew.md``:

- A **crew chief** is in charge. Every chief owes a report and has a chief's rights on the whole event (the table under
  "Who can do what"), lead or not. A chief should be an active member; anyone else needs a reason.
- **Named crew** are expected to show up for a job. They see the event and edit the files and service notes of their own
  departments (``crew_views.my_area``), nothing else.
- **Stagehands** have no row. They sign up (``CrewSignup``), saying which parts they're coming to, or just turn up. Signing
  up opens as soon as they can see the event, before it is confirmed, and closes once it is over or called off
  (``crew.can_sign_up``).

Each chief or named crew member has one crew row per event (``Position``): its tier, the person or nobody while wanted, its
roles, its departments (``PositionArea``), a note, an optional call time and the occurrences it is called for. Every row
covers at least one department; giving someone a role puts them in its department. Roles (``CrewRole``) are edited in the
admin, each with its department and an optional training. Code reads the tier and the departments, never a role's name.

- Officers and any of the event's chiefs change the whole crew (``events.assign_positions``), on the *Edit crew* page.
- A chief can be ticked as the **lead** of any department they cover. It is only a label, shown on the Crew tab, the
  event list, the meeting page and the workorder, to say who is in charge of that department. There is no limit, but
  saving warns when a department has two leads (``crew.double_leads``).
- Putting someone who isn't active on as a chief, or giving a role to someone without its training, asks for a reason,
  kept on the row.
- *Needs a chief* (``crew.chief_gaps``, ``lists.needs_chief``) means the event has no chief, books a department no chief
  covers, or has a chief row still wanted. The event page, the list and the daily email all use it.
- The crew of a group is copied to each of its events. A later change to the group's person follows to the events that
  still had the old one. Someone already on an event's own crew keeps their own row.
- Being put on an event's crew sends chiefs and named crew alike an email with the workorder and a calendar invite, a
  Slack message, or both, as their preferences say (``events/signals.py``). A place on a group's crew is one short
  message.

``event.chiefs`` is the event's crew chiefs, and ``crew.chiefs_of(user)`` what someone is chief of. Old crew chiefs were
moved over by events migration 0056 as chiefs of the category their note named, not ticked as lead, with their old setup
place left in the note.

**Who came** (``crew.turnout``) is on the Crew tab: every chief, named crew member and stagehand who signed up, and
anyone who walked up and checked in, each with whether they are here, came (and their hours), or didn't check in once
check-in has closed. It is worked out from the check-ins and hours, never stored, and nobody marks a no-show.

**Open positions** (``events/interest.py``) lists the wanted rows on confirmed events, and a chief an event is missing,
for each department it books that no chief covers. Asking for a missing chief makes the wanted row. Members ask with a
note, and see only their own asking. People with ``events.see_crew_interest`` (exec and AVPs) see who asked, how often
each has done the job, what else they are on that week and their valid trainings, and give it to one of them, which takes
``events.assign_positions``. Someone already on the event's crew keeps their row, which takes the wanted row's tier,
roles and departments. Filling a row, from here or anywhere else, closes the asking. The board is the same list full
screen for a general body meeting, and names nobody.

Every morning a scheduled job (``jobs.no_lead``) emails the confirmed events in the next week that need a chief, saying
which departments ("no Sound chief"): movies, and anything else with only projection, to the Head Projectionist's list,
the rest to the VP list. An event is listed each day until it has the chiefs it needs.

**Where someone is expected** is worked out once, in ``crew.calls_of``: their crew rows and what they signed up for, from
their call time, their parts of the event, or its first part. *My calls* and their calendar feed both show it.

**Checking in** is on the event, for anyone who can sign in and see it, member or not. It opens at the earliest start
among the event and its occurrences, and closes five hours after the latest end (``events/checkin.py``); outside that,
``crew.check_in`` refuses. Plan setup as an occurrence named "Setup", so setup crew can check in to it. A person has one
open check-in at a time, and checking in makes no hours.

**Checking out** asks when they came and left, then how the hours split between the event's categories and General. Those
are what is booked, the departments its crew cover, and Projection at a movie (``crew.categories_on``); typed hours offer the same. It
writes one ``Hours`` row per person, event and category. Someone who covers one department finds it filled
in. An ID card swiped at the door can't ask, so it files to that category, or to General. The times from the first step are
forgotten after half an hour, so a check-out someone walked away from starts again. Afterwards a person can share their hours
out again (``crew.share_out``), but the total is for a chief or an officer to correct.

**Forgetting to check out** stops nothing. Once check-in closes, a scheduled job closes the check-in and asks the person,
the way they hear about being on a crew, when they left. They can answer, and so can the event's chiefs, who see the list on the Crew tab. Hours typed by a
chief say who typed them, and count the same.

Reports
-------

``events/reports.py`` has the rules, ``views/reports.py`` the pages.

Each crew chief on an event whose kind asks for reports owes one of their own. A chief who was put on a whole group, and is
still chief there, owes one for the group instead, due once its last event is over. ``reports.duties`` works out who owes
what, for Home, a person's profile, the reminders and the Hall of Shame; ``BaseEvent.crew_needing_reports`` is the same
for one event.

A report saves itself as a draft while it is written (``static/js/report_draft.js``). Only its author sees a draft, and it
counts as missing. A report can be written or changed at any time, on a closed event too. Officers with
``events.add_event_report`` can add one for somebody else, and only an open event's reports can be deleted.

Anyone who was on the crew can leave a note for next time. It is never owed. The event page also links what was written
the last time: the latest event for the same client with the same name apart from the year (``reports.last_time``).

A scheduled job reminds whoever owes a report, or whose event has no hours, the day after the event and then weekly for
three weeks (``events/reminders.py``), by email or Slack as their preferences say. Officers can send one by hand.

The **Hall of Shame** (``accounts.views.shame``) lists active members by the share of their reports that are missing. It
counts events that are over, leaves out cancelled ones, and counts a group once.

When, where and who
-------------------

**Times.** Every event has a date. While *Time not known yet* is ticked (``time_unknown``), the stored start and end are
the whole day, so the date and times can't disagree and every filter by date still finds the event. Pages say "time
TBD" (``BaseEvent.datetime_nice``), and so do emails, workorders and bills; calendars and feeds show it all day, and the
website's API says ``time_unknown``.
*Setup complete by* is optional, for when a client gives a real deadline. LNL's own setup is an occurrence.

**Places.** ``BaseEvent.location`` is always where the event is now. Its other places (``EventLocation``: rain,
alternate, load-in, storage) are edited from the Schedule tab, and what a place can be is ``LocationRole``, edited in
the admin. *Call the rain plan* (``events/places.py``) moves the event to its rain place, logs it, and tells the crew
but not the client. Officers (``events.call_rain_plan``) and the event's LNL contact can. Old made-up locations named
like "Quad (RAIN LOCATION: Alden)" stay as they are until someone runs ``manage.py convert_rain_locations``.

**Who it is for.** Pages use three words for three fields:

.. list-table::
   :header-rows: 1

   * - Word
     - Field
     - What it is
   * - Requester
     - ``contact``
     - The one person LNL talks to about the event. Client emails and the survey go to them
   * - Clients
     - ``org``
     - The organizations it is for. Their members see it on their own pages
   * - Payer
     - ``billing_org``
     - The organization that is billed. With none set, the bill goes to the first client (``org_to_be_billed``), as it
       always has; confirming a billable event without one warns

Saving an event whose requester isn't a member of its clients asks whether to add them, with an unticked box for each
client (``mkedrm.add_to_clients``). Nobody is ever added without it.

**LNL contact** (``lnl_contact``) is the person responsible for the event overall. A new event gets whoever holds the
officer position its kind names (``EventKind.default_lnl_contact_position``). An interim or incoming officer whose
position *stands in for* that one comes first (``Officer.acting``). It never changes by itself afterwards.

**LNL's own event** (``lnl_own``) bills nobody, whatever client it is on. Ticking it records *No bill needed*
(``finance.billing.sync_lnl_own``) and finance files the event as LNL's own. The kind can tick it on new events, as
Movie does. It can't be ticked once there is a bill. The form hides it for a kind that is never billed, and greys out
*SGA-funded* while it is ticked.

Programs and groups
-------------------

Four fixed levels, the upper two optional: Program, Group, Event, Occurrence.

- A **Program** (``Program``) holds groups and events that belong together, such as orientation or a term's films. It is
  never staffed, billed or reviewed.
- A **Group** (``EventGroup``) is events that share a payer, and usually a place, rig and crew: one weekend's shows, with
  their setup and strike as Internal events inside it. It has exactly one payer and no charges of its own; a shared cost
  goes on one of its events.
- An **Event** is what is quoted, staffed, checked in to and reported on.
- An **Occurrence** is a part of an event (setup, sound check, strike) with its own time, and its own place if it is
  elsewhere.

Programs and groups are tables of their own, so nothing that lists events ever meets one. What a group's events share is
copied onto them (``events/groups.py``): an event's payer and program always match its group's (``BaseEvent.save``), and
its place is filled in when it joins, unless it was given one on purpose. An event that is closed, cancelled or declined
keeps the payer it had when the group's changes. Neither level has a status; their pages say where their events stand. A page shows
only the events its reader can see, and nobody else can open it.

A group is **reviewed in one step** with its events (``groups.review``). Events still to come are reviewed early, with a
reason. One LNL hasn't agreed to yet holds it up, and cancelled and declined ones are left out. Until the whole group is
reviewed, finance doesn't list any of its events as ready. Its bill is then a multi-bill over them, and an event in a
group can't be billed on its own. If the group comes to $0, each of its events needs no bill. An event that joins afterwards,
or whose review is undone, means the group has to be reviewed again.

Making and changing them takes ``events.edit_event_groups``.

A show over several days can be one event with an occurrence a day, when it is one job with the same crew and rig, or a
group with an event a day when the days differ.

Price
-----

A 2019 event's price comes from, in order:

- each service and extra at the event's ``Pricelist`` price, or the item's own ``base_cost`` (or ``cost``) when the
  event has no price list or the list has no price for it;
- discounts and fees. Old events use one rule: 15% off lighting, sound, rigging and power services plus all extras,
  when lighting and sound are both booked. Events with ``uses_new_discounts`` (every event made since) use
  ``applied_discounts`` and ``applied_fees`` instead, each at the price list's percentage, on the categories it
  names. Saving an event adds any discount whose ``required_categories`` it now has, and takes back one it got that way
  and no longer earns (``pricing.apply_automatic_discounts``). One an officer ticked by hand stays;
- rentals, plus the price list's rental fee (15% by default) on those marked for it;
- one-offs.

``Event2019.is_sga_funded`` charges the client only for rentals (without the fee) and one-offs: LNL's own services come
to $0. ``cost_total`` is the figure billed. Finance reads it and its parts, and works the same sums out in bulk in
``finance/activity.py``, so a change to any of these properties changes bills and has to be made in both.

**Who sets the price.** Services, extras, rentals and one-offs take ``events.adjust_event_charges`` on the event, which
officers and its crew chiefs have. The price list, fees, discounts and *SGA-funded* are for officers: they take
``events.edit_event_fund`` for the whole site, so being the event's own client or crew chief isn't enough.

**Prices freeze** (``events/pricing.py``) when a quote is sent, or else when the event is billed, alone or on a multi-bill.
Each service, extra, fee and discount keeps its price or percentage on its own row, and the rental fee's percentage goes on
the event, so a price list can change without touching it. Before that, prices are read live from the list. A line added or
changed after the freeze takes today's price until the next quote or bill, and the Billing tab names it. *Reprice* lets go
of every frozen price, with a reason. ``manage.py price_drift`` lists the billed events that had moved away from their bill
before prices were frozen.

**A price that can't be worked out says so.** A fee or discount with no percentage on the event's price list, or an event
with no price list, shows an error on the Billing tab (``pricing.problems``). Sending a quote or reviewing the event then
needs a reason.

Quotes and estimates
--------------------

``events/documents.py`` has the rules. A quote or an estimate is made when it is sent, for an event or for a whole group: the
PDF, the total and who it went to are kept as a ``Document`` that never changes. Sending again makes the next version, and
only the latest of its kind counts. After a quote was accepted, a newer one says "Revised quote not yet accepted" at the top
of the event until somebody says yes to it (``documents.revised_quote``). The bill a client is emailed is kept the same way,
and a group's bill with its group. An estimate is the quote with
another word in its corner, and freezes nothing. A group's is one PDF, a page listing its events and then each event's own
pages, and a quote freezes every event in it.

Each has a page of its own (``documents.document_page``), opened by the link in its email with no sign-in. It shows the lines
kept with that version (``documents.snapshot``), never today's prices, with what each service includes, the PDF, and a print
button for funding requests. Accepting a quote there takes signing in as the requester or one of the client's people.

Officers with ``events.send_event_documents`` send them, preview them, and can record a yes that came another way. Either way
exec is told and nothing is confirmed; confirming an event with no accepted quote warns, and the note can say how the
client agreed. Before review, a client who opens the
event's quote gets the latest one they were sent.

``Quote`` rows are the HTML of quotes and bills from before this. They can still be opened, and nothing makes new ones.

Services, rentals and costs
---------------------------

Drag an event's services into order on its Services tab (``lines.order_lines``); quotes, bills and workorders follow it. A
service can have questions for the client (``ServicePrompt``, edited on the service in the admin), answered on *What's
needed* with a box for anything else. Rentals can name the company they come from (``Vendor``, in the admin).

Officers who can see billing but not the subledger see *Costs from finance* on the event's and its group's page: what has
been paid for it and what is encumbered, such as a film's rights.

Copying
-------

``events/copying.py`` copies an event, or a group with its events, to another date. The *Duplicate* page picks what comes
along: times, the schedule, other places, what is booked, the crew (wanted, or with their people), files and internal notes.
Everything moves by the same number of whole days and keeps its time of day, so nothing shifts across a clock change.

A copy starts again: its own status, the default price list with nothing frozen, and no hours, reports, documents or
bills. Each event in a copied group stays where it was, even if that isn't the group's place. A crew row whose person
isn't active or has lost a training it needs stays wanted, and each person is told once about everything they were put down for.
``BaseEvent.copied_from`` remembers the source, which is where "last time" looks first. A copy of a cancelled event can be
marked ``rescheduled``, and each page then links to the other.

Each rental and one-off charge copied sends ``events.copying.line_copied`` with the original and the copy, so an app
that keeps something about a line can keep it for the copy. Event analytics keeps what a person decided about the line
(its kind, equipment type and splits). Events itself imports no such app.

*Who can see it* is for people with ``events.edit_event_visibility``: the kind's usual, or any visibility picked by hand. It
starts at the original's if an officer had hidden the original, and a group's offers that for each of its events. Anyone else
doesn't see the choice, and their copy of a hidden event is hidden the same way.

*Repeat* makes a series, weekly or every two weeks, up to 30 at once. Each is an event of its own afterwards. Only the
first replaces a cancelled event.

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
     - View, edit text and times, attachments, reports, hours, the whole crew, billing details, charges, sensitive notes
   * - Named crew
     - View, and the files and service notes of their departments
   * - Contact, submitter, client's associated people
     - View, edit text and times, attachments, fund and billing details. The contact and the client's people
       can also cancel it until it has happened; the submitter can't
   * - Client's owner
     - The above, plus changing the contact and client
   * - LNL contact
     - View it, and call its rain plan
   * - Anyone with hours on it
     - View, leave a note for next time, upload images
   * - People of the client being billed, and whoever is in charge of it
     - Bill it, edit the client's billing, and view it, even before it is confirmed, since they accept its quote
   * - Client's associated people (on the client)
     - View it, its events and members, create events, start a transfer
   * - Client's owner (on the client)
     - The above, plus edit it, its billing and its people

The event edit form (``InternalEventForm2019``) is a ``FieldAccessForm`` (``data/forms.py``): each field is editable,
read-only or hidden depending on these permissions, so one form serves a chief, the VP and the Treasurer. Someone who
can't change the services sees them as text.

Nobody is put on a client without being asked for, because its people can see its billing: not by confirming an event,
answering the survey or sending the Workday form.

An event's kind takes the site-wide ``events.edit_event_flags`` and its visibility ``events.edit_event_visibility``. A
client's owner, or the person who entered the event, can't set either: the kind decides whether it is billed, and the
visibility can put it on the public calendar.

Kinds
-----

Every event has a kind (``EventKind``): Event, Movie, Rental, Internal, Placeholder or Test / Joke as seeded. Kinds and
their sub-types (Training, Setup, Strike and Maintenance for Internal; Internal showing for Movie) are edited in the
admin. Code reads a kind's boxes, never its name:

.. list-table::
   :header-rows: 1

   * - Box
     - What reads it
   * - ``billable``
     - Finance's Billing page and figures, the $0 review, and closing by itself
   * - ``needs_crew``
     - *Needs a chief*, on the list, Home and the event page
   * - ``client_facing``
     - The post-event survey
   * - ``checkin_allowed``
     - Check-in (``events/checkin.py``)
   * - ``times_required``
     - Confirming one whose times aren't known warns
   * - ``counts_for_activity``
     - The secretary's activation and deactivation lists
   * - ``counts_in_stats``
     - Finance's figures and pickers, the survey charts, movies shown
   * - ``needs_cc_report``
     - Which chiefs owe a report
   * - ``default_visibility``
     - Who can see one once it is confirmed; a sub-type can have its own
   * - ``default_location``, ``default_start``, ``default_end``, ``default_payer``, ``default_lnl_own``,
       ``default_lnl_contact_position``
     - What a new event, and the bulk movie form, start with

Where the site needs a particular kind it asks for the one with that ``purpose`` (new events, the bulk movie form,
events LNL isn't doing, tests). The admin's event list can filter for events that look like another kind by name, and
change the kind of the ones ticked.

``CalendarNote`` holds things that belong on calendars but aren't events, such as WPI academic days: a title, a first
and last day and an audience, typed in by hand in the admin, which copies a year's notes 52 weeks forward.

Who can see an event
--------------------

``BaseEvent.visibility`` decides, and ``events/visibility.py`` is the only code that reads it:

.. list-table::
   :header-rows: 1

   * - Visibility
     - Who sees the event
   * - Public
     - Anyone: the website's API, the public list and calendar, the feeds
   * - Members
     - People signed in with ``events.view_events``
   * - Involved only
     - Everyone on its crew, its contact and client, and people with ``events.view_hidden_event``
   * - Officers only
     - The same. Every event starts here

Confirming an event moves it to its kind's visibility, unless an officer (``events.edit_event_visibility``) chose one,
which then stays. People tied to an event see its page whatever the visibility. A cancelled event drops off the public
list, calendar, feeds and API, and stays on members' pages and calendar, marked as cancelled.

``visible_to(user, events)`` filters a list, ``public(events)`` is what a page with no login may show, and
``can_view(user, event)`` is the rule for one event's page. ``events.event_view_sensitive`` is a different permission: it shows the internal notes, not hidden events.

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
       ``only`` (Projection) shows every event with projection, and the choice is remembered in a cookie.
     - ``views/list.py``
   * - ``/db/events/view/<id>/``
     - The event page (template ``uglydetail.html``)
     - ``flow.viewevent``
   * - ``/db/events/status/<id>/<to>/`` and ``approve``, ``deny``, ``review``, ``cancel``, ``reopen``
     - One status change each
     - ``views/steps.py``
   * - ``/db/events/mk/``, ``/db/events/edit/<id>/``
     - New and edit, one page in sections (template ``event_form.html``; a 2012 event keeps ``form_crispy_event.html``).
       Billing is folded on a new event. ``?group=`` or ``?program=`` starts the event in one, and Cancel goes back to it.
     - ``views/mkedrm.py``
   * - ``/db/events/duplicate/<id>/``, ``/db/events/groups/duplicate/<id>/``
     - Duplicating an event or a group
     - ``views/copies.py``
   * - ``/db/events/open-positions/``
     - What crew is still needed, who wants it, and the board for meetings
     - ``views/interest.py``
   * - ``/db/events/crewchief/<id>/``, ``/db/events/crew/...``, ``/my/calls/``
     - The crew, signing up, checking in and out, and where a person is expected
     - ``views/crew.py``
   * - ``/db/events/send/...``, ``/db/events/document/<id>/``, ``/db/events/reprice/<id>/``
     - Sending quotes and estimates, reading one, recording an answer, and repricing
     - ``views/documents.py``
   * - ``/db/events/programs/``, ``/db/events/groups/``
     - Programs and groups
     - ``views/groups.py``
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

Every list marks an event with projection, which is a movie or anything with a projection service
(``models.HAS_PROJECTION``; LNL's own movies book no service), with a purple bar at its left
(``models.events_with_projection``), and so do the calendars.

Each list is one entry in ``events/lists.py``: what it holds, who may open it, its columns and the dates it opens on. The
list, the calendar beside it and Home all read that. ``EVENT_VIEWS`` in ``data/navigation.py`` draws the tab row, and a test
checks the two ask for the same permission.

Pages and emails say what kinds of service an event has ("Lighting, Sound", ``BaseEvent.service_categories``), in the
order set on the categories in the admin. A service's short name (L1, S2) is an old code and is never shown.

Checking clients
----------------

Once each academic year (from August 1) the person in charge of a client checks its email, people, fund and worktag and says
they are right (``orgs.check_details``). A scheduled job asks them on a Monday when the client has something coming up and
this year's check isn't done, at most every 30 days (``events/clients.py``). Each check is an
``OrgBillingVerificationEvent``, the record officers could already make by hand, and the event page shows the payer's latest
one. It doesn't replace confirming the worktag for each bill.

Client types
------------

What sort of client someone is: student organization, department, external, LNL's own, or can't be placed. The types
are ``ClientType`` rows edited in the admin. Each belongs to one ``ClientGroup`` (student organization, department, LNL's
own, unknown), the few groups finance's figures are summed by; finance knows the groups as ``finance.models.ClientType``.
External is in the department group, which finance labels "Departments and external".

A client can have a type set on it (``Organization.client_type``), by an officer on its page or loaded from a file
(``client_type_source`` says which). Clearing it goes back to the client's Workday fund. Setting it takes
``analytics.edit_analytics``, held site-wide (``events.clients.can_set_type``): a client's own people must never be able
to change how it is counted. Who set it and when is in the client's history.

One event can count as another type than its client (``BaseEvent.client_type_override``, with
``client_type_reason``): a department's show paid from the student fund, say. It is set with a reason in the Billing
panel on the event's page (``events:client-type``), by anyone with the site-wide ``events.edit_event_fund`` or
``analytics.edit_analytics`` (``events.clients.can_set_event_type``). LNL's own types aren't offered and an event ticked
LNL's own refuses one, because the tick decides those. It can be set on a closed event: it changes no money and no
record of what happened, only how the event is counted, as a client's type already does. A copy keeps it.

``finance.models.client_type_answer`` decides an event's type, in this order: ticked LNL's own; a type set on the event;
a type set on the payer; the event's own Workday fund; the payer's fund; otherwise unknown. A type set on the client
comes before the funds because a client can have the student organization fund on file and still be a department, and
the fund is copied onto its events, so only a deliberate choice beats it. ``finance.models.client_type_of_fund`` is the
one place a fund is read as a group. A type's ``purpose`` marks the one shown when only a fund or the LNL's own tick places a client, so code never
looks a type up by name. The type never decides what an event is charged; ``is_sga_funded`` does.

Survey
------

Once an event has happened, a scheduled job emails its requester the post-event survey, unless the event's *Send
survey* box is off, its kind isn't client facing or it is LNL's own. ``events/surveys.py`` has the rules: the requester,
the client's people and anyone with the emailed link can answer, signed in, once each, for 60 days, whether the event is
closed or not.

The questions are rows (``SurveyQuestion``), edited in the admin. A question can be for events with one kind of service
only, or skipped for a client who pays nothing. Each rating counts towards one of the dashboard's four scores. Once a
question has answers its wording is fixed, so retire it and add a new one to change it. Answers from before are in
``PostEventSurvey``, one column for each question, and count together with the new ones.

Files
-----

An event's files (``EventAttachment``) are private. They are stored under a random name in the private folder
(``data/storage.py``), and ``flow.download_attachment`` sends one, under the name it was uploaded with, to anyone who
can see the event. Deleting or replacing a file removes it from the server too. A row can hold a link to something kept in
SharePoint or Google Drive instead of a file, and has a kind (``FileType``, edited in the admin).

Anyone with ``events.event_images`` on the event, which working it gives, can add photos and say whether they may be used for
marketing (``views/files.py``). Anyone on the crew can edit its patch (``PatchRow``) and pull list (``PullItem``), one row
a line. Both are on the last page of the workorder PDF, with the schedule and who does what.

Calendars
---------

``events/entries.py`` decides what goes on a calendar, and every calendar and feed is drawn from it by ``events/cal.py``. There
are four audiences: everyone (Public events, meetings, public notes), members (every event shown to them, the cancelled ones
marked), exec (the undecided and hidden events too), and one person's own calls. Office hours are apart, because there are
several every day. The public feeds go a year back and keep an event once it has closed, since one that costs nothing closes
minutes after it is reviewed.

The *Calendar* page shows the members' one, with boxes for the undecided events and office hours. It also gives each person
addresses for a calendar app. An app can't sign in, so the address has a key (``UserPreferences.calendar_key``), and what it
gives follows the person's permissions at the time. *Make new addresses* changes the key, which stops the old ones. The
public feeds are at ``/list/feed.ics``.

Anything shown on a calendar has the ``cal_*`` methods (``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``,
``cal_location``, ``cal_link``, ``cal_guid``). ``cal.generate_ics`` writes the invites for crew chief emails and meetings.

Old code still here
-------------------

- The django-watson registrations in ``apps.py``. Nothing searches through it; site search is ``data/search.py``.
- The 2012 ``Event`` and its pages (``flow.assigncrew``, ``flow.rmcrew``, ``InternalEventForm``, ``my.hours_mk``). Every 2012
  event is closed, so they only matter to one somebody reopens.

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

Workflow
--------
.. automodule:: events.workflow
    :members:

.. automodule:: events.states
    :members:

.. automodule:: events.notices
    :members:

.. automodule:: events.tell
    :members:

Making events, and the lists
----------------------------
.. automodule:: events.making
    :members:

.. automodule:: events.lists
    :members:

Pricing and documents
---------------------
.. automodule:: events.pricing
    :members:

.. automodule:: events.documents
    :members:

.. automodule:: events.copying
    :members:

Report rules
------------
.. automodule:: events.reports
    :members:

Calendar entries
----------------
.. automodule:: events.entries
    :members:

Open positions
--------------
.. automodule:: events.interest
    :members:

Crew rules
----------
.. automodule:: events.crew
    :members:

Views
-----
.. automodule:: events.views.steps
    :members:
    :undoc-members:

.. automodule:: events.views.reports
    :members:
    :undoc-members:

.. automodule:: events.views.crew
    :members:
    :undoc-members:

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

.. automodule:: events.views.copies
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
