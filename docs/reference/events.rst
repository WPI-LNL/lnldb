Events
======

Events are what LNL is asked to do, and everything recorded about doing it: the request, the services and their
price, the crew chiefs and crew, hours and check-in, crew chief reports, files, and the client's survey. Most of
the site points at an event, and finance bills from it. Before changing the event models, read
``docs/plans/events-overhaul-dependencies.md``: finance's money records depend on them.

Words used here
---------------

- **Event**: a booking. In code, a ``BaseEvent`` row.
- **Client**: who the event is for. In code and URLs, an ``Organization`` (or org).
- **Service**: something LNL charges for, at a level. Services belong to a **category** (Lighting, Sound, Projection,
  Rigging, Power, Misc). Categories are edited in the admin and can be called anything: what code needs to know about one is
  its ``purpose`` (``Category.Purpose``), which the old discount, a 2012 event's extras, and search on old
  events read. Migration 0104 filled it in from the names code used to look for. Several categories may have one purpose, so one can be split
  without changing what an old event came to. The last with a purpose keeps it, and one with a purpose can't be deleted.
- **Extra**: an add-on to a service, such as a mirror ball, charged per item.
- **One-off**: a charge or credit typed in for one event (``EventArbitrary``).
- **Sub-rental**: gear hired from outside and passed on to the client (the ``Rental`` model, ``flow.rentals``). Called
  sub-rentals on every page, quote and bill, so that "rental" means LNL's own gear going out; the model and its URLs
  keep the old name.
- **Gear rented out**: LNL's own gear lent to another organization for a price, on an event whose kind is priced item
  by item (``EventKind.priced_by_gear``). It is charged from the priced lines of the pull list.
- **Crew row**: one person in one department of an event's crew (``Position``): a crew chief or assigned crew, with their
  role, or nobody yet while the row is **wanted**.
- **Crew chief** (CC): someone in charge of an event, a crew row whose tier is chief. The **lead** of a department is a
  crew chief marked as in charge of it, which is only a label.
- **Assigned crew**: someone expected to show up who isn't a chief, such as the LD or an A2.
- **Role**: a job such as LD or A1, typed as free text on a crew row.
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
``isinstance(event, Event2019)``: pricing, the Workday fields, check-in, sub-rentals, quotes, the survey. Everything that points at an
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

**Every change goes through** ``events.workflow.move``, which checks the move exists and writes a ``StatusChange`` (who,
when, from, to, why). Each move has its own permission; ``workflow.MOVES`` is the table. ``events/views/steps.py`` has
the pages, and ``steps.buttons`` decides what the event page offers: the likely next step as a button, and the unusual
ones (Reopen, Cancel, going back a step) under *More*, with 25Live, the picture for calls and slides,
attaching it to a film showing or making one from it, and Duplicate. Someone *More*
would hold nothing for is not shown it (``_more_links`` in ``views.event_page`` and ``steps.buttons``). Warnings (no payer and no client, a missing report,
an event that isn't over, a bill that isn't paid) never stop a move. Some ask for a reason. An empty payer means the
first client pays, so confirming one with no payer asks for a reason only when it has no client either; with several
clients it says which one will be billed, without asking. The log keeps the reason and what the person was warned about
(``workflow.logged``).

``event.approved``, ``reviewed``, ``closed`` and ``cancelled`` answer from the status and can't be set. A query asks
about ``state``; ``events/states.py`` has the filters worth sharing (``UNDER_WAY``, ``WENT_AHEAD``, ``NOT_OFF``,
``LOCKED``). Who did something and when comes from the log: ``event.confirmed_change``, ``reviewed_change``,
``closed_change`` and ``called_off_change`` (who canceled or declined it, never who undid the review of a canceled
event's costs). Events from before statuses have their old dates and people there; where
nothing recorded the day, ``StatusChange.known`` is false.

**Who is told** is a list, ``events/notices.py``: for each change, who hears and what they are told. ``move`` hands it
every change, and the messages go once the change is saved, so one that fails never undoes it. The VP's list hears of a
confirmation and of a cancellation; the crew, and anyone signed up, hear when it is canceled,
declined or back on; and each crew chief who picked *Status* in their preferences hears of every other change, as with any edit, but
not of the review of a canceled event's costs being undone. The
client is never told by the site. The crew and those following hear by email, Slack or both, as they prefer. A test
tells nobody, and neither does making many events at once.

Nobody is emailed as each event ends or is reviewed. Instead the VP's list gets a weekly email of the events that are
over and still waiting for billing review (``events.jobs.to_review``, Mondays at 8 AM), and the Treasurer's weekly
digest lists what is ready to bill (``finance.billing.digest``).

``events/tell.py`` does the sending, for these and for everything else the crew are told. ``tell`` and ``tell_exec``
wait until the change is saved and log a message that fails. Scheduled jobs use ``tell_now``, ``tell_exec_now`` and
``tell_hp_now`` (the Head Projectionist's list), because a job should know when it couldn't send. ``tell_president`` is
``tell_exec`` for the President's list, which hears of missing key rings. ``tell_always`` is
``tell`` for what isn't a crew notice, such as card access: someone who asked for neither email nor Slack still gets the
email.

An event's life
---------------

1. **Requested.** An officer makes it with *Add event* (``events.views.mkedrm.eventnew``), as Requested, or Expected if
   the client hasn't asked yet. ``events/making.py`` has what every new event starts with, however it is made: the default
   price list, and the LNL contact and payer its program or kind names when nobody chose one. On the form, choosing
   a program fills its two in at once (``static/js/event-form.js``, from ``mkedrm._programs``). It is made without
   services: saving goes on to the services page, after asking about the requester's clients if that is needed
   (``mkedrm.add_to_clients``, with ``?then=services``).
2. **Accepted**, **confirmed** or **declined.** Only officers and the people tied to it see it until it is confirmed
   (``steps.approval``), which shows it to whoever its kind says (see "Who can see an event") unless the officer keeps
   it hidden. Confirming can change the times and clients and lists the services, with a link to their own page. It
   warns about the client's unpaid bills (each event by its latest bill, so a correction still owed counts) and
   delinquent clients, and emails the VP list. It never adds the contact to the client; if the client changed, it asks
   afterwards. The client is never emailed about a decline or a cancellation; a person tells them (``events/notices.py``).
3. **Crewed.** Crew rows are filled, members sign up, and crew check in and out on the day. See "Crew" below.
4. **Reported.** Each crew chief writes a report. See "Reports" below.
5. **Happened.** A scheduled job sets this once the end has passed, and the end of its last occurrence (``events/jobs.py``).
6. **Reviewed for billing** (``steps.review``): the clients and client to bill are confirmed. Someone still checked in
   only warns: they can still check out, and are asked once check-in closes. An event that comes to $0 gets *No bill
   needed* here.
7. **Billed and paid.** Finance takes over: the Billing page, bills, multi-bills, the client's Workday form
   (``flow.WorkdayEntry``) and payments. See :doc:`finance`.
8. **Closed**, by the Treasurer from the Billing page, or by the scheduled job when there is nothing to bill. Closing it
   from its own page instead warns when its money isn't settled (``finance.billing.money_left``) and asks why.

**Canceled** can happen any time before it has happened. Officers cancel events (``events.cancel_event``, site-wide), and
a client who wants theirs called off asks LNL. The VP's list, the crew and anyone signed up are told, and the crew again
if it is reopened. The start of a confirmed event that has started stays as it is for the client, too
(``forms.may_move``).

**Moving an event** to another day, on Edit or at Confirm, takes its occurrences, its crew's call times and the times stagehands
gave with it (``events/moving.py``). They move by the same number of days and keep their time of day, whatever they were,
so moving it back puts everything where it was. A new hour on the same day moves none of them, and *Setup complete by* is
a box on both pages, so what is typed there stands. The next page says what moved, each a link for whoever may change it,
and says so when an event marked *Happened* is now to come. Its crew hear once a save that it moved, day or hour: everyone
in a position or signed up, as each one's preferences say, except whoever moved it and a chief who gets the message about
the edit, which then says the same. Nobody is told about a test, an event that is off, or one that was and stays in the
past, and someone who signed up before the event was hidden from them isn't told either.

**A day that looks wrong is asked about.** More than two years ahead or more than a year back is probably a slip in the
year, so Add, Edit, Confirm and Duplicate say so at the box and save nothing. Sending the same days again goes through
(``forms.ask_about_far_days``). An event whose day nobody changed is never asked about.

**Two people on one page.** Edit, Confirm, Review, Services and a report that is already in carry a mark of what each box
held when the page was opened (``data/since_opened.py``, which the other apps' forms use too). On Edit and Services a box
this person didn't touch keeps what someone else saved in it, without a word, and the save comes back unsaved only when
both changed the same box. Confirm, Review and a report come back over any change, since what is agreed to there is the
whole page. The page that comes back says what each changed box is now, keeps what this person typed, and goes through when
it is saved again. A page sent without marks saves as it is, and so does what the same page saved itself, for someone who
goes Back to it to mend a word.

**Not ours, keep on calendar** is for an event that still happens without LNL. It becomes a Placeholder on the same row,
keeps its status, shows on the members' calendar, and drops out of the crew and billing lists and the ones waiting for
an answer. A new event made as a Placeholder shows there at once too, since nobody confirms what LNL isn't doing. Giving
one its old kind back hides it again until it is confirmed (``BaseEvent.follow_kind``).

*Never settled*, in the event list, is the clean-up list: expected, requested and accepted events whose date passed without being
confirmed or turned down, but not the *Not ours* ones. *Gear still
out* lists the rentals of LNL's gear with a line ticked Out and not Back.

``BaseEvent.status`` is the word pages and calendars show: the status, and once the event is reviewed, where its bill is
(To be billed, Awaiting payment, Paid, No bill needed). It reads the event's bills, multi-bills and *No bill needed*
record, so a list that shows it fetches them with the events through ``events.models.with_bills``, or each reviewed
event costs up to five queries. A list that shows services or crew chiefs passes its page of events through
``events.models.with_2012`` too, because a 2012 event keeps those on itself. *Paid* goes by the
latest bill, as finance's pages do (:func:`~finance.calculators.latest_bill`): an event whose first bill was paid and
which was then billed again is Awaiting payment until the new bill is paid. ``events.progress.next_step`` says
what happens next as a sentence for the top of the event page. ``events.progress.tab_flags`` puts the same thing on the
tab it concerns: crew chiefs still needed on Crew before the event, reports still due on Reports after it. Both, and the
*Upcoming* and *Waiting for billing review* lists, take an event to end with its last occurrence, such as a strike, as the job
that marks events Happened does.

The event's client reads sentences of their own, at every status: ``progress.clients_next_step`` until the review, and
then ``views/event_page._clients_step``, with a button to the Workday form for whoever it is open to. Their page also leaves out
what officers and crew still have to do: the marks on the Crew and Reports tabs, a price that needs fixing, a quote to make
again. On a rental, *N not back* stays, since they are who has the gear. A crew chief of the event who is also one of its
client's people reads what crew do until the review, and the client's sentences after it. Officers, and anyone else who sees every event's
billing, never read them, even on an event they entered. The link in the bill email stops working once a worktag is in, and then says so.

A canceled event whose costs are billed (``costs_billed``) has the status of its bill, so lists put *Canceled* before it
(``status_marks.off_mark``) and ``next_step`` starts with it. *Upcoming* leaves out every event that was called off: they are on the *Canceled and declined* list.

Crew
----

``events/crew.py`` has the rules, ``views/crew.py`` the pages.

**The crew.** Three tiers, decided in ``docs/plans/crew.md``:

- A **crew chief** is in charge. Every chief owes a report and has a chief's rights on the whole event (the table under
  "Who can do what"), lead or not. A chief is usually an active member, alumni or an officer (``crew.may_be_chief``, the
  same groups the old crew chief picker offered). Anyone else is stopped once with a warning, and the page then offers
  *Save anyway* (``CrewFormSet.ANYWAY``).
- **Assigned crew** are expected to show up for a job. They see the event and keep its pull list, nothing else.
- **Stagehands** have no row. They sign up (``CrewSignup``), saying which occurrences they're coming to, or just turn up.
  Signing up opens as soon as they can see the event, before it is confirmed, and closes once it is over or called off
  (``crew.can_sign_up``), on a kind that allows check-in (``EventKind.checkin_allowed``). It replaces reacting to the call for crew in Slack's #work-announcements.
  A public event takes anyone who can sign in. Someone who can't open its page goes back to My calls.
- A stagehand also says how long they can stay: the whole time, late, leaving early, or both. They pick a time of day,
  and ``crew.on_the_day`` puts it on whichever day of the occurrences they ticked, or of the event, is nearest them, so 12:30 AM on a show that runs
  past midnight is the next morning. A time outside those, or the event, warns after saving, and is kept. The times show on the
  Crew tab ("from 7:00 PM", "until 9:30 PM") and in My calls. They are only a plan: hours come
  from checking in and out, and nobody is told when they change. Assigned crew have no such times, since they are
  there the whole time.

Each chief or assigned crew member has one crew row per department (``Position``): its tier, the person or nobody while
wanted, its role, its one department (a single ``PositionArea``), whether they lead it, an optional call time and the
occurrences it is called for. Someone in two departments has two rows; the same person twice in one department is
refused by the form, since the department is in a table of its own and the database can't. The *Edit crew* page lists
the departments the event books first, under "Booked on this event", and every other under "Other departments", since
crew are often picked before the services are settled; a group, or an event that books nothing, gets one plain list. The
role is free text, with no list of suggestions behind it, and every row picks its department itself. Nothing checks a role
against trainings. Code reads the tier and the department, never a role.

- Officers and any of the event's chiefs change the whole crew (``events.assign_positions``), on the *Edit crew* page.
- A chief can be ticked as the **lead** of their row's department. It is only a label, shown on the Crew tab, the
  event list and the meeting page, to say who is in charge of that department. There is no limit, but
  saving warns when a department has two leads (``crew.double_leads``).
- A new row starts as a crew chief.
- *Needs a chief* (``crew.chief_gaps``, ``lists.needs_chief``) means the event has no chief, books a department no chief
  covers, or has a chief row still wanted. A chief whose account is deactivated stays on the crew and doesn't count
  (``crew.coming_chiefs``), so the event needs one again. The event page, the list and the daily email all use it.
- The crew of a group is copied to each of its events. A later change to the group's person follows to the events that
  still had the old one and aren't closed, canceled or declined. Someone already in that department of an event's own crew keeps their own row there.
- Being put on an event's crew sends chiefs and assigned crew alike an email, a Slack message, or both, as their preferences say (``events/signals.py``). The email says the calendar invite comes on its own. A place on a group's crew is one
  short message, which says the same; the job then sends an entry for each of the group's events, from the copies of
  the row on them. A second row for the same person (another department) sends nothing more.
- The calendar entries say when they are needed, not the event's whole window (``events/invites.py``,
  ``docs/plans/crew-invites.md``): the parts they are tied to, or else the event and all its parts; pieces closer than
  a few hours are one entry; an event of many hours with no part inside it (a rental) is an all-day entry on its first and last
  days, shown as free; a call time moves the start, and without one nothing earlier is guessed, and crew who aren't
  chiefs are told to ask their crew chief when to arrive. Times not known yet make all-day entries, and a piece with no
  end gets an hour.
- The ``send-crew-invites`` job sends them, every 15 minutes, one email for each entry from the no-reply address, and
  keeps them right (``invites.send``, ``CrewInvite``): an entry that changed is sent again as an update (the same
  ``UID``, the next ``SEQUENCE``), and one nobody should have any more is canceled (``METHOD:CANCEL``): the event was
  called off or is no longer confirmed, the person left the crew, unticked *Events I'm on the crew of* or was
  deactivated, or the part went. Only confirmed events that need crew and aren't tests, and only entries that haven't
  ended. People who take Slack only still get them. Its first run ever records what everyone has and sends nothing.
  Meeting invites use the same organizer, ``SEQUENCE`` and cancellations (``cal.generate_ics``), as a test send to
  WPI's Outlook showed it needs.
- *Add to my calendar*, a button on the event page for anyone who can see it (``views.crew.follow``,
  ``CalendarFollow``), and a box on a stagehand's sign-up, ticked at first and left out for someone signing up to a
  public event they can't open, ask the same job for the event in their
  calendar: the event and its parts shown on calendars, not crew-only ones, kept right the same way, from the time it
  is confirmed. *Remove from my calendar*, leaving the sign-up, or no longer being able to see the event cancels it.
  Crew whose invites are on see *In your calendar* in its place: their crew entries already have it, and take the
  place of a follow while they are on the crew. Crew whose invites are off see *Your invites are off. Turn them on in
  Preferences.* instead. Nobody is offered it once the event is over or called off, where it would send nothing;
  someone already following can still remove it (``event_page._in_calendar``).

``event.chiefs`` is the event's crew chiefs, and ``crew.chiefs_of(user)`` what someone is chief of. Old crew chiefs were
moved over by events migration 0056 as chiefs of the category their note named, not ticked as lead. Migration 0061 split
every row covering several departments into one row per department, with the role names of that department as its text;
the first department keeps the row's hours, check-ins and interest. Migration 0063 dropped the crew row's note and
override reason and the suggested role's training. Migrations 0064 and 0065 renamed the named crew tier to assigned
crew, stored as ``assigned``.

**Who came** (``crew.turnout``) is on the Crew tab: every chief, assigned crew member and stagehand who signed up, and
anyone who walked up and checked in, each with whether they are here, came (and their hours), or didn't check in once
check-in has closed. It is worked out from the check-ins and hours, never stored, and nobody marks a no-show.

**Crew wanted** (``events/interest.py``, at ``/db/events/crew-wanted/``, the tab once called Open positions, with no redirect from its old address) shows the crew chief calls out now at the
top (``calls.current``: published and open ones, with for exec drafts and closed calls with an event still to come,
and the number of answers; members see whether they answered), with *All calls*, for exec and AVPs, and *Add call*, for exec, in the tab
row. Below them it lists only what someone posted (``docs/plans/crew-posting.md``): the crew rows with nobody in
them on confirmed events, until the last part of the event is over. An event missing a chief isn't listed until
someone posts the chief's row. Gaps are posted from where they are found: the *Needs a chief* list's *Crew wanted*
column, Home's *Needs a chief in the next three weeks* and *Missing a chief this week*, and the Head Projectionist's
*Projectionists needed*. Each gap says *Not posted*, with a *Post Sound CC* button (the department's name and CC) for each department still
without a chief row, or *Posted* with how many are interested, or the call it is in (``interest.mark_postings``), only to
whoever may assign the event's crew. *Posted* links to Crew wanted only for someone who can open it
(``events.view_events``). *Post* (``events:post-chief``, ``events.assign_positions`` on the event) makes the wanted chief row
(``interest.missing_chief``) if ``interest.may_post`` allows it, and goes back to the page. The daily
*missing a crew chief* email says *not posted on Crew wanted* beside a gap nobody posted. From the event's Crew tab,
whoever may assign its crew (officers and its own crew chiefs) can *Post a position* (``events:post-position``,
``forms.PostPositionForm``): *Crew chief* or *Crew*, a department, a role, a call time and how many, made as that many
rows with nobody in them, for a confirmed event still to come. *Post for stagehands* (``events:post-stagehands``),
also only for a confirmed event (one posted already can be taken down), ticks ``BaseEvent.wants_stagehands``, with ``stagehands_wanted`` for how many if given. Posting for stagehands is
never needed, since anyone can sign up on any event (``crew.can_sign_up``); it only lists the event under
*Stagehands wanted* at the bottom of Crew wanted (``interest.stagehands_wanted``), with how many signed up and the
*I'm coming* button, until the event is over or that many have signed up (deactivated accounts don't count), and only
while its kind takes sign-ups. Duplicate copies the post only when it
copies the crew. Only kinds that need crew count, and
only events the reader can see. The partition switch picks Event Production, Projection or both, remembered as the
event list remembers it. An event in a published or open crew chief call (below) offers *Crew chief* as a link to the
call instead of its posted chief rows, and asking for one sends them there. The link says *Answer the call* only
while it is open and to someone who may answer, and *Opens soon:* and the call's title before it opens. That goes for the departments the call's card has something to tick for;
any other is still posted and asked for here (``interest.to_post``). Once the call closes, they are asked for here again
(``interest.calls_for``). Exec still finds who was interested in a chief's row before the call, by the link (*1 interested before the call*), and
can give it to them. A deactivated person's asking doesn't count. Members ask with a note, and see only their own asking. People
with ``events.see_crew_interest`` (exec and AVPs), and on their own event whoever may assign its crew (its crew chiefs,
through ``events.assign_positions`` on the event; ``interest.sees_interest``), see who is interested, how often each has
done the job, what else they are on that week and their valid trainings, and give it to one of them, which takes
``events.assign_positions`` on the event. A chief sees and picks for their own events only. Someone who
isn't usually a crew chief is marked, and giving them a chief's row takes ticking *Assign them anyway*. An associate
member can't be given one at all (``crew.refused_chief``), on Crew wanted or the crew form.
Someone already in the same department of the event's
crew keeps their row, which becomes a chief's if the wanted row is one, and takes its role if theirs has none and its lead tick; someone in
another department gets it as a second row. Either way they are told. Filling a row, from here or anywhere else, closes
the asking.

Every morning a scheduled job (``jobs.no_lead``) emails the confirmed events in the next week (*Event rules*) that need a chief, saying
which departments ("no Sound chief"): films to the Head Projectionist's list, the rest to the VP list. An event is
listed each day until it has the chiefs it needs.

**Crew chief calls** (``events/calls.py``, ``docs/plans/cc-interest.md``) are how the VP asks who wants to be crew chief
for a term's events, part of a term, or one event, in place of a form made fresh each time. Exec
(``events.make_crew_calls``, the Officer group) makes a call, puts in Event Production's events still to come that need
crew (films are left out, and an event in a group goes in as its group), and edits each card: what members tick (a
department, with a role to split it, such as Sound with FOH and Monitors, and a pitch), the services it shows, the
picture and its own questions. A card lists the event's parts shown on the calendar, such as a rehearsal, or a group's
events, with their times. The call's introduction is Markdown, and like all Markdown on the site it shows a picture only
from this site. The standard questions are kept in the admin (*Crew chief call questions*, seeded by migration 0098,
edited by officers and the AVP since 0114): each is asked about each event (``per_event``, migration 0100), and copied
onto every card put in a call, or asked once, and copied into each new call. Changing them never changes a call already
made. A call moves from draft to published, open and closed (``calls.MOVES``); an open call past its closing time counts
as closed, and reopening it clears that time. Only a draft can be deleted. A card warns exec when members can't see its
event yet (it stays off their view of the call), when it isn't confirmed or is called off, and when it has nothing to
tick. Removing a department or a question that members answered says how many did and takes a second click, since their
answers go with it. The call's, a card's, its lines' and a slide's boxes keep what someone else saved while the page was
open (``data.since_opened.LineSinceOpened``). The picture is the event's or the group's (``Event2019.picture``, ``EventGroup.picture``; migration 0103 moved the
cards' pictures there), set from the card or from the event's or the group's *More* menu by whoever makes calls or
decks, copied by Duplicate, and kept as a private file under ``eventuploads/pictures/``, shrunk to fit 1600x1600 and
saved as WebP (``data.images.PrivatePictureField``). The site sends nothing about a call.

Members (``events.view_events``) find published and open calls in the same list and read them; a card whose event, or
all of whose group's events, they can't see is left off. A group's card says only what members can see of the group: its
times, clients and events leave the others out, and so do the departments and services only the others book
(``calls.shown``). Its card warns exec of that. A group's picture opens for whoever can open the group. While a call is open, those who may be a crew chief
(``crew.may_be_chief``) answer it (``CallAnswer``): a reply to each question (``CallReply``; ticked boxes one per line)
and, for each card, what they ticked (``OptionAnswer``, none for a card left unticked). A card's questions stay folded
until something on it is ticked, and a card with nothing to tick asks nothing. Its required questions are required only
of someone who ticks something on it. A card lists each department's services under its tick box (once, under the first,
for a split department), and those of a department with nothing to tick above them. They change their answer until the
call closes, and a card added since is marked *Added since you answered*. An answer sent just after it closed isn't
kept, and the page shows what they typed, to copy. A tick on a department left off since they answered stays. Home shows each open call someone may answer
and hasn't (``calls.waiting``). Exec opens the same page from *As members see it*.

Exec and AVPs (``events.see_crew_interest``) read the answers from the call's *Answers* page: for each card and each
thing to tick, who ticked it, how many things each ticked in the whole call and their replies to that card's questions,
with what helps to choose, as on Crew wanted (``calls.helps_to_choose``): how many times each was crew chief of that
department on an event now over, their valid trainings, and what else they are on or coming to that week; then each
person's whole answer. Someone who can't see every event (no ``view_hidden_event``) finds there, on the call's own
page and a deck's, only the cards and slides members see, opens or changes only those, sets the picture only of an
event they can see or a group whose events they all can, and can add only events they can see and groups whose events
they all can (``calls.sees_all``, ``calls.theirs``). A card whose events were all called off takes no new ticks. *All calls* shows AVPs the closed calls too, with a link to their answers. Home's *Crew wanted*
section, in the Vice President's block, counts the answers to each open call above its rows. *Make crew chief*
(``calls.give``, which takes ``events.assign_positions``, on the event for an event) makes one of those who ticked it
crew chief of that department with its role: it fills the wanted chief row with that role, or with none, if there is one, and someone
already in the department keeps their row, made chief (``interest.assign``). On a group it goes on the group's crew,
which copies to each of its events, so it takes seeing them all. A deactivated person's answer is kept but not shown or counted. Someone who can't be a crew chief is refused, and an event that isn't confirmed
warns. Nobody is told unless *Tell them now* is ticked, which sends the usual crew notice,
also to someone already on the crew; exec tells people.

**GBM slides** (``events/decks.py``, ``docs/plans/gbm-slides.md``) are decks for each general body meeting, under
Events, *Slides*. Exec (``events.make_slide_decks``, the Officer group) makes a deck, its title starting as the next
GBM's date (a meeting of the type ticked *The GBM* in the admin, meetings 0015), adds events still to come that need crew, single events of a group or the group,
and orders them: each goes in by date among the slides there, then the up and down buttons move it. *Make slides* on a
call starts a deck with the call's events that members see. A deck keeps only which events, their order, the VP's line on each and the
overrides (``DeckSlide``); everything else is read from the event every time a slide is drawn (``decks.slide``): the
name, when, where and for whom, *Not confirmed yet*, the event's calendar parts or the group's events when *List its
parts* is ticked, and each department it books or has a crew chief in, under one heading in yellow: its services
(without the department's name again: *Level 2*, not *Lighting Level 2*), then a line per chief row with the chief's
name or *Crew chief wanted* (also when the chief's account is deactivated), and the role after it when there is one (a split department has one row per role). A line
still wanting a chief takes the pitch of the event's newest card in a call that was published. A chief is named by first
and last name, never a nickname. Overrides replace the name, when, where, a department's chief line or the picture, or
hide the picture, the pitches, the services or a department, until cleared. A canceled event's slide says *Canceled*.
A group's slide leaves out the events members can't see yet, for exec too, since exec shows the deck at the meeting.
The deck page warns exec of an event called off, over, hidden from members (or part of a group that is), deleted, or in the deck both alone and as
its group, and of a slide that doesn't fit even at the smallest type (``slides.fits``).

Since the slides are pasted into PowerPoint, each download notes what its slides said (``DeckSlide.downloaded``, a
``decks.fingerprint``), and the deck page tags each slide members see that has changed since, or was added since, with
*Download changed slides only* getting just those. The files are numbered as on the deck page, so one left off for
members leaves a gap. Each override also notes what
the event said under it when it was written (``override_basis``, from ``decks.plain``); when the event changes under it,
the deck page says so (``decks.hidden_changes``), until the override is rewritten, cleared, or kept with *Keep my
overrides as they are*.

Slides (``events/slides.py``) are 1920 by 1080 pictures drawn with Pillow in the Helvetica Neue kept in ``static/fonts``
(Pillow's own font has no accents or dashes); a slide too full for its normal sizes is drawn with smaller type, step by
step, down to 60%, and only then stops at the bottom. The deck page shows them one under another and full screen one to
a screen. Exec downloads a zip of numbered PNGs to paste into the meeting's PowerPoint. On a page a slide with a picture
is a JPEG, a third of the size. A browser asks for each slide again every time, so who may see it is checked every time,
and is sent it only when what it says has changed; the server keeps the ones it drew for an hour, by what they say
(``decks.fingerprint``). A page of cards or slides reads its events all at once (``calls.load``, ``decks.load``).
Members see a deck once it is shared, without the slides of events they can't see.

**Where someone is expected** is worked out once, in ``crew.calls_of``: their crew rows and what they signed up for,
from their call time, their occurrences, or the event's first, until the last of theirs is over (the event's
last, when they are called for all of it) or when they said they leave. *My calls* shows it.

**Checking in** is on the event, for anyone who can sign in and see it, member or not. It opens at the earliest start
among the event and its occurrences, and closes five hours (*Event rules*) after the latest end (``events/checkin.py``); outside that,
``crew.check_in`` refuses. Plan setup as an occurrence named "Setup", so setup crew can check in to it. A person has one
open check-in at a time, and checking in makes no hours.

**Checking out** asks when they came and left, then how the hours split between the event's categories and General.
Those are what is booked, the departments its crew cover, and Projection at a film (``crew.categories_on``); typed hours
offer the same. It writes one ``Hours`` row per person, event and category. Someone who covers one department finds it
filled in. More than a day (``crew.LONG_STAY``) at one event needs a tick to say it is right. Bulk check-in takes a WPI ID,
shown as typed, or a name from the people picker when there is no scanner (``BulkCheckinForm``); either way the first
checks in and the next out. A check-in at the door can't ask, so it files to that category, or to General, and more than a day files nothing: the person is asked, as
below. The times from the first step are forgotten after half an hour, so a check-out someone walked away from starts
again. A start before check-in opened moves up to it, and the next step says so and names the part it opened with
(``checkin.opened_by``); work that was over by then is refused, and a crew chief adds those hours. A time in the future,
or leaving before coming, is refused at its own box, the second suggesting the next day when it is under a day early
(past midnight). Leaving after check-in closed is allowed, since someone may check out days later, with a warning to
check the time. With nothing open, *Check in* says which event opens next in the coming week, and when
(``crew.coming_to_check_in``). The event's Crew tab has the same bar as Home: *Check in* while this person can check in
to it now and isn't checked in anywhere, opening the check-in page with it picked (``?event=``), and *Check out* while
they're checked in to it (``event_page._my_check_in``). So that crew can check in at setup, the Schedule tab reminds whoever may edit the times of
an event to come that needs crew and has no part before its start, and saving crew whose call time is before check-in
opens warns to add a Setup (``crew.called_early``). Afterwards a person can share their hours out again (``crew.share_out``), but the total is
for a chief or an officer to correct.

**Forgetting to check out** stops nothing. Once check-in closes, a scheduled job closes the check-in and asks the
person, the way they hear about being on a crew, when they left (``crew.leave_unanswered``). If the email can't be sent
and they don't hear by Slack too, the next run tries again. They can answer, and so can the event's chiefs, who see the
list on the Crew tab. Hours typed by a chief say who typed them, and count the same.

Reports
-------

``events/reports.py`` has the rules, ``views/reports.py`` the pages.

Each crew chief on an event whose kind asks for reports owes one of their own, however many departments they led. A chief
who was put on a whole group, and is still chief there, owes one for the group instead, also if they are down for another
department of one of its events, due once its last event is over. ``reports.duties`` works out who owes
what, for Home, a person's profile, the reminders and the Hall of Shame; ``BaseEvent.crew_needing_reports`` is the same
for one event. A group's report is read only by its author and those who can see every event in the group, on the
group's page and on each event's (``reports.readable``), since it can be about any of them.

Every report is written and changed on one page (``cc_report.html``, ``forms.ReportForm``), an event's or a whole
group's. Your own report saves itself as a draft while you write it (``static/js/report_autosave.js``). Only its author
sees a draft (in the admin a superuser does too), and it counts as missing. Once it is handed in, and for a report in someone else's name, typing is not
saved as it goes, since that would change what officers read: a copy stays in the browser, and the next visit offers to
put it back unless the report already says the same. Typing never writes over a copy that is still on offer. The line
beside the buttons always says which of the two it is. The box is ``forms.ReportEditor``: the site's markdown editor,
taller and with a placeholder, and its Preview button is labeled. Where reports are read, each is headed with its author
and what they were crew chief of on the event (``CCReport.departments``). The suggestions above it are ``ReportPrompt``
rows, edited in the admin (seeded by migration 0083, which lets officers edit them). A report can be written or changed
at any time, on a closed event too, and only an open event's reports can be deleted. Handing one in, changing it and
deleting it are in the event's history (for a group's, in that of each of its events), by whose it is and never what it
says. A draft isn't.

Officers with ``events.add_event_report`` can write reports without being a crew chief, for themselves or for someone
else, such as one sent by email. Their page asks whose report it is, starting on them. Naming someone else stops the
draft (a draft is only ever its author's): the page saves only when asked, and what was drafted moves to that person,
replacing any unfinished draft of theirs. Nobody gets two reports on one event. Whose a report is is said only when it is
made: a report already handed in keeps its author. Anyone can change a report in their own name, and
``events.change_ccreport`` lets an officer change anyone's.

The event page's Reports tab has one button: ``Write report`` for a chief whose report on it isn't in, else
``Add report`` for officers. Add report is the officer's own page until their report is in, then a new report in someone
else's name. Each report has one Edit beside it.

Anyone who was on the crew can leave a note for next time. It is never owed.

A scheduled job reminds whoever owes a report, or whose event has no hours, the day after the event and then weekly for
three weeks (*Event rules*; ``jobs.report_reminders``, sent by ``events/reminders.py``), by email, Slack or both as their preferences say. Officers can send one by hand. The page then says how many went, and how many could not be sent, so one chief who can't be reached doesn't stop the rest. Someone who chose Slack alone and isn't on Slack is emailed instead, as for any other message. A reminder that can't go at all (no email address, and not on Slack) counts as not sent (``reminders.Unreachable``): the page says so, and the job leaves it out of its count, goes on, and tries again on its next run.

The **Hall of Shame** (``accounts.views.shame``) lists active members by how many of their reports are missing, the most first, and then by
the share. It counts events that are over, leaves out canceled ones, and counts a group once.

When, where and who
-------------------

**Times.** Every event has a date. While *Time not known yet* is ticked (``time_unknown``), the stored start and end are
the whole day, so the date and times can't disagree and every filter by date still finds the event. Pages say "time
TBD" (``BaseEvent.datetime_nice``), and so do emails and bills; calendars and feeds show it all day, and the
website's API says ``time_unknown``.
*Setup complete by* is optional, for when a client gives a real deadline. LNL's own setup is an occurrence.

**Places.** ``BaseEvent.location`` is always where the event is now. Its other places (``EventLocation``: rain,
alternate, load-in, storage) are edited from the Schedule tab, and what a place can be is ``LocationRole``, edited in
the admin, where the last role with the main or rain purpose can't lose it or be deleted. *Call the rain plan*
(``events/places.py``) moves the event to its rain place, logs it, and tells the crew and the VP's list but not the client.
Officers (``events.call_rain_plan``) and the event's LNL contact can, while the event is still to come (``states.TO_COME``). Old made-up locations named like "Quad (RAIN LOCATION:
Alden)" stay as they are until someone runs ``manage.py convert_rain_locations``. A place taken off the forms
(``Location.show_in_wo_form``) stays on what is already there, whose form still offers it (``forms.keep_place``).

**Times.** An event, one of its occurrences or an office hours slot can't end before it starts (``forms.check_order``, checked
when a time is changed). On the night the clocks go back, a time in the hour that comes twice is read as the first of the
two (``data.forms.SplitDateTimeField``).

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
       always has; confirming a billable event with none warns when it has no client either, or several

Changing an event's requester or clients asks, when the requester isn't a member of one whose people you may edit,
whether to add them, with an unticked box for each such client (``mkedrm.add_to_clients``). Nobody is ever added without it.

**LNL contact** (``lnl_contact``) is the person responsible for the event overall. A new event gets its program's, or else whoever holds the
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
  their setup and strike as Internal events inside it. It has exactly one payer (none when it is LNL's own) and no charges of its own; a shared cost
  goes on one of its events.
  Two people can have a program's or a group's form open: a save stops only over a box both changed
  (``data.since_opened.LineSinceOpened``).
- An **Event** is what is quoted, staffed, checked in to and reported on.
- An **Occurrence** is a part of an event (setup, sound check, strike) with its own time, and its own place if it is
  elsewhere.

Where a group is named away from its program, it is *Program: Group* (``EventGroup.full_name``): the line under an
event's title, the Group box on Edit, a group's row on Home and under *Reports to write* and *Events chiefed* on a
profile, and the way back from a group's report. Its own page, its program's page, its documents and emails, the admin
and search say only its name.

Programs and groups are tables of their own, so nothing that lists events ever meets one. What a group's events share is
copied onto them (``events/groups.py``): an event's payer and program always match its group's (``BaseEvent.save``), and
its place is filled in when it joins, unless it was given one on purpose. An event that is closed, canceled or declined
keeps the payer it had when the group's changes, and takes the group's when it is reopened after being called off
(``groups.share_payment``). When a group moves, an event at its rain place goes back to the group's new place once the
plan is called off. When a group's crew chief changes, so do the copies on its events that aren't closed or called off (an event that has left the group keeps its own; one
reopened keeps what it had, and its Crew tab and Reopen warn that its crew differs from the group's, ``crew.out_of_step``).
A copied row given another person or tier on the event's *Edit crew* is the event's own from then on, and the group's
changes leave it be; where the new one is in that department
already, the old one's row goes. Neither level has a status; their pages say where their events stand. A page shows only
the events its reader can see. It opens for whoever can see one of them, or has ``events.edit_event_groups``. It is in
tabs drawn like an event page's, one partial each (``partials/_group_tab_*.html``): *Detail* (what the events share and
the events), *Schedule* (every event's parts, or the event itself, by day: ``groups.schedule``), *Crew* (the crew for
every event), *Billing* (quotes, estimates, bills and costs from finance), *Reports*, *Resources* (the group's own files and
pull list, then its events' files and pull lists, read only, each naming its event: ``groups.resources``) and *History* (the group's saved changes and its
events' status changes, newest first, with officers' notes only for ``events.event_view_sensitive``:
``groups.history``). Crew, Billing and Reports are left out for a reader with nothing there
(``docs/plans/group-tabs.md``).

A group keeps **its own files and pull list**, for all its events, such as the stage plot of a weekend's shows and the
gear its shared rig needs: ``EventAttachment`` and ``PullItem`` rows with ``group`` set instead of ``event`` (a check
keeps exactly one). Files are added by whoever may change any event's files or a crew chief on the group's crew
(``groups.edits_files``), stored under ``eventuploads/groups/<id>/``, and sent by ``events:group-attachment`` to whoever
can open the group's page. The pull list is kept and ticked off by the group's crew and whoever may change crew or
charges (``groups.keeps_pull_list``), with the event's pull list views at the group's addresses. Its lines are never
priced, and nothing that reads an event's gear or price counts them. Both show on each of its events' Resources tab,
read only, and Duplicate copies them with the files.

With ``events.edit_event_groups``, *Take out* on a program's page takes a group, with its events, or an event outside a
group out of the program (``groups.leave_program``); an event in a group goes with its group. *Delete* at the foot of the
Edit form deletes either level and never an event. A program's groups and events stay, on their own
(``groups.delete_program``). A group's events are taken out first, as *Take out* on its page does, and stay in its
program (``groups.delete_group``). A group with a bill, crew, a crew chief report, a quote, a card in a crew chief
call, or files or a pull list of its own can't be deleted until those are gone (``groups.why_not_delete``, which the admin's delete shares), and neither
can one with a closed event. Both take seeing every event under it.

A group is **reviewed in one step** with its events (``groups.review``). Events still to come are reviewed early, with a
reason. One that isn't confirmed yet holds it up, and canceled, declined and *Not ours* ones are left out. Until the
whole group is reviewed, finance doesn't list any of its events as ready. Its bill is then a multi-bill over them, and
an event in a group can't be billed on its own. If the group comes to $0, each of its events needs no bill. An event
that joins afterwards, or whose review is undone, means the group has to be reviewed again.

Making and changing them takes ``events.edit_event_groups``.

A show over several days can be one event with an occurrence a day, when it is one job with the same crew and rig, or a
group with an event a day when the days differ.

Price
-----

A 2019 event's price comes from, in order:

- each service and extra at the event's ``Pricelist`` price, or the item's own ``base_cost`` (or ``cost``) when the
  event has no price list or the list has no price for it;
- discounts and fees. Old events use one rule: 15% off lighting, sound, rigging and power services plus all extras,
  when lighting and sound are both booked (told by each category's ``purpose``; the 15% is in code, as it prices only
  those old events). Events with ``uses_new_discounts`` (every event made since) use
  ``applied_discounts`` and ``applied_fees`` instead, each at the price list's percentage, on the categories it
  names. Making an event, or saving its services, adds any discount whose ``required_categories`` it now has, and takes back one it got that way
  and no longer earns (``pricing.apply_automatic_discounts``). One an officer ticked by hand stays;
- sub-rentals, plus the price list's rental fee (15% by default) on those marked for it. Only an event with
  ``uses_new_discounts`` counts them: under the old rule they aren't in the total, and the sub-rentals page refuses it;
- one-offs;
- LNL's own gear rented out (``Event2019.gear_total``): the pull list lines with a price, on a kind priced item by item.
  See "Renting LNL's gear out" below.

``Event2019.is_sga_funded`` charges the client only for sub-rentals (without the fee) and one-offs, or under the old rule one-offs alone: LNL's own services and
its gear rented out come to $0. ``cost_total`` is the figure billed. Finance reads it and its parts, and works the same
sums out in bulk in ``finance/activity.py``, so a change to any of these properties changes bills and has to be made in
both.

Each of those figures reads the event's lines and its price list. A page that shows prices calls ``pricing.load(events)``
first, which loads all of it once, however many events, lines and figures there are. It is only for showing: what it
loaded isn't read again, so nothing that goes on to change an event's lines may call it.

**The services page** (``views/lines.services``, ``forms.ServicesForm``, ``docs/plans/services-editor.md``) edits an
event's services, the answers to each one's questions (``ServicePrompt``, ``ServiceAnswer``) and its extras in one
place, a card for each category the price list offers something in or the event has something booked in. A card has the services booked in it, dragged into
order (``static/js/line_order.js`` fills hidden order boxes, kept on save; quotes and bills follow
``ServiceInstance.order``), a button that adds a service in that category, and the category's extras
(``Extra.category``) folded away. The cards are listed at the left like the event form's parts (``ServicesForm.parts``
counts each one's boxes that need fixing), and a booked service is taken off with the X at its end (``formset_rows.js``,
which ticks its hidden ``remove`` box). A service can only be changed to another in its own category. Saving the first
projection service on an event that isn't a film warns that only films are projection's, and asks to change its kind if
it is one; an Event on purpose (a film on the quad) keeps it. ``Extra.services`` is not used by the page. Choosing
services, their order and extras takes ``adjust_event_charges``, the notes and answers ``edit_event_text``; someone with
only the second sees the booked services as text and no extras. Changing a service to another moves the answers, as they are on the page, into
its notes. A service booked since the page was opened keeps its notes and answers. An extra an old event holds on two
rows shows their sum, and becomes one row when its number is changed. Saving applies the automatic discounts again and
tells people as an edit does (``edits.tell_of_edit``, with "services" as the field, which crew chiefs can subscribe to
in Preferences; see "Who hears of an edit").
The old extras and What's-needed addresses redirect to it; a 2012 event keeps its own extras page.

**Who sets the price.** Services, extras, sub-rentals, one-offs and the prices of gear rented out take
``events.adjust_event_charges``, which officers have. A crew chief sees them and asks an officer to change them
(the maintainer, 2026-12-28), and so can't move a confirmed rental's dates or the start of an event that has begun. The price list, fees, discounts, *SGA-funded*, the payer, *billed in bulk*, *Reprice* and
what one event *counts as* (see "Client categories") are for officers: they
take ``events.edit_event_fund`` for the whole site, so being the event's own client or crew chief isn't enough. So are the requester and the clients
(``events.adjust_event_owner``, site-wide only): a client's owner can't move an event to another client, whose members
would see it and might be billed.

**Who hears of an edit** is in ``events/edits.py``. Nobody is told about an edit of their own, and a test tells nobody.

- The VP's list hears at once of what is big (``edits.BIG``): the times, the place (the rain plan and a group's move
  included), and what it costs, which is the services, extras, one-offs, sub-rentals, priced gear, price list, fees,
  discounts and repricing. A cancellation is in ``notices.py``.
- It hears of every other edit in one email a day (``jobs.edit_summary``, 8 AM). ``edits.small_edits`` reads them from
  the events' history by the comment the page left (``edits.SMALL``, less ``BIG_LISTS`` and any edit of a big field), so
  a new page's comment starts with "Edited" to be in it. What people did rather than edited (hours, reports, documents,
  a step in the status) isn't in it. Up to when it has been sent is kept as a row of its own in the
  jobs' log (``jobs.SUMMARIZED``), so running it twice sends nothing twice and a late run misses nothing.
- Once the event is reviewed for billing, the Treasurer hears of every edit and change to what it costs.
- The Head Projectionist hears of edits to films, and each crew chief of the fields they picked in Preferences. Every
  chief hears that the files changed.

**Renting LNL's gear out** (``docs/plans/equipment-rentals.md``). A kind with *Rents out LNL's gear* ticked
(``EventKind.priced_by_gear``; the seeded Rental kind, by migration 0086) has no services: it is quoted and billed for
the gear on its pull list. A pull list line (``PullItem``) on such an event can have a price each (``unit_price``), for
each week, day or the whole rental (``per``), charged for ``periods`` of them; with ``periods`` empty it is the event's
start to end by the clock on the wall, in whole weeks or days, rounded up and at least one (``PullItem.period_count``).
The event's start and end are the pick-up and return, and the bill says so. A line with no price isn't charged, which is
every line on any other kind. Gear takes no discount, fee or rental fee, and like LNL's services an SGA-funded event
doesn't pay it. Setting the price takes ``adjust_event_charges`` (the pull list page shows it to others but won't change
it), and so does changing how many there are of a priced line, or removing it. Since the dates decide the price, moving
them takes it too once the rental is confirmed (``forms.may_move``). Anyone who keeps the pull list can add lines, and
``crew.on_crew`` lets ``adjust_event_charges`` keep it too, since a rental has no crew. On these kinds the event page
has a Gear tab instead of Services, the services page sends people to the pull list (*Edit gear and prices*), a new one
goes on to it rather than to services, and Confirm lists the gear. The price breakdown, quotes, estimates (a *Gear*
section in ``documents.snapshot``) and the 2025 bill list each priced line. The page shows only Detail, Schedule, Gear,
Billing and History: no Crew, Reports, Resources or Survey tab, the pull list is on the Gear tab, and no post-event
survey is sent (``surveys.due``). The Gear tab's prices are for whoever has ``events.view_event_billing`` on the event
or keeps its pull list; everyone else who can open the event sees the pull list with no prices. On these kinds the pull list's tick means a line went out, and a second box, *Back*
(``PullItem.returned``), is ticked when it returns, so what went out is kept (``files.mark_pulled`` takes either). Once
the event's end has passed, a line out and not back puts "N not back" on the Gear tab (``progress.tab_flags``, from
``crew.still_out``) and a warning above its lines, until it is closed or called off. Any kind can carry terms printed under the total
on its estimates, quotes and bills (``EventKind.quote_terms``, in the admin); the Rental kind is seeded with one saying
the renter answers for lost or damaged gear (migration 0088). Copying a pull list keeps prices only onto a kind priced
item by item, and works out how many weeks or days again from the new dates. Someone who may not set prices, or
doesn't see what the gear costs on the event copied from, copies the lines without them.

**Prices freeze** (``events/pricing.py``) when a quote is made, or else when the event is billed, alone or on a
multi-bill. Each service, extra, fee and discount keeps its price or percentage on its own row, and the rental fee's
percentage goes on the event, so a price list can change without touching it. Which categories a fee or discount covers is
kept on its row too (``frozen_categories``), and each service's and extra's own category on its (``frozen_category``), so
changing either in the admin leaves a quote alone. That part began with migration 0103. An event quoted or billed before
it has none kept, and its discounts go by today's categories until it is quoted or billed again. A gear line's price is typed, so it needs
no freezing, but a priced line with no ``periods`` gets the number worked out from the dates, so moving them later
doesn't change what was quoted. Before that, prices are read live from the list. A line added or changed after the
freeze takes today's price until the next quote or bill, and the Billing tab names it. *Reprice*
(``events.edit_event_fund``, officers) lets go of every frozen price, with a reason, and counts each gear line's weeks
or days from the dates again, a typed number included.
``manage.py price_drift`` lists the billed events that had moved away from their bill before prices were frozen.

**Price lists in the admin** (*Prices and services*). A price list's page has every service, extra, fee and discount with
its price, by category. *Duplicate*, beside each price list and on its page, opens a new list with all of them, named for the next
year ("FY27" gives "FY28"), to change and save. The new list is used only once *Used for new events* is ticked, which
takes the tick from the old one. A service, extra, fee or discount shows its price on each list, and its list has *Price now*, from the list used
for new events. To retire a service or an extra, untick *Offered*. To retire a fee or a discount, leave it off the next
list (a discount also needs its required categories emptied).

**A price that can't be worked out says so.** A fee or discount with no percentage on the event's price list, or services or extras
booked with no price list, shows an error on the Billing tab (``pricing.problems``). Making a quote or reviewing the event then
needs a reason.

Quotes and estimates
--------------------

``events/documents.py`` has the rules. An officer makes a quote or an estimate, for an event or for a whole group, and
attaches the PDF to their own email to the client. The site never emails one: a quote usually comes up in a thread with
the client, and should read like it. Making one keeps the PDF, the total, who made it and its lines
(``documents.snapshot``) as a ``Document`` that never changes, and downloads the PDF (the page comes back with
``?download=`` and ``lnl.js`` fetches it). Making another is the next version, and only the latest of its kind counts.
After a quote was accepted, a newer one says "Revised quote not yet accepted" at the top of the event until somebody
says yes to it (``documents.revised_quote``). When what the event (or group) comes to differs from its latest quote, the
top of the event or group says so with both totals until a new quote is made, and confirming warns
(``documents.stale_quote``). Estimates aren't checked. The bill a client is emailed (by finance) is kept too, without its lines,
and a group's bill with its group. An estimate is the quote with another word in its corner, and freezes nothing; a
quote freezes the prices. A group's is one PDF, a page listing its events and then each event's own pages, and a quote
freezes every event in it. It opens only for someone who can see the billing of every event in the group
(``views/documents.can_read``).

Officers with ``events.send_event_documents`` make them, preview them, and record that the client said yes. It is one
click from the Billing tab; a page showing the price comes first only when something is wrong with it (a problem needs a
reason, kept in the event's history) or it comes to $0. Recording a yes tells exec, and nothing is confirmed; confirming
an event with no accepted quote warns, and the note can say how the client agreed. Before review, a client who opens the
event's quote gets the latest one made. Clients have no page of their own for a quote: one they could use, such as an
interactive quote, may come later.

``Quote`` rows are the HTML of quotes and bills from before this. They can still be opened, and nothing makes new ones.

Services, sub-rentals and costs
-------------------------------

Services are dragged into order on the services page; quotes and bills follow it. A service can have
questions for the client (``ServicePrompt``, edited on the service in the admin), answered on the services page with a
box for notes. The notes are drawn with the ``notes`` markdown style (``MARKDOWN_DEUX_STYLES`` in settings), where a new
line is kept and a bare link is clickable, on the event page. Sub-rentals (gear LNL hires in) don't record
which company they come from: the vendor list was removed (migration 0084).

Officers who can see billing see *Costs from finance* on a group's page, and on an event's when they can't open the subledger: what has
been paid for it and what is encumbered, such as a film's rights.

Copying
-------

``events/copying.py`` copies an event, or a group with its events (not canceled or declined ones), to another date. The *Duplicate* page picks what
comes along: times, the schedule, other places, what is booked, the crew (wanted, or with their people), files and
internal notes. Everything moves by the same number of whole days and keeps its time of day, so nothing shifts across a
clock change.

An event whose rain plan is on is copied to where it is normally, with its rain place along if other places are ticked.

A copy starts again: its own status, the default price list with nothing frozen, and no hours, reports, documents or
bills. A rental's pull list is what is booked on it, so it comes with *What's booked*. What the original was set to count as
(``category_override``, see "Client categories") comes along with its reason. Each sub-rental and one-off charge copied sends
``copying.charge_copied``, which analytics listens to (:doc:`analytics`, "What charges are for"). Each event in a copied group
stays where it was, even if that isn't the group's place, and has the crew the original had, so someone taken off one
night stays off its copy. A crew row whose person can't have the job any more (their account is off, or a crew chief who
is no longer an active member, alumni or an officer) stays wanted, and each person is told once about everything they
were put down for. ``BaseEvent.copied_from`` remembers the source. A copy of a canceled event can be marked
``rescheduled``, and each page then links to the other.

A copy of one event in a group, once or as a series, goes into the same group while *Put the copies in <group>* is
ticked, as it is at first. It is offered to whoever may edit groups (``events.edit_event_groups``), and not once the
group is billed. The copies take the group's payer and crew, tied to the group's rows, and only the event's own crew
rows are copied besides. Unticked, each copy is an event of its own, keeping the original's payer and program.

*Who can see it* is for people with ``events.edit_event_visibility``: the kind's usual, or any visibility picked by
hand. It starts at the original's if an officer had hidden the original, and a group's offers that for each of its
events. Anyone else doesn't see the choice, and their copy of a hidden event is hidden the same way.

*Repeat* makes a series, weekly or every two weeks, up to 30 at once. Each is an event of its own afterwards. Only the
first replaces a canceled event.

Who can do what
---------------

Permissions come from two places, and most views check both:

- **Django's own permissions** (groups in the admin) apply to every event. ``events.approve_event`` lets an officer
  approve any event.
- **Object permissions** (``events/perms.py``, django-permission) apply to one event or client because of how a
  person is tied to it. A view asks ``user.has_perm('events.edit_event_text', event)`` and gets yes if the person has
  the global permission or is, for example, a crew chief of that event. A rule reads the event's crew, its clients
  and their people from what the page loaded with the event. What wasn't loaded it reads once and keeps on the event
  object, however many permissions are asked about it, and reads again once this server process has saved or deleted
  any events row. It keeps rows, never an answer about a person. A change made with ``update()`` or ``bulk_create()``
  sends no signal, so code that changes an event's crew, clients or hours that way must not ask the same event object
  afterwards: load the event again.

The Django admin's event pages show all of an event, and its pages of hours, reports, quotes, extras and survey answers
name the events they are about, so they open only for someone who holds
``view_hidden_event``, ``event_view_sensitive`` and ``view_event_billing`` as well as the admin's own permission
for the model (``admin.SeesAllOfAnEvent``). Officers hold all three.

An event's admin form shows the status without changing it, and lists the crew with a link to the event's *Crew* tab. A
new event added there starts as one made on the site does (``making.prepare`` and ``settle``). A 2012 event can't be
added. A client's notes, whether it owes LNL money, its fund and its worktag take the same permissions there as on the
client form.

**What the admin won't delete,** because something else would go with it or lose what it says, with what to do instead:

- An event with crew, stagehands, hours, a report, a quote or a bill: cancel it. An empty one can go.
- A group with a report, crew or a quote. A program or a group with events.
- A client with events, or that pays for any, or has a bill: archive it.
- A service, extra, fee or discount that an event has, and a price that events on the list still go by (ones not quoted or
  billed). A price list that an event has.
- A place with office hours, gear on a pull list or events, one a kind starts with, and a building with places.
- A term with its weekly meetings set, or with office hours.

The ties, in short:

.. list-table::
   :header-rows: 1

   * - Person
     - Gets on that event or client
   * - Crew chief
     - View, edit text and times, files, reports, hours, the whole crew, billing details and sensitive notes. Not the
       charges
   * - Assigned crew
     - View it, even before it is confirmed, and keep its pull list
   * - Contact, submitter, client's associated people and its owner
     - View, edit text and times, files, billing details. The submitter only while they are a member of LNL
       (``User.is_lnl``). Canceling it, what it costs and who pays, its requester and its clients are for officers (see
       "Who sets the price")
   * - LNL contact
     - View it, and call its rain plan
   * - Anyone with hours on it
     - View it, and leave a note for next time. How to reach the requester isn't shown for hours alone: it takes any other
       tie to the event, being signed up for it, or the site-wide ``events.view_events``
   * - The payer's associated people and its owner
     - View it, even before it is confirmed, with its billing details, quote and bill. They hold ``bill_event`` on it,
       which opens its quote and bill that early; making and sending a bill take it site-wide. They change nothing. A
       group's quote is still only for someone who can see the billing of every event in it
   * - Client's associated people (on the client)
     - View it, its events, members and billing, start a transfer
   * - Client's owner (on the client)
     - The above, plus edit it, its billing and its people

These rules are asked in the order ``PERMISSION_LOGICS`` lists them, the ones that read the least first, and the first yes
ends it. ``data.backends.in_order`` keeps that order the same in every server process, where the library's own set did not.
A new rule goes where its cost puts it; the order never changes an answer.

The event edit form (``InternalEventForm2019``) is a ``FieldAccessForm`` (``data/forms.py``): each field is editable,
read-only or hidden depending on these permissions, so one form serves a chief, the VP and the Treasurer. What someone
can see and can't change about the people, the payer and the price is gray. On the services page,
someone who can't change the services sees them as text. *Entered into Workday* is only on it for the site-wide ``bill_event``, and
why an event was canceled for ``event_view_sensitive``, like the internal notes. A description, a service's notes, or
what a 2012 event asks for can't be changed to one longer than 20,000 characters (``forms.LONGEST_TEXT``) by its client. The check goes by permission: the description and what a 2012 event asks for, for anyone without the site-wide ``events.edit_event_text``, and a service's notes for anyone without ``adjust_event_charges`` on the event.

A client is handed to a new owner by a transfer (``OrganizationTransfer``): any of its people starts one, and the
emailed link opens a page with an *Accept* button (``orgs.org_acceptxfer``), signed in. For the first day only the
current owner can accept, or an officer with the site-wide ``transfer_org_ownership``. The link stops working after a
week, or when the client changes owner, or the new owner or whoever started it is taken off the client. One saved in
the admin with no expiry counts as run out. A locked
client's name and owner stay as they are, and only those officers can transfer it.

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
     - *Needs a chief* (the list, Home, the event page, Crew wanted and the daily email), the warnings for no LNL
       contact at Confirm and no hours at Review, and the reminder about hours, with Home's list of hours a chief
       still owes. Analytics' figures on crew chiefs too
   * - ``client_facing``
     - The post-event survey
   * - ``checkin_allowed``
     - Check-in (``events/checkin.py``) and signing up as a stagehand (``crew.can_sign_up``)
   * - ``times_required``
     - Confirming one whose times aren't known warns
   * - ``counts_for_activity``
     - The secretary's activation and deactivation lists, and analytics' crew hours
   * - ``counts_in_stats``
     - Finance's and analytics' figures, finance's pickers, the unpaid-bills warning at Confirm, the events a meeting
       shows, the survey charts, films shown
   * - ``needs_cc_report``
     - Which chiefs owe a report
   * - ``priced_by_gear``
     - No services: priced from its pull list, and no crew, reports, files or survey (see "Renting LNL's gear out")
   * - ``quote_terms``
     - Printed under the total on its estimates, quotes and bills
   * - ``subtype_required``
     - The event form refuses a new event of this kind, or one changed to it, with no sub-type, and names the Film
       kind, so a film shown for members isn't saved as Internal (ticked for Internal by migration 0120). Events
       saved before keep saving without one. Untick it to let one through. The services page also warns when
       something that isn't a film books projection.
   * - ``default_visibility``
     - Who can see one once it is confirmed; a sub-type can have its own
   * - ``default_location``, ``default_start``, ``default_end``, ``default_payer``, ``default_lnl_own``,
       ``default_lnl_contact_position``
     - What a new event, and the bulk film form, start with

Where the site needs a particular kind it asks for the one with that ``purpose`` (new events, the bulk film form,
events LNL isn't doing, tests). Giving a purpose to a kind in the admin takes it from the one that had it, and it can't
be cleared, nor the kind deleted, so there is always one. The admin's event list can filter for events that look like another kind, by name or by a projection service booked, and
change the kind of the ones ticked.

``CalendarNote`` holds things that belong on calendars but aren't events, such as WPI academic days: a title, a first
and last day and an audience. Officers add several at once with *Add notes* on the Calendar page, a row each
(``views/notes.py``, the ``add_calendarnote`` permission, given to the Officer group by migration 0070), and change or
delete one by clicking it on the calendar. Both pages also open from the Secretary's *Terms and meetings*, and go back
to the page they came from (``?next=``). The admin still has them, and copies a year's notes 52 weeks forward.

``Term`` holds WPI's terms: A to D and E-Terms 1 and 2, each with its first and last day of classes (migration 0078;
0079 adds 2026 to 2027 and that year's academic days as public notes, and lets officers edit terms). Every term from A16
on is in ``events/data/wpi_terms.csv``, from WPI's published calendars (the revised ones where WPI changed a year, as in
2020 to 2021, with a note on any date to check), and the coming year's academic days are in ``wpi_days.csv``. ``python
manage.py load_terms`` adds what a database doesn't have, keeps a term typed in with other dates (``--update`` sets it
to the file's), and has ``--dry-run``. A new year is new rows in the files and the command run again, not a migration;
it can also still be typed into the admin. ``events/terms.py`` says which term any day counts in: a break stays with the
term that just ended, except that the weeks before A are A from the day after E-Term 2 ends (orientation) and C counts
from January 1, so December is B. ``counts_from`` moves that cut for one year, but never into the classes of the term before: the form refuses that, and ``periods`` starts the term the day after those classes end. A day no row covers has no term: nothing
is guessed, so a term whose next term isn't typed in yet ends on its last day of classes. ``BaseEvent.term`` is the term
of its start, shown as a tag on the event page and as a column on the event lists, which filter by term with
``?term=B26``. Both of the site's calendars draw each term's first and last day and the breaks between them, from the rows; the ``.ics`` feed leaves them out.
Home's "This term", analytics' *Event activity* report, finance's memo matching and the analytics charts read them too. ``terms.year_before``
gives the same term a year earlier and ``terms.same_point`` the day as far into another term, for comparing a term still
running. ``terms.week_of`` gives the week of its term a day is in, for the analytics charts: weeks run Monday to Sunday,
the week classes start in is week 1, and the days before and after the weeks of classes are one step each. ``terms.term_now`` is the A to D-Term whose classes are on, or between terms the next to start: office hours
and each term's meetings (:doc:`meetings`) are shown for it. The Secretary page shows an academic year's terms
(``terms_of_year``, A and B of one year and C to E-Term 2 of the next) and edits their days of classes and adds a new
year's (:doc:`accounts`). That page, ``load_terms`` and the admin are the three ways to put a term in.

The admin's list of terms has *Import terms* (``TermAdmin.import_view``), for whoever may add and change them. WPI
publishes no calendar file, so it reads the text of WPI's calendar page for a year, copied and pasted, and also an iCal,
JSON or CSV file (``events/term_import.py`` says what each needs). It shows what it read beside what is here, and saves
only the ticked terms. One here with other dates starts unticked, since those may have been typed in on purpose. It
doesn't import academic days.

``OfficeHour`` is one weekly slot an officer keeps, in one term (``events/office_hours.py``). Each of A to D has its own
set; E-Terms have none. An officer sets theirs on *Office hours* (``/my/office-hours/``, the ``manage_hours``
permission) for the term whose classes are on, or between terms the next one, and can copy the last term's set they had.
A slot shows on the calendars on its term's days of classes, and on the profile page and the API (``/api/v1/office-hours``, which the club's website reads)
for the term now, so between terms those two show the next term's set. It shows only while its officer holds an ``accounts.Officer`` position, so someone who
leaves exec drops off at once. One with no term never shows. The ``office-hours-reminders`` job emails everyone on exec who can set them (``manage_hours``)
on the first day of classes, and again a week later those with none for the term. A run whose email couldn't be sent is
tried again each hour that day. Migration 0081 put the slots of
people then on exec into the term of the day it ran, and deleted the rest.

Event rules
-----------

The numbers officers may want to change are one row in the admin (*Event rules*, ``EventRules``, read with
``EventRules.load()``; see *Club details* in :doc:`data`). Emails and pages say the number that is set.

- When the survey goes out and how long it can be answered. It has to stay open longer than it can take to go out.
- The days after an event a report is asked for, such as ``1, 8, 15, 22``: whole days from 1 to 365, each later than the
  last.
- How many hours after an event check-in closes.
- How far ahead a missing payer and a missing crew chief are looked for, by the emails and by Home.
- How many days a quote is good for, and the paragraph printed on quotes and on a group's.
- For crew calendar entries, how many hours apart pieces can be and still be one entry (4), and how long an event with no
  parts has to be before it counts as not working time (18).

The admin refuses a value that would stop a job. The numbers on this page are the ones a new site starts with.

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

``visible_to(user, events)`` filters a list (only the Public ones for someone without ``events.view_events``),
``public(events)`` is what a page with no login may show, and
``can_view(user, event)`` is the rule for one event's page, and for anything that shows the same details, such as
*Add to my calendar*. A permission to change events works on
the ones the person can see, so a view that changes one asks both, and so do its bill, quotes and estimates. Changing a
group or its crew, reviewing it, duplicating it or sending its documents takes seeing every event in it
(``groups.sees_all``).
``events.event_view_sensitive`` is a different permission: it shows the internal notes, the reasons in the status log and
the comments on the History tab, not hidden events.

Pages
-----

.. list-table::
   :header-rows: 1

   * - Address
     - What
     - Code
   * - ``/db/events/``
     - The event list, one status at a time (``?status=``), with dates (``?from=``, ``?to=``, by the day each
       event starts) or a WPI term (``?term=B26``).
       ``?view=calendar``, from old links, opens the Calendar page with that list's stage ticked; the list itself has no
       calendar. An old per-status address goes in one redirect to where it would end up, the list or the Calendar
       page, with the stage and the remembered side already in the address.
       ``?projection=`` picks a side: ``only`` (Projection) shows the films, ``hide`` (Event Production) the rest,
       and the choice is remembered in a cookie.
     - ``views/list.py``
   * - ``/db/events/view/<id>/``
     - The event page (template ``uglydetail.html``, with a partial for each tab, ``partials/_event_tab_*.html``)
     - ``event_page.viewevent``
   * - ``/db/events/view/<id>/counts-as/``
     - Counting one event as another category than its client's, from its Billing tab
     - ``flow.set_counts_as``
   * - ``/db/events/status/<id>/<to>/`` and ``approve``, ``deny``, ``review``, ``cancel``, ``reopen``, ``not-ours``
     - One status change each
     - ``views/steps.py``
   * - ``/db/events/new/``, ``/db/events/edit/<id>/``
     - Add and edit, one page in sections (template ``event_form.html``; a 2012 event keeps ``form_crispy_event.html``).
       Billing is folded on a new event. ``?group=`` or ``?program=`` starts the event in one, and Cancel goes back to it.
     - ``views/mkedrm.py``
   * - ``/db/events/duplicate/<id>/``, ``/db/events/groups/duplicate/<id>/``
     - Duplicating an event or a group
     - ``views/copies.py``
   * - ``/db/events/crew-wanted/``
     - Crew wanted: the crew chief calls out now, what else is still needed, and who wants it
     - ``views/interest.py``
   * - ``/db/events/crewchief/<id>/``, ``/db/events/crew/...``, ``/db/events/signup/<id>/``,
       ``/db/events/checkin/<id>/fix/`` and ``remove/``, ``/db/events/groups/<id>/positions/``, ``/my/calls/``
     - The crew, signing up, checking in and out, and where a person is expected
     - ``views/crew.py``
   * - ``/db/events/make/...``, ``/db/events/document/<id>/``, ``/db/events/reprice/<id>/``
     - Making quotes and estimates, reading one, recording an answer, and repricing
     - ``views/documents.py``
   * - ``/db/events/services/<id>/``
     - An event's services, their questions and extras
     - ``views/lines.py``
   * - ``/db/events/pull-list/<id>/``
     - Fixing a pull list, copying one, and ticking its lines off
     - ``views/files.py``
   * - ``/db/events/extras/<id>/``, ``oneoff``, ``rentals``, ``occurrences``, ``places``, ``attachments``
     - An event's extras, one-off charges, sub-rentals, occurrences, places and files, each a page of its own
     - ``views/flow.py``
   * - ``/db/survey-dashboard/``
     - What clients' surveys came to
     - ``views/indices.py``
   * - ``/db/events/calendar/``
     - The Calendar page, and adding and changing calendar notes under it
     - ``views/list.py``, ``views/notes.py``
   * - ``/db/events/programs/``, ``/db/events/groups/``
     - Programs and groups
     - ``views/groups.py``
   * - ``/db/clients/``
     - Clients: list, page, forms, transfers, billing checks
     - ``views/orgs.py``
   * - ``/my/...``
     - A person's own events, requests, clients, reports, hours, office hours, and the client's survey
     - ``views/my.py``, ``views/reports.py``, ``views/orgs.py``
   * - ``/list/``
     - The public event list, the ``.ics`` feed, and the calendar JSON
     - ``views/list.py``, ``cal.py``
   * - ``/db/``
     - Home: what the person can act on, built from sections
     - ``views/indices.py``, ``home.py``

Every list marks a film, which is what projection is (``models.HAS_PROJECTION``: the kind's purpose, whatever services
are booked; an Event with a projection service is Event Production's), with a purple
bar at its left (``models.events_with_projection``), and so do the calendars. The Head Projectionist hears about edits to
films only. ``models.BOOKS_PROJECTION`` finds the Events that book a projection service, for the admin's *Looks like
another kind* and the cleanup after the deploy (``docs/plans/projection-by-kind.md``).

Each list is one entry in ``events/lists.py``: what it holds, who may open it, its columns and the dates it opens on.
Requested, Accepted and Confirmed show the crew chiefs and the end as well as what Expected shows. The list and Home's
counts both read that. ``EVENT_VIEWS`` in ``data/navigation.py`` draws the tab row, and a test checks the two ask for the
same permission.

*My events* turns the pages of what someone chiefed, their hours and what they asked for or entered each by itself. It
shows the ten newest events of each of their clients; the client's own page lists them all.

Pages and emails say what kinds of service an event has ("Lighting, Sound", ``BaseEvent.service_categories``), in the
order set on the categories in the admin. A service's short name (L1, S2) is an old code and is never shown.

Client categories
-----------------

Each client has a category (``ClientCategory``): WPI Student Organization, WPI Department, External, Joke/Test or LNL
itself to start with, edited in the admin by officers who can open it (migration 0102). Officers set it on the client form; a client's own form doesn't have it. Code
reads a category's boxes, never its name. A warning comes both ways (``clients.sga_warning``). One is when an event that isn't ticked SGA-funded would charge a
client that counts as a student organization (below: its category, else its Workday fund) or whose category *Expects SGA
funding*. The other is when an event is ticked SGA-funded but its payer's category is neither, which would charge nobody
for LNL's services. LNL's own events are left out, and SGA-funded for a payer with no category. Finance asks the same on *Add bill*, on a
multi-bill and on its email. The warning shows to whoever may set SGA-funded
(``edit_event_fund``) after saving an event and on its Billing tab, and to everyone at Confirm and Review, which still go ahead,
because a student organization can pay from its own money and SGA can pay for something unusual.

The category never decides what an event is charged; *SGA-funded* does. It does decide what finance and analytics count
the event as: student organization, department, outside client or LNL's own (*Counts as* on the category, edited in the
admin). The order is ``finance.models.client_type_answer``: the event's LNL's own box, a category set on the event itself,
the payer's category (the first client's when no payer is set), the event's Workday fund, the payer's Workday fund, else not classified. A category comes before
any fund on purpose, because a client can have the student organization fund on file and still be a department. One that
says nothing (Joke/Test) leaves it to the fund. Whoever may set an event's funding (``edit_event_fund``) sees the answer and
where it came from on the event's Billing tab, and can count that one event as something else there, with a reason
(``flow.set_counts_as``), closed or not, because it changes no money. LNL's own categories aren't offered, since the
event's LNL's own box says that. When a client's category and fund disagree, the
client's page says so to those who can see its billing (``clients.fund_mismatch``). Migration 0072 filled in existing
clients: Personal ones became External, fund 810 a student organization and any other fund a department, and the rest
were left blank. ``manage.py load_analytics_choices <file>`` fills in the blank ones from a private list of clients.

The Clients page lists clients that aren't archived, filtered by category. Whoever may archive a client
(``deprecate_org``, officers) also gets a switch to the archived ones. Archiving and unarchiving are actions in the
admin. Archived clients are left out of the client pickers.

On the Add and Edit event pages, whoever can see clients gets a panel under *Clients* for each client and the payer
picked: email (flagged when there is none), owner, phone, fund and worktag for those who see billing, when it
last changed, and *Edit client* in a new tab (``orgs.details_for_event_form``, ``static/js/client-details.js``). It is
fetched again as the pickers change and when the page is shown again, so details fixed in the other tab appear. That is
the time to bring a client's details up to date, with the client on the phone or in the email being typed in.

The site never asks a client to check its details. The yearly check that did (an email each year to the person in
charge, and its check page) was removed by migrations 0076 and 0077: a client's details are best brought up to date
when an event is made for it, and finance confirms the worktag with the client for every bill. Officers can still record
that they checked a client's billing details by hand (``OrgBillingVerificationEvent``, the *verify* page).

Survey
------

Once an event has happened, a scheduled job emails its requester the post-event survey, unless the event's *Send the survey*
box is off, its kind isn't client facing or is priced from its pull list, it is LNL's own, its requester's account is deactivated or it ended more
than 30 days ago (*Event rules*). An event put back to Confirmed after its survey went out sends a new one once it has happened, but only
if nobody answered the first (``surveys.answered``). ``events/surveys.py`` has the rules: the requester, the client's people and anyone with the emailed link can
answer, signed in, once each, for 60 days (*Event rules*), whether the event is closed or not. The Survey row on the event page's
Detail tab goes by the same rule (``surveys.plan``, which a test holds to ``surveys.due``): *Sent*, *Will be sent* only while the job could still pick the event
up, and otherwise *Will not be sent*, with the reason when it is only that the requester has no email address or a deactivated account. Each answer is emailed to the VP's list,
with a link to the event's Survey tab. The Surveys page's response rate is out of the past year's events whose requester is asked (``surveys.asked``: the box on, a requester with an email address, not canceled with its costs billed), plus any other that was answered anyway. A page that comes back because a question was missed keeps the ratings already
picked.

A group with *One survey for the whole group* (``EventGroup.one_survey``, on for a new group; groups made before
events 0118 were left off by 0125) has one survey instead of one for
each of its events. The job leaves its events out of ``surveys.due`` and sends the group's once every event is over or
called off and the last ended within the send window (``surveys.group_due``), to each different requester the events
would have asked, but not one already sent a survey about one of them (``surveys.group_recipients``). Its link is
``/db/my/group/<id>/survey/``, open to its events' requesters and clients' people and anyone with the emailed link, for as
long as an event's would be. It asks every question any of its events would ask. Answers are ``SurveyResponse`` rows with
``group`` set, kept on the group's last event, so the Surveys page and analytics count the group once, and the response
rate counts a group once too. The group page has a Survey tab for those who may see the answers (an officer with the
permission or a crew chief on its crew), and an event's Survey row says *Asked with its group*. Ticking the box after
some events were surveyed warns that they keep theirs. Once the group's survey has gone, unticking it warns and its
events are not sent one of their own. An event added after it went out is warned of, since nobody is asked about it
(``groups.survey_gone``), and one taken out then is marked as surveyed, so its requester isn't asked twice.

The questions are rows (``SurveyQuestion``), edited in the admin. A question can be for events with one kind of service
only, or skipped for a client who pays nothing. A rating counts towards the one of the dashboard's four scores its *Area* names, or towards none. Once a
question has answers its wording is fixed, so retire it and add a new one to change it. Answers from before are in
``PostEventSurvey``, one column for each question, and count together with the new ones.

Files
-----

An event's files (``EventAttachment``) are private. They are stored under a random name in the private folder
(``data/storage.py``), and ``flow.download_attachment`` sends one, under the name it was uploaded with, to anyone who
can see the event. Deleting or replacing a file removes it from the server too. A row can hold a link to something kept in
SharePoint or Google Drive instead of a file, and a note. Files tagged before with the services they are for
(``for_service``) keep the tags, but the Edit files page no longer asks, and nothing shows them on the event page.

A copy of an event made with its files gets copies of all of them, so deleting one event's leaves the other's.
Nothing checks ``events.view_test_event``, ``events.event_view_debug`` or ``events.view_verifications``; they are
permissions from before.

The pull list (``PullItem``) is the gear to bring, a line for each thing, and anyone on the crew keeps it
(``crew.on_crew``, which also lets whoever can change the crew or the charges) until the event is closed. On a kind
priced item by item its lines carry prices too (see "Renting LNL's gear out"). Each line says where it is pulled from:
one of the locations marked ``holds_equipment`` in the admin, or none. The Resources tab (``#files``) shows it split by
place (``crew.pull_list_by_place``), so whoever is at one shelf reads only theirs. Tapping a line ticks it off at once
(``files.mark_pulled``, with ``static/js/pull-list.js``), and a short form under it adds a line, starting at the place
used last. The page keeps itself current, since several people pull at once from their own phones: the script fetches
the lines again (``files.pull_list_now``) every ten seconds while the page is on screen, and at once when someone comes
back to it, and swaps them in only if they changed. It stops while the phone is locked or the tab is in the background,
and skips a fetch while one of its own ticks is saving. A tick saves the state the person saw ("pulled" or "not
pulled"), not a flip, so two people tapping one line at once both get it ticked. The table that edits the lines shows
the ticks of saved ones but never changes them, so saving it can't undo a tick made since it was opened. A tick on its
way says "Not saved yet" on its line; one that fails or takes over 15 seconds goes back. While the phone is offline, or
a fetch fails, a warning over the list says ticks may not save and the list may be out of date, until a fetch works
again. Ticking is not kept in the event's history, because it changes so much while the crew pulls; editing the whole
list (``files.edit_pull_list``) is. A duplicate gets the list, unticked, and `Copy from another event`
(``files.copy_pull_list``, ``copying.copy_pull_list``) adds any event's list the person can see to this one's, unticked,
after the lines it has.

Calendars
---------

``events/entries.py`` decides what goes on a calendar, and every calendar and feed is drawn from it by
``events/cal.py``. There are three audiences: the feed, members (every event shown to them, the canceled ones marked)
and exec (the undecided and hidden events too). Office hours are apart, because there are several every day.

The feed, ``/list/feed.ics``, is the one address for a calendar app, as on production (``docs/plans/calendar-feed.md``).
Each entry's description ends with the link to its page, as an invite's does (``cal.described``), since most calendar
apps hide the URL field. A term, a break or a calendar note has no page of its own, so it gets no link. An app can't sign in, so it has no login: the confirmed events members can see, not tests,
their occurrences shown on calendars, and every meeting, all a year back (``entries.for_feed``). It keeps an event once
it has closed, since one that costs nothing closes minutes after it is reviewed, and drops one that was canceled or
declined. Office hours, WPI's terms and breaks, and calendar notes stay off it. An event whose times aren't known yet is
all day. Anyone with the address can read it.

The *Calendar* page shows the members' calendar, with the Show filter and the partition switch, and its *Subscribe* button
gives the feed's address. The public event list has no *Subscribe*.

Anything shown on a calendar has the ``cal_*`` methods (``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``,
``cal_location``, ``cal_link``, ``cal_guid``), and ``cal_kind``, which of ``cal.KINDS`` it is: an event, a part of one, a
meeting, office hours or an academic date, which takes in calendar notes as well as WPI's terms and breaks (to a reader
they are one thing, though notes are typed and terms are worked out). ``cal.generate_ics`` writes the crews' calendar invites
(``events/invites.py``), meeting invites and notices, and a meeting's calendar file. An event has no calendar file of its
own to download: *Add to my calendar* replaced it.

The members have one calendar, the Calendar page. The menu of its *Events* chip is one list of tick boxes: the stages
(``cal.STAGES``, the status colors, so the menu is the key and the page has no other), occurrences (the kind ``part``),
*Only ones that need a chief* (``lists.needs_chief``) and the side; the chip says the side and the chief box when they
narrow it. *Not confirmed yet* (``cal.UNDECIDED``) is offered only to exec, ticked at first, and ticking it is what has
the feed send ``entries.for_exec``. An old link to a list's calendar (``?status=``) comes back with that list's stage
ticked (``cal.LIST_TICKS``); a list that isn't a stage opens the calendar as it starts. Its feed
(``cal.EverythingCalJsonView``) and the public one send the kinds in ``?show=``, a list such as ``event,part,meeting``.
``cal.offered`` says which kinds and stages a calendar offers a reader and which are on at first (``cal.CALENDARS``: the
members' calendar and the public calendar): on the members' calendar meetings only to who can list them, *Not confirmed
yet* only to exec, and on the public calendar events, their occurrences, meetings and academic dates with public notes, with
no stages to choose. Where there is more than one to choose, the *Meetings* chip has a menu of meeting types
(``cal.meeting_boxes``): a box ``meeting-<id>`` per type with a public name, then ``meeting-other``, all on at first;
the feed marks each meeting's ``meetingType`` and the script hides those unticked. An old ``?show=`` with ``meeting``
and no types ticks them all. The public calendar has the meetings of types with ``public_calendar`` ticked, from today
on, linking nowhere. Office hours are off at first, and the public calendar never has them. The calendar script asks a feed for a month at a time
with every kind the reader may see, keeps it, and does the showing and hiding itself, so every change is drawn at once;
a setup or strike in a month its event isn't in comes with that month too; the months either side are asked for ahead. The month the page opens at and the one either side come with the page itself (``cal.opening``), so its first drawing waits for no request.
It keeps the reader's place: a change to what shows keeps the week at the top where it was, another view opens on the
day in sight (today if it is there), *Week* keeps its hour, and ``?date=`` is that day, so a reload comes back to it.
For that the feed sends both sides of the partition, a film and its occurrences marked ``projection`` (the Projection side of
``models.projection_filter``), says each one's ``stage`` (``cal.stage_of``), and on the members' calendar marks
``needsChief`` the ones that need a crew chief and weren't called off. On the grids, a break or any academic date of more than a day is drawn as a shade over
its days rather than an entry; a list has one entry, on its first day in sight. A note's name links to it for whoever can
change it. The ticks are remembered in the browser for each calendar
(``localStorage``); an address with ``?show=`` wins. The public feed sends plain text, as the members' does, and the
public page's key has only ``cal.PUBLIC_STAGES``, and the public feed sends no other stage or color: an event that
is past Confirmed before it ends stays confirmed there, since its review and its bill are for members. Each entry of the JSON says its ``kind``. An event and its parts share
``together`` (their group's, when the event is in one, so a whole group goes together); a part carries its own name and
its event's, and an event the number of parts it shows on calendars, and its tooltip starts with what it goes with (*One
of 3 occurrences of Spring Musical · In Spring Weekend*). The group's name is left off the public calendar. On the
site's calendars a meeting is named by its type (*Exec meeting*); the ``.ics`` feed and invites keep *LNL Meeting - Exec*.

Old code still here
-------------------

- The django-watson registrations in ``apps.py``. Nothing searches through it; site search is ``data/search.py``.
- The 2012 ``Event`` and its pages (``flow.assigncrew``, ``flow.rmcrew``, ``InternalEventForm``, ``my.hours_mk``). Every
  2012 event is closed, so they matter only when somebody opens an old event.

Known oddities
--------------

- Rentals are not in the price of an event on the old discount system, so an SGA-funded one pays only for its
  one-offs.
- The admin's *History* says who saved an event and when, but an event that is still here can't be put back to an older
  version, because a version holds none of its crew, services or log (``events.admin.EventVersionAdmin``). A group or a
  client can, and an event saved with it is left alone. *Recover deleted* brings back an event with its clients, extras
  and one-offs, and the page says that the rest doesn't come; an event deleted before events had a kind can't come back.

Models
------
``events/models/`` is a package split by subject (``basics``, ``kinds``, ``event``, ``places``, ``calendars``,
``services``, ``clients``, ``crew``, ``files``, ``surveys``, ``calls``). Its ``__init__`` brings every name back, so
import from ``events.models``.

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

.. automodule:: events.edits
    :members:

.. automodule:: events.moving
    :members:

.. automodule:: events.tell
    :members:

.. automodule:: events.signals
    :members:

Making events, and the lists
----------------------------
.. automodule:: events.making
    :members:

.. automodule:: events.lists
    :members:

.. automodule:: events.groups
    :members:

.. automodule:: events.places
    :members:

.. automodule:: events.visibility
    :members:

.. automodule:: events.progress
    :members:

.. automodule:: events.jobs
    :members:

.. automodule:: events.live25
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

.. automodule:: events.reminders
    :members:

Calendar entries
----------------
.. automodule:: events.entries
    :members:

Crew wanted
-----------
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

.. automodule:: events.checkin
    :members:

Clients and the survey
----------------------
.. automodule:: events.clients
    :members:

.. automodule:: events.surveys
    :members:

.. automodule:: events.charts
    :members:

Home
----
.. automodule:: events.home
    :members:

Views
-----
.. automodule:: events.views.access
    :members:

.. automodule:: events.views.steps
    :members:
    :undoc-members:

.. automodule:: events.views.reports
    :members:
    :undoc-members:

.. automodule:: events.views.crew
    :members:
    :undoc-members:

.. automodule:: events.views.documents
    :members:
    :undoc-members:

.. automodule:: events.views.files
    :members:
    :undoc-members:

.. automodule:: events.views.lines
    :members:
    :undoc-members:

.. automodule:: events.views.interest
    :members:
    :undoc-members:

.. automodule:: events.views.groups
    :members:
    :undoc-members:

.. automodule:: events.views.notes
    :members:
    :undoc-members:

.. automodule:: events.views.event_page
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
``events/forms/`` is split the same way (``basics``, ``calendars``, ``clients``, ``steps``, ``event``, ``crew``,
``services``, ``files``, ``surveys``, ``calls``), and ``events.forms`` brings every name back.

.. automodule:: events.forms
    :members:
    :undoc-members:

-----

Terms
-----
.. automodule:: events.terms
    :members:

.. automodule:: events.term_import
    :members:

Office hours
------------
.. automodule:: events.office_hours
    :members:

Calendars
---------
.. automodule:: events.cal
    :members:
