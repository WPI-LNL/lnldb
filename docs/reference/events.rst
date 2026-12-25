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
- **Sub-rental**: gear hired from outside and passed on to the client (the ``Rental`` model, ``flow.rentals``). Called
  sub-rentals on every page, quote and bill, so that "rental" means LNL's own gear going out; the model and its URLs
  keep the old name.
- **Gear rented out**: LNL's own gear lent to another organization for a price, on an event whose kind is priced item
  by item (``EventKind.priced_by_gear``). It is charged from the priced lines of the pull list.
- **Crew row**: one person on an event's crew (``Position``): a crew chief or assigned crew, with the departments they cover
  and their roles, or nobody yet while the row is **wanted**.
- **Crew chief** (CC): someone in charge of an event, a crew row whose tier is chief. The **lead** of a department is a
  crew chief marked as in charge of it, which is only a label.
- **Assigned crew**: someone expected to show up who isn't a chief, such as the LD or an A2.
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
     - Requested, Accepted, Confirmed, Canceled
   * - Requested
     - The client has asked; LNL hasn't answered
     - Accepted, Confirmed, Declined, Canceled
   * - Accepted
     - LNL will do it; the client hasn't committed
     - Confirmed, Canceled, back to Requested
   * - Confirmed
     - Both sides are committed
     - Happened, Reviewed (early, with a reason), Canceled, back to Accepted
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
   * - Canceled
     - Called off by either side
     - The same, or Reviewed to bill costs still owed

**Every change goes through** ``events.workflow.move``, which checks the move exists and writes a
``StatusChange`` (who, when, from, to, why). Each move has its own permission; ``workflow.MOVES`` is the table.
``events/views/steps.py`` has the pages, and ``steps.buttons`` decides what the event page offers. Warnings (no payer
and no client, a missing report, an event that isn't over, a bill that isn't paid) never stop a move. Some ask for a reason.
An empty payer means the first client pays, so confirming one with no payer asks for a reason only when it has no client
either; with several clients it says which one will be billed, without asking. The log keeps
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
   price list, and the LNL contact and payer its program or kind names when nobody chose one. On the form, choosing
   a program fills its two in at once (``static/js/event-form.js``, from ``mkedrm._programs``). It is made without
   services: saving goes on to the services page, after asking about the requester's clients if that is needed
   (``mkedrm.add_to_clients``, with ``?then=services``).
2. **Accepted**, **confirmed** or **declined.** Only officers and the people tied to it see it until it is confirmed
   (``steps.approval``), which shows it to whoever its kind says (see "Who can see an event") unless the officer keeps
   it hidden. Confirming can change the times and clients and lists the services, with a link to their own page. It
   warns about the client's unpaid bills and delinquent clients, and emails the VP list. It never adds the contact to the client; if the client changed, it asks afterwards.
   The client is never emailed about a decline or a cancellation; a person tells them (``events/notices.py``).
3. **Crewed.** Crew rows are filled, members sign up, and crew check in and out on the day. See "Crew" below.
4. **Reported.** Each crew chief writes a report. See "Reports" below.
5. **Happened.** A scheduled job sets this once the end has passed (``events/jobs.py``).
6. **Reviewed for billing** (``steps.review``): the clients and client to bill are confirmed. Anyone still
   checked in is marked as having forgotten to check out, which only warns. An event that comes to $0 gets *No bill needed* here.
7. **Billed and paid.** Finance takes over: the Billing page, bills, multi-bills, the client's Workday form
   (``flow.WorkdayEntry``) and payments. See :doc:`finance`.
8. **Closed**, by the Treasurer from the Billing page, or by the scheduled job when there is nothing to bill. Closing it
   from its own page instead warns when its money isn't settled (``finance.billing.money_left``) and asks why.

**Canceled** can happen any time before it has happened. Officers can cancel any event; the contact and the client's
people can cancel their own, and the VP is told. Whoever is assigned to it is told, and again if it is reopened.

**Not ours, keep on calendar** is for an event that still happens without LNL. It becomes a Placeholder on the same row,
keeps its status, shows on the members' calendar, and drops out of the crew and billing lists and the ones waiting for an
answer. A new event made as a Placeholder shows there at once too, since nobody confirms what LNL isn't doing. Giving one its
old kind back hides it again until it is confirmed (``BaseEvent.follow_kind``).

*Never settled*, in the event list, is the clean-up list: requests whose date passed without an answer. *Gear still
out* lists the rentals of LNL's gear with a line ticked Out and not Back.

``BaseEvent.status`` is the word pages and calendars show: the status, and once the event is reviewed, where its bill is
(To Be Billed, Awaiting Payment, Paid, No Bill Needed). It reads the event's bills, multi-bills and *No bill needed*
record, so a list that shows it fetches them with the events through ``events.models.with_bills``, or each reviewed
event costs up to five queries. *Paid* means any bill is paid, where finance's pages go by the latest bill.
``events.progress.next_step`` says what happens next as a sentence for the top of the
event page. ``events.progress.tab_flags`` puts the same thing on the tab it concerns: crew chiefs still needed on Crew
before the event, reports still due on Reports after it.

Crew
----

``events/crew.py`` has the rules, ``views/crew.py`` the pages.

**The crew.** Three tiers, decided in ``docs/plans/crew.md``:

- A **crew chief** is in charge. Every chief owes a report and has a chief's rights on the whole event (the table under
  "Who can do what"), lead or not. A chief must be an active member, alumni or an officer (``crew.may_be_chief``, the same
  groups the old crew chief picker offered). There is no way round it: anyone else is refused.
- **Assigned crew** are expected to show up for a job. They see the event and keep its pull list, nothing else.
- **Stagehands** have no row. They sign up (``CrewSignup``), saying which parts they're coming to, or just turn up. Signing
  up opens as soon as they can see the event, before it is confirmed, and closes once it is over or called off
  (``crew.can_sign_up``). It replaces reacting to the call for crew in Slack's #work-announcements.
- A stagehand also says how long they can stay: the whole time, late, leaving early, or both. They pick a time of day,
  and ``crew.on_the_day`` puts it on whichever of the event's days is nearest the event, so 12:30 AM on a show that runs
  past midnight is the next morning. A time outside the event warns after saving, and is kept. The times show on the
  Crew tab ("from 7:00 PM", "until 9:30 PM"), in My calls and in their calendar feed. They are only a plan: hours come
  from checking in and out, and nobody is told when they change. Assigned crew have no such times, since they are
  there the whole time.

Each chief or assigned crew member has one crew row per department (``Position``): its tier, the person or nobody while
wanted, its role, its one department (a single ``PositionArea``), whether they lead it, an optional call time and the
occurrences it is called for. Someone in two departments has two rows; the same person twice in one department is
refused by the form, since the department is in a table of its own and the database can't. The *Edit crew* page lists
the departments the event books first, under "Booked on this event", and every other under "Other departments", since
crew are often picked before the services are settled; a group, or an event that books nothing, gets one plain list. The
role is free text, with no list of suggestions behind it: migrations 0074 and 0075 dropped the crew roles that were
edited in the admin (``CrewRole``), so every row picks its department itself. Nothing checks a role against trainings. Code reads the tier and the department,
never a role.

- Officers and any of the event's chiefs change the whole crew (``events.assign_positions``), on the *Edit crew* page.
- A chief can be ticked as the **lead** of their row's department. It is only a label, shown on the Crew tab, the
  event list, the meeting page and the workorder, to say who is in charge of that department. There is no limit, but
  saving warns when a department has two leads (``crew.double_leads``).
- A new row starts as a crew chief.
- *Needs a chief* (``crew.chief_gaps``, ``lists.needs_chief``) means the event has no chief, books a department no chief
  covers, or has a chief row still wanted. The event page, the list and the daily email all use it.
- The crew of a group is copied to each of its events. A later change to the group's person follows to the events that
  still had the old one. Someone already in that department of an event's own crew keeps their own row there.
- Being put on an event's crew sends chiefs and assigned crew alike an email with the workorder and a calendar invite, a
  Slack message, or both, as their preferences say (``events/signals.py``). A place on a group's crew is one short
  message. A second row for the same person (another department) sends nothing more.

``event.chiefs`` is the event's crew chiefs, and ``crew.chiefs_of(user)`` what someone is chief of. Old crew chiefs were
moved over by events migration 0056 as chiefs of the category their note named, not ticked as lead. Migration 0061 split every row covering several departments into one row per department, with
the role names of that department as its text; the first department keeps the row's hours, check-ins and interest. Migration 0063 dropped the crew row's note and
override reason and the suggested role's training. Migrations 0064 and 0065 renamed the named crew tier to assigned crew, stored as ``assigned``.

**Who came** (``crew.turnout``) is on the Crew tab: every chief, assigned crew member and stagehand who signed up, and
anyone who walked up and checked in, each with whether they are here, came (and their hours), or didn't check in once
check-in has closed. It is worked out from the check-ins and hours, never stored, and nobody marks a no-show.

**Open positions** (``events/interest.py``) lists the wanted rows on confirmed events, and a chief an event is missing,
for each department it books that no chief covers. Asking for a missing chief makes the wanted row. Members ask with a
note, and see only their own asking. People with ``events.see_crew_interest`` (exec and AVPs) see who asked, how often
each has done the job, what else they are on that week and their valid trainings, and give it to one of them, which takes
``events.assign_positions``. Someone who can't be a crew chief is marked and can't be given a chief's row. Someone already in the same department of the event's crew keeps their row, which takes
the wanted row's tier, its role if theirs has none, and its lead tick; someone in another department gets it as a second
row. Filling a row, from here or anywhere else, closes the asking. The board is the same list full
screen for a general body meeting, and names nobody.

**Crew chief calls** (``events/calls.py``, ``docs/plans/cc-interest.md``) are how the VP asks who wants to be crew chief
for a term's events, part of a term, or one event, in place of a form made fresh each time. Exec (``events.make_crew_calls``,
the Officer group) makes a call, puts in Event Production's events still to come that need crew (films are left out,
and an event in a group goes in as its group), and edits each card: what members tick (a department, with a role to
split it, such as Sound with FOH and Monitors, and a pitch), the services it shows, the picture and its own questions.
A card lists the event's parts shown on the calendar, such as a rehearsal, or a group's events, with their times.
The standard questions are kept in the admin (*Crew chief call questions*, seeded by
migration 0098): each is asked about each event (``per_event``, migration 0100), and copied onto every card put in a
call, or asked once, and copied into each new call. Changing them never changes a call already made. A call moves from draft
to published, open and closed (``calls.MOVES``); an open call past its closing time counts as closed, and reopening it
clears that time. Only a draft can be deleted. A card warns exec when members can't see its event yet (it stays off
their view of the call), when it isn't confirmed, and when it has nothing to tick. The picture is the event's or the
group's (``Event2019.picture``, ``EventGroup.picture``; migration 0103 moved the cards' pictures there), set from the
card or from the event's *More* menu and the group's page by whoever makes calls or decks, copied by Duplicate, and
kept as a private file under ``eventuploads/pictures/``. The site sends nothing about a call.

Members (``events.view_events``) find published and open calls in the same list and read them; a card whose event, or
all of whose group's events, they can't see is left off. While a call is open, those who may be a crew chief
(``crew.may_be_chief``) answer it (``CallAnswer``): a reply to each question (``CallReply``; ticked boxes one per line)
and, for each card, what they ticked (``OptionAnswer``, none for a card left unticked). A card's questions stay folded
until something on it is ticked, and a card with nothing to tick asks nothing. Its required questions are required
only of someone who ticks something on it. A card lists each department's services under its tick box (once, under
the first, for a split department), and those of a department with nothing to tick above them. They change their answer until the call closes, and a
card added since is marked *Added since you answered*. Home shows each open call someone may answer and hasn't
(``calls.waiting``). Exec opens the same page from *As members see it*.

Exec and AVPs (``events.see_crew_interest``) read the answers from the call's *Answers* page: for each card and each
thing to tick, who ticked it, how many things each ticked in the whole call and their replies to that card's questions; then each person's
whole answer. Home shows them each open call with its count of answers. *Make crew chief* (``calls.give``, which takes
``events.assign_positions``, on the event for an event) makes one of those who ticked it crew chief of that department
with its role: it fills a wanted chief row in the department if there is one, and someone already in the department
keeps their row, made chief (``interest.assign``). On a group it goes on the group's crew, which copies to each of its
events. Someone who can't be a crew chief is refused, and an event that isn't confirmed warns. Nobody is told unless
*Tell them now* is ticked, which sends the usual crew notice; exec tells people.

**GBM slides** (``events/decks.py``, ``docs/plans/gbm-slides.md``) are decks for each general body meeting, under
Events, *Slides*. Exec (``events.make_slide_decks``, the Officer group) makes a deck, its title starting as the next GBM's
date (a meeting of type General), adds events still to come that need crew, single events of a group or the group, and
orders them: each goes in by date among the slides there, then the up and down buttons move it. *Make slides* on a call
starts a deck with the call's events. A deck keeps only which events, their order, the VP's line on each and the
overrides (``DeckSlide``); everything else is read from the event every time a slide is drawn (``decks.slide``): the
name, when, where and for whom, *Not confirmed yet*, the event's calendar parts or the group's events when *List its
parts* is ticked, and each department it books or has a crew chief in, under one heading in yellow: its services
(without the department's name again: *Level 2*, not *Lighting Level 2*), then a line per chief row with the chief's
name or *Crew chief wanted*, and the role after it when there is one (a split department has one row per role). A line still wanting a chief takes the pitch of the event's newest
card in a call that was published. A chief is named by first and last name, never a nickname. Overrides replace the name,
when, where, a department's chief line or the picture, or hide the picture, the pitches, the services or a department,
until cleared. A canceled event's slide says *Canceled*. The deck page warns exec of an event called off, over, hidden
from members, deleted, or in the deck both alone and as its group, and of a slide that doesn't fit even at the smallest
type (``slides.fits``).

Since the slides are pasted into PowerPoint, each download notes what its slides said (``DeckSlide.downloaded``, a
``decks.fingerprint``), and the deck page tags each slide members see that has changed since, or was added since, with
*Download changed slides only* getting just those, numbered by their places in the deck. Each override also notes what
the event said under it when it was written (``override_basis``, from ``decks.plain``); when the event changes under it,
the deck page says so (``decks.hidden_changes``), until the override is rewritten, cleared, or kept with *Keep my
overrides as they are*.

Slides (``events/slides.py``) are 1920 by 1080 pictures drawn with Pillow and its own font; a slide too full for its
normal sizes is drawn with smaller type, step by step, down to 70%, and only then stops at the bottom. The deck page
shows them one under another and full screen one to a screen. Exec downloads a zip of numbered PNGs to paste into the
meeting's PowerPoint. Members see a deck once it is shared, without the slides of events they can't see.

Every morning a scheduled job (``jobs.no_lead``) emails the confirmed events in the next week that need a chief, saying
which departments ("no Sound chief"): films to the Head Projectionist's list, the rest to the VP list. An event is listed each day until it has the chiefs it needs.

**Where someone is expected** is worked out once, in ``crew.calls_of``: their crew rows and what they signed up for, from
their call time, their parts of the event, or its first part. *My calls* and their calendar feed both show it.

**Checking in** is on the event, for anyone who can sign in and see it, member or not. It opens at the earliest start
among the event and its occurrences, and closes five hours after the latest end (``events/checkin.py``); outside that,
``crew.check_in`` refuses. Plan setup as an occurrence named "Setup", so setup crew can check in to it. A person has one
open check-in at a time, and checking in makes no hours.

**Checking out** asks when they came and left, then how the hours split between the event's categories and General. Those
are what is booked, the departments its crew cover, and Projection at a film (``crew.categories_on``); typed hours offer the same. It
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

Every report is written and changed on one page (``cc_report.html``, ``forms.ReportForm``), an event's or a whole
group's. Your own report saves itself as a draft while you write it (``static/js/report_autosave.js``). Only its author
sees a draft, and it counts as missing. Once it is handed in, and for a report in someone else's name, typing is not
saved as it goes, since that would change what officers read: a copy stays in the browser until the page is saved, and
if it is closed first the next visit offers to put it back. The line beside the buttons always says which of the two it
is. The box is ``forms.ReportEditor``: the site's markdown editor, taller and with a placeholder, and its Preview button
is labeled. The suggestions above it are ``ReportPrompt`` rows, edited in the admin (seeded by migration 0083, which
lets officers edit them). A report can be written or changed at any time, on a closed event too, and only an open
event's reports can be deleted.

Officers with ``events.add_event_report`` can write reports without being a crew chief, for themselves or for someone
else, such as one sent by email. Their page asks whose report it is, starting on them. Naming someone else stops the
draft (a draft is only ever its author's): the page saves only when asked, and what was drafted moves to that person,
replacing any unfinished draft of theirs. Nobody gets two reports on one event. Whose a report is is said only when it is
made: a report already handed in keeps its author. Anyone can change a report in their own name, and
``events.change_ccreport`` lets an officer change anyone's.

The event page's Reports tab has one button: ``Write your report`` for a chief whose report on it isn't in, else
``Add report`` for officers. Add report is the officer's own page until their report is in, then a new report in someone
else's name. Each report has one Edit beside it.

Anyone who was on the crew can leave a note for next time. It is never owed.

A scheduled job reminds whoever owes a report, or whose event has no hours, the day after the event and then weekly for
three weeks (``events/reminders.py``), by email or Slack as their preferences say. Officers can send one by hand.

The **Hall of Shame** (``accounts.views.shame``) lists active members by the share of their reports that are missing. It
counts events that are over, leaves out canceled ones, and counts a group once.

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
Film does. It can't be ticked once there is a bill. The form hides it for a kind that is never billed, and grays out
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
its place is filled in when it joins, unless it was given one on purpose. An event that is closed, canceled or declined
keeps the payer it had when the group's changes. Neither level has a status; their pages say where their events stand. A page shows
only the events its reader can see, and nobody else can open it.

A group is **reviewed in one step** with its events (``groups.review``). Events still to come are reviewed early, with a
reason. One LNL hasn't agreed to yet holds it up, and canceled and declined ones are left out. Until the whole group is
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
- one-offs;
- LNL's own gear rented out (``Event2019.gear_total``): the pull list lines with a price, on a kind priced item by item.
  See "Renting LNL's gear out" below.

``Event2019.is_sga_funded`` charges the client only for rentals (without the fee) and one-offs: LNL's own services and
its gear rented out come to $0. ``cost_total`` is the figure billed. Finance reads it and its parts, and works the same sums out in bulk in
``finance/activity.py``, so a change to any of these properties changes bills and has to be made in both.

**The services page** (``views/lines.services``, ``forms.ServicesForm``, ``docs/plans/services-editor.md``) edits an event's
services, the answers to each one's questions (``ServicePrompt``, ``ServiceAnswer``) and its extras in one place, a card
for each category the price list offers something in. A card has the services booked in it, dragged into order
(``static/js/line_order.js`` fills hidden order boxes, kept on save; quotes, bills and workorders follow
``ServiceInstance.order``), a button that adds a service in that category, and the category's extras (``Extra.category``)
folded away. The cards are listed at the left like the event form's parts (``ServicesForm.parts`` counts each one's
boxes that need fixing), and a booked service is taken off with the X at its end (``formset_rows.js``, which ticks
its hidden ``remove`` box). A service can only be changed to another in its own category. Saving the first projection
service on an event that isn't a film warns that only films are projection's, and asks to change its kind if it is one;
an Event on purpose (a film on the quad) keeps it. ``Extra.services`` is not
used by the page.
Choosing services, their order and extras takes ``adjust_event_charges``, the notes and answers ``edit_event_text``;
someone with only the second sees the rest as text. Changing a service to another moves the old answers into its notes.
Saving applies the automatic discounts again and tells people as an edit does (``mkedrm.tell_of_edit``, with "services"
as the field, which crew chiefs can subscribe to in Preferences). The old extras and What's-needed addresses redirect to
it; a 2012 event keeps its own extras page.

**Who sets the price.** Services, extras, rentals, one-offs and the prices of gear rented out take ``events.adjust_event_charges`` on the event, which
officers and its crew chiefs have. The price list, fees, discounts, *SGA-funded*, the payer and *billed in bulk* are for officers: they take
``events.edit_event_fund`` for the whole site, so being the event's own client or crew chief isn't enough. So are the
requester and the clients (``events.adjust_event_owner``, site-wide only): a client's owner can't move an event to
another client, whose members would see it and might be billed.

**Renting LNL's gear out** (``docs/plans/equipment-rentals.md``). A kind with *Rents out LNL's gear* ticked
(``EventKind.priced_by_gear``; the seeded Rental kind, by migration 0086) has no services: it is quoted and billed for
the gear on its pull list. A pull list line (``PullItem``) on such an event can have a price each (``unit_price``), for
each week, day or the whole rental (``per``), charged for ``periods`` of them; with ``periods`` empty it is the event's
start to end in whole weeks or days, rounded up and at least one (``PullItem.period_count``). The event's start and end
are the pick-up and return, and the bill says so. A line with no price isn't charged, which is every line on any other
kind. Gear takes no discount, fee or rental fee, and like LNL's services an SGA-funded event doesn't pay it. Setting the price
takes ``adjust_event_charges`` (the pull list page shows it to others but won't change it); anyone who keeps the pull
list can add lines, and ``crew.on_crew`` lets ``adjust_event_charges`` keep it too, since a rental has no crew. On these
kinds the event page has a Gear tab instead of Services, the services page sends people to the pull list
(``Gear and prices``), a new one goes on to it rather than to services, and Confirm lists the gear. The price breakdown,
quotes, estimates (a *Gear* section in ``documents.snapshot``) and the 2025 bill list each priced line. The page shows
only Detail, Schedule, Gear, Billing and History: no Crew, Reports, Resources or Survey tab, the pull list is on the
Gear tab, and no post-event survey is sent (``surveys.due``). On these kinds the pull list's tick means a line went
out, and a second box, *Back* (``PullItem.returned``), is ticked when it returns, so what went out is kept
(``files.mark_pulled`` takes either). Once the event's end has passed, a line out and not back puts "N not back" on the
Gear tab (``progress.tab_flags``, from ``crew.still_out``) and a warning above its lines, until it is closed. Any kind can carry terms printed under the total on its
estimates, quotes and bills (``EventKind.quote_terms``, in the admin); the Rental kind is seeded with one saying the
renter answers for lost or damaged gear (migration 0088). Copying a pull
list keeps prices only onto a kind priced item by item, and works out how many weeks or days again from the new dates.

**Prices freeze** (``events/pricing.py``) when a quote is made, or else when the event is billed, alone or on a multi-bill.
Each service, extra, fee and discount keeps its price or percentage on its own row, and the rental fee's percentage goes on
the event, so a price list can change without touching it. A gear line's price is typed, so it needs no freezing, but a
priced line with no ``periods`` gets the number worked out from the dates, so moving them later doesn't change what was
quoted. Before that, prices are read live from the list. A line added or
changed after the freeze takes today's price until the next quote or bill, and the Billing tab names it. *Reprice* lets go
of every frozen price, with a reason. ``manage.py price_drift`` lists the billed events that had moved away from their bill
before prices were frozen.

**A price that can't be worked out says so.** A fee or discount with no percentage on the event's price list, or an event
with no price list, shows an error on the Billing tab (``pricing.problems``). Making a quote or reviewing the event then
needs a reason.

Quotes and estimates
--------------------

``events/documents.py`` has the rules. An officer makes a quote or an estimate, for an event or for a whole group, and
attaches the PDF to their own email to the client. The site never emails one: a quote usually comes up in a thread with
the client, and should read like it. Making one keeps the PDF, the total, who made it and its lines
(``documents.snapshot``) as a ``Document`` that never changes, and downloads the PDF (the page comes back with
``?download=`` and ``lnl.js`` fetches it). Making another is the next version, and only the latest of its kind counts.
After a quote was accepted, a newer one says "Revised quote not yet accepted" at the top of the event until somebody says
yes to it (``documents.revised_quote``). When what the event (or group) comes to differs from its latest quote, the top
of the event or group says so with both totals until a new quote is made, and confirming warns
(``documents.stale_quote``). Estimates aren't checked. The bill a client is emailed (by finance) is kept the same way, and a group's
bill with its group. An estimate is the quote with another word in its corner, and freezes nothing; a quote freezes the
prices. A group's is one PDF, a page listing its events and then each event's own pages, and a quote freezes every event
in it.

Officers with ``events.send_event_documents`` make them, preview them, and record that the client said yes. It is one
click from the Billing tab; a page showing the price comes first only when something is wrong with it (a problem needs a
reason, kept in the event's history) or it comes to $0. Recording a yes tells exec, and nothing is confirmed; confirming
an event with no accepted quote warns, and the note can say how the client agreed. Before review, a client who opens the
event's quote gets the latest one made. Clients have no page of their own for a quote: one they could use, such as an
interactive quote, may come later.

``Quote`` rows are the HTML of quotes and bills from before this. They can still be opened, and nothing makes new ones.

Services, rentals and costs
---------------------------

Services are dragged into order on the services page; quotes, bills and workorders follow it. A service can have
questions for the client (``ServicePrompt``, edited on the service in the admin), answered on the services page with a
box for notes. The notes are drawn with the ``notes`` markdown style (``MARKDOWN_DEUX_STYLES`` in settings), where a new
line is kept and a bare link is clickable, on the event page and the workorder. Rentals (gear LNL hires in) don't record which company they come from: the vendor list was removed (migration 0084).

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
``BaseEvent.copied_from`` remembers the source. A copy of a canceled event can be
marked ``rescheduled``, and each page then links to the other.

*Who can see it* is for people with ``events.edit_event_visibility``: the kind's usual, or any visibility picked by hand. It
starts at the original's if an officer had hidden the original, and a group's offers that for each of its events. Anyone else
doesn't see the choice, and their copy of a hidden event is hidden the same way.

*Repeat* makes a series, weekly or every two weeks, up to 30 at once. Each is an event of its own afterwards. Only the
first replaces a canceled event.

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
   * - Assigned crew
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

Every event has a kind (``EventKind``): Event, Film, Rental, Internal, Placeholder or Test / Joke as seeded. Kinds and
their sub-types (Training, Setup, Strike and Maintenance for Internal; Internal showing for Film) are edited in the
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
     - Finance's figures and pickers, the survey charts, films shown
   * - ``needs_cc_report``
     - Which chiefs owe a report
   * - ``priced_by_gear``
     - No services: priced from its pull list, and no crew, reports, files or survey (see "Renting LNL's gear out")
   * - ``quote_terms``
     - Printed under the total on its estimates, quotes and bills
   * - ``default_visibility``
     - Who can see one once it is confirmed; a sub-type can have its own
   * - ``default_location``, ``default_start``, ``default_end``, ``default_payer``, ``default_lnl_own``,
       ``default_lnl_contact_position``
     - What a new event, and the bulk film form, start with

Where the site needs a particular kind it asks for the one with that ``purpose`` (new events, the bulk film form,
events LNL isn't doing, tests). Giving a purpose to a kind in the admin takes it from the one that had it, and it can't
be cleared, so there is always one. The admin's event list can filter for events that look like another kind by name, and
change the kind of the ones ticked.

``CalendarNote`` holds things that belong on calendars but aren't events, such as WPI academic days: a title, a first
and last day and an audience. Officers add several at once with *Add notes* on the Calendar page, a row each
(``views/notes.py``, the ``add_calendarnote`` permission, given to the Officer group by migration 0070), and change or
delete one by clicking it on the calendar. Both pages also open from the Secretary's *Terms and meetings*, and go back
to the page they came from (``?next=``). The admin still has them, and copies a year's notes 52 weeks forward.

``Term`` holds WPI's terms: A to D and E-Terms 1 and 2, each with its first and last day of classes (migration 0078;
0079 adds 2026 to 2027 and that year's academic days as public notes, and lets officers edit terms). Every term from
A16 on is in ``events/data/wpi_terms.csv``, from WPI's published calendars (the revised ones where WPI changed a year, as
in 2020 to 2021, with a note on any date to check), and the coming year's academic days are in ``wpi_days.csv``.
``python manage.py load_terms`` adds what a database doesn't have, keeps a term typed in with other dates (``--update``
sets it to the file's), and has ``--dry-run``. A new year is new rows in the files and the command run again, not a
migration; it can also still be typed into the admin. ``events/terms.py`` says which term any day counts in: a break stays with
the term that just ended, except that the weeks before A are A from the day after E-Term 2 ends (orientation) and C
counts from January 1, so December is B. ``counts_from`` moves that cut for one year. A day no row covers has no term:
nothing is guessed, so a term whose next term isn't typed in yet ends on its last day of classes. ``BaseEvent.term`` is the term of its start, shown as a tag on the event page and as a column
on the event lists, which filter by term with ``?term=B26``. Every calendar and feed draws each term's first and last
day and the breaks between them, from the rows. Home's "This term", finance's *Event activity* report and finance's memo
matching read them too. ``terms.year_before`` gives the same term a year earlier and ``terms.same_point`` the day as
far into another term, for comparing a term still running. ``terms.term_now`` is the A to D-Term whose classes are on, or
between terms the next to start: office hours and each term's meetings (:doc:`meetings`) are shown for it. The
Secretary page shows an academic year's terms (``terms_of_year``, A and B of one year and C to E-Term 2 of the next)
and edits their days of classes and adds a new year's (:doc:`accounts`).

``OfficeHour`` is one weekly slot an officer keeps, in one term (``events/office_hours.py``). Each of A to D has its own
set; E-Terms have none. An officer sets theirs on *Office hours* (``/my/office-hours/``, the ``manage_hours``
permission) for the term whose classes are on, or between terms the next one, and can copy the last term's set they had.
A slot shows on the calendars, the profile page and the API (``/api/v1/office-hours``, which the club's website reads)
only on its term's days of classes, and only while its officer holds an ``accounts.Officer`` position, so someone who
leaves exec drops off at once. One with no term never shows. The ``office-hours-reminders`` job emails everyone on exec
on the first day of classes, and again a week later those with none for the term. Migration 0081 put the slots of
people then on exec into the term of the day it ran, and deleted the rest.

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
which then stays. People tied to an event see its page whatever the visibility. A canceled event drops off the public
list, calendar, feeds and API, and stays on members' pages and calendar, marked as canceled.

``visible_to(user, events)`` filters a list, ``public(events)`` is what a page with no login may show, and
``can_view(user, event)`` is the rule for one event's page, and for anything that shows the same details, such as
its calendar file and its workorder PDF (``pdfs.views.check_can_view_workorder``). ``events.event_view_sensitive`` is a different permission: it shows the internal notes, not hidden events.

Pages
-----

.. list-table::
   :header-rows: 1

   * - Address
     - What
     - Code
   * - ``/db/events/``
     - The event list, one status at a time (``?status=``), with dates (``?from=``, ``?to=``). ``?view=calendar``, from old
       links, opens the Calendar page with the same list; the list itself has no calendar. Old per-status addresses redirect here.
       ``?projection=`` picks a side: ``only`` (Projection) shows the films, ``hide`` (Event Production) the rest,
       and the choice is remembered in a cookie.
     - ``views/list.py``
   * - ``/db/events/view/<id>/``
     - The event page (template ``uglydetail.html``)
     - ``flow.viewevent``
   * - ``/db/events/status/<id>/<to>/`` and ``approve``, ``deny``, ``review``, ``cancel``, ``reopen``
     - One status change each
     - ``views/steps.py``
   * - ``/db/events/new/``, ``/db/events/edit/<id>/``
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
   * - ``/db/events/make/...``, ``/db/events/document/<id>/``, ``/db/events/reprice/<id>/``
     - Making quotes and estimates, reading one, recording an answer, and repricing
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

Every list marks a film, which is what projection is (``models.HAS_PROJECTION``: the kind's purpose, whatever services
are booked; LNL's own films book none, and an Event with a projection service is Event Production's), with a purple
bar at its left (``models.events_with_projection``), and so do the calendars. The Head Projectionist hears about edits to
films only. ``models.BOOKS_PROJECTION`` finds the Events that book a projection service, for the admin's *Looks like
another kind* and the cleanup after the deploy (``docs/plans/projection-by-kind.md``).

Each list is one entry in ``events/lists.py``: what it holds, who may open it, its columns and the dates it opens on. The
list, the Calendar page showing that list, and Home all read that. ``EVENT_VIEWS`` in ``data/navigation.py`` draws the tab row, and a test
checks the two ask for the same permission.

Pages and emails say what kinds of service an event has ("Lighting, Sound", ``BaseEvent.service_categories``), in the
order set on the categories in the admin. A service's short name (L1, S2) is an old code and is never shown.

Client categories
-----------------

Each client has a category (``ClientCategory``): WPI Student Organization, WPI Department, External or Joke/Test to start
with, edited in the admin. Officers set it on the client form. Code reads its box, never its name. *Expects SGA
funding* warns both ways (``clients.sga_warning``): when such a client pays for an event that isn't ticked SGA-funded,
and when an event is ticked SGA-funded but its payer's category doesn't expect it, which would charge nobody for LNL's
services. LNL's own events, and payers with no category, are left out. The warning shows to whoever may set SGA-funded
(``edit_event_fund``) after saving an event and on its Billing tab, and to everyone at Confirm, which still goes ahead,
because a student organization can pay from its own money and SGA can pay for something unusual.

The category doesn't decide anything about money. Finance's student organization or department still comes from the
Workday fund (``finance.models.client_type_for``), which is what Workday bills through. When the two disagree, the client's
page says so to those who can see its billing (``clients.fund_mismatch``). Migration 0072 filled in existing clients:
Personal ones became External, fund 810 a student organization and any other fund a department, and the rest were left
blank.

The Clients page lists clients that aren't archived, filtered by category. Whoever may archive a client
(``deprecate_org``, officers) also gets a switch to the archived ones. Archiving and unarchiving are actions in the
admin. Archived clients are left out of the client pickers.

On the New and Edit event pages, whoever can see clients gets a panel under *Clients* for each client and the payer
picked: email (flagged when there is none), person in charge, phone, fund and worktag for those who see billing, when it
last changed, and *Edit client* in a new tab (``orgs.details_for_event_form``, ``static/js/client-details.js``). It is
fetched again as the pickers change and when the page is shown again, so details fixed in the other tab appear. That is
the time to bring a client's details up to date, with the client on the phone or in the email being typed in.

The site never asks a client to check its details. The yearly check that did (an email each year to the person in
charge, and its check page) was removed by migrations 0076 and 0077: a client's details are best brought up to date
when an event is made for it, and finance confirms the worktag with the client for every bill. Officers can still record
that they checked a client's billing details by hand (``OrgBillingVerificationEvent``, the *verify* page).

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
SharePoint or Google Drive instead of a file, and a note. Files tagged before with the services they are for
(``for_service``) keep the tags, and the workorder still says "attachment available" under those services, but the Edit
files page no longer asks, and nothing shows them on the event page. Kinds of file were tried on this branch and dropped
by migration 0069.

A copy of an event made with its files gets copies of all of them, so deleting one event's leaves the other's.
``events.event_images`` is a permission from before, given to crew and clients on their own events, and nothing checks
it now: the Add photos page that used it was removed on 2026-12-15 (migration 0068 dropped its marks).

The pull list (``PullItem``) is the gear to bring, a line for each thing, and anyone on the crew keeps it (``crew.on_crew``,
which also lets whoever can change the crew or the charges) until the event is closed. On a kind priced item by item its
lines carry prices too (see "Renting LNL's gear out"). Each line says where it is pulled from: one of the locations marked ``holds_equipment`` in the
admin, or none. The Resources tab (``#files``) shows it split by place (``crew.pull_list_by_place``), so whoever is at one shelf reads only
theirs. Tapping a line ticks it off at once (``files.mark_pulled``, with ``static/js/pull-list.js``), and a short form
under it adds a line, starting at the place used last. The page keeps itself current, since several people pull at once
from their own phones: the script fetches the lines again (``files.pull_list_now``) every ten seconds while the page is on
screen, and at once when someone comes back to it, and swaps them in only if they changed. It stops while the phone is
locked or the tab is in the background, and skips a fetch while one of its own ticks is saving. A tick saves the state the
person saw ("pulled" or "not pulled"), not a flip, so two people tapping one line at once both get it ticked. A tick
on its way says "Not saved yet" on its line; one that fails or takes over 15 seconds goes back. While the phone is
offline, or a fetch fails, a warning over the list says ticks may not save and the list may be out of date, until a
fetch works again. Ticking is
not kept in the event's history, because it changes so much while the crew pulls; editing the whole list (``files.edit_pull_list``) is. The list is on the last page of the
workorder PDF, split the same way, with the schedule and who does what. A duplicate gets the list, unticked, and
`Copy from another event` (``files.copy_pull_list``, ``copying.copy_pull_list``) adds any event's list the person can see
to this one's, unticked, after the lines it has.

Calendars
---------

``events/entries.py`` decides what goes on a calendar, and every calendar and feed is drawn from it by ``events/cal.py``. There
are three audiences: the feed, members (every event shown to them, the canceled ones marked) and exec (the undecided and
hidden events too). Office hours are apart, because there are several every day.

The feed, ``/list/feed.ics``, is the one address for a calendar app, as on production (``docs/plans/calendar-feed.md``). An
app can't sign in, so it has no login: the confirmed events members can see, not tests, their occurrences shown on
calendars, and every meeting, all a year back (``entries.for_feed``). It keeps an event once it has closed, since one that
costs nothing closes minutes after it is reviewed, and drops one that was canceled or declined. Office hours, WPI's terms
and breaks, and calendar notes stay off it. An event whose times aren't known yet is all day, its name saying "time TBD".
Anyone with the address can read it.

The *Calendar* page shows the members' calendar, with the Show filter and the partition switch, and its *Subscribe* button
gives the feed's address. The public event list has no *Subscribe*.

Anything shown on a calendar has the ``cal_*`` methods (``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``,
``cal_location``, ``cal_link``, ``cal_guid``), and ``cal_kind``, which of ``cal.KINDS`` it is: an event, a part of one, a
meeting, office hours or an academic date, which takes in calendar notes as well as WPI's terms and breaks (to a reader
they are one thing, though notes are typed and terms are worked out). ``cal.generate_ics`` writes the invites for crew
chief emails and meetings.

The members have one calendar, the Calendar page. The menu of its *Events* chip is one list of tick boxes: the stages
(``cal.STAGES``, the status colors, so the menu is the key and the page has no other), occurrences (the kind ``part``),
*Only ones that need a chief* (``lists.needs_chief``) and the side; the chip says the side and the chief box when they
narrow it. *Not confirmed yet* (``cal.UNDECIDED``) is offered only to exec, ticked at first, and ticking it is what has the
feed send ``entries.for_exec``. An old link to a list's calendar (``?status=``) comes back with that list's stage ticked
(``cal.LIST_TICKS``); a list that isn't a stage opens the calendar as it starts. Its feed
(``cal.EverythingCalJsonView``) and the public one send the kinds in ``?show=``, a list such as ``event,part,meeting``.
``cal.offered`` says which kinds and stages a calendar offers a reader and which are on at first (``cal.CALENDARS``: the
members' calendar and the public calendar): on the members' calendar meetings only to who can list them, *Not confirmed
yet* only to exec, and on the public calendar events, their parts, meetings and academic dates with public notes, with no
stages to choose. Where there is more than one to choose, the *Meetings* chip has a menu of meeting types
(``cal.meeting_boxes``): a box ``meeting-<id>`` per type with a public name, then ``meeting-other``, all on at first; the
feed marks each meeting's ``meetingType`` and the script hides those unticked. An old ``?show=`` with ``meeting`` and no
types ticks them all. The public calendar has the meetings of types with ``public_calendar`` ticked, from today on, linking
nowhere. Office hours are off at first everywhere. The calendar script asks a feed for a month at a time with every kind the reader may see, keeps it, and does the showing and hiding itself, so every change is
drawn at once; the months either side are asked for ahead. It
keeps the reader's place: a change to what shows keeps the week at the top where it was, another view opens on the day in
sight (today if it is there), *Week* keeps its hour, and ``?date=`` is that day, so a reload comes back to it. For that
the feed sends both sides of the partition, a film and its parts marked ``projection`` (the Projection side of
``models.projection_filter``), says each one's ``stage``
(``cal.stage_of``), and on the members' calendar marks ``needsChief`` the ones that need a crew chief. A break or any
academic date of more than a day is drawn as a shade over its days rather than an entry, a note's name a link to it. The
ticks are remembered in the browser for each calendar (``localStorage``); an address with ``?show=`` wins. The public
feed sends plain text, as the members' does, and the public page's key has only ``cal.PUBLIC_STAGES``. Each entry of the JSON says its ``kind``. An event and its parts share ``together``
(their group's, when the event is in one, so a whole group goes together); a part carries its own name and its event's, and
an event the number of parts it shows on calendars, and its tooltip starts with what it goes with (*Part of VOX Mean
Girls C27 (3 parts)*, *In Spring Weekend*). The group's name is left off the public calendar. On the site's calendars a
meeting is named by its type (*Exec meeting*); the ``.ics`` feeds keep *LNL Meeting - Exec*.

Old code still here
-------------------

- The django-watson registrations in ``apps.py``. Nothing searches through it; site search is ``data/search.py``.
- The 2012 ``Event`` and its pages (``flow.assigncrew``, ``flow.rmcrew``, ``InternalEventForm``, ``my.hours_mk``). Every 2012
  event is closed, so they matter only when somebody opens an old event.

Known oddities
--------------

- Rentals are not in the price of an event on the old discount system, so an SGA-funded one pays only for its
  one-offs.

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

Crew chief calls and GBM slides
-------------------------------
.. automodule:: events.calls
    :members:

.. automodule:: events.decks
    :members:

.. automodule:: events.slides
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

.. automodule:: events.views.calls
    :members:
    :undoc-members:

.. automodule:: events.views.decks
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

Terms
-----
.. automodule:: events.terms
    :members:

Office hours
------------
.. automodule:: events.office_hours
    :members:

Calendars
---------
.. automodule:: events.cal
    :members:
