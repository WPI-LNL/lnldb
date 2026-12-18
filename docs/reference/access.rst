Access
======

Card access: LNL's access levels in WPI's card access system, the card readers each opens, and who holds each level,
why and until when; the bulk request form, temp IDs and physical temp cards; and the key rings in the lockbox. It
replaces the spreadsheets an officer kept by hand and the paper lockbox sign-out. The plan is ``docs/plans/access.md``.

The pages are under People, *Access* (``/db/members/access/``).

Nothing is seeded
-----------------

Levels and reasons are entered in the admin, under *Access*, and readers on the Readers page. No migration or fixture holds any of them, so no WPI detail is in the repository.

Levels and readers
------------------

An **access level** (``AccessLevel``) has its name exactly as WPI's system and reports show it, a short name for pages,
and an order. A level can **also add** another: adding someone to it adds them to that level too, in the same step,
with the reason given there (``also_adds``, ``also_reason``). Current Executive Board is set to also add Office Group
with the reason Former Exec, since the two are added together and differ only in their end dates.

A **reader** (``Reader``) has its code, where it is, its building, its schedule and the levels that open it. WPI's
card access report has no fixed format, so readers are typed in: *Add a reader* and *Change* on the Readers page, with
a tick box for each level. A reader no level opens is listed at the bottom of the page, to give a level or delete in
the admin.

Who holds what
--------------

An **access** row (``Access``) is one person on one level (one row per person and level), with:

- its **reasons** (``AccessReason``): Current Exec, Former Exec, Advisor and so on, entered in the admin. Each says how
  an end date is suggested: May 31 of the person's graduation year (their class year), a set day next year (Current
  Exec: February's last day), never, or typed in each time.
- its **end date**. Left blank on the form, it is worked out from the reasons (``models.suggest_end``): none if any
  reason never ends, otherwise the latest any reason suggests. If none can suggest one (typed in, or no class year), the
  form asks for it. It is blank only when a reason never ends, which is the advisor's case; students always have one,
  since WPI requires it.
- its **status**, following the change through the Student Activities Office: *to request*, *requested*, *active*,
  and for taking it away early *to remove*, *removal requested*, *removed*. Taking access away is only for someone
  who leaves an elected or appointed position early, or misuses their access; otherwise access simply ends on its end
  date and shows as *Ended*, with nothing to change.

The Card access page's *Show* switch has *Current* (what is held and hasn't ended, the default), *Ending soon* and
*Ended* (what ran out on its date or was taken away early). The site doesn't know election dates (interim and special
elections make any rule wrong), so *Ending soon* lists access ending in the next two months, for whoever manages access
to see who to renew.

Once saved, a row's person and level are fixed; change the reasons, end date, status or note. Every change is kept in
its history (django-reversion).

The bulk request
----------------

The Student Activities Office sends changes to WPI on its bulk request form. *Requests* (``views.request_list``) lists
the access waiting to go: every row *to request* or *to remove*. Tick the ones to send and *Make the request file*
(``bulk.make``) writes the SAO's form, one row each: the WPI ID as nine digits, first and last name, the end date and
the level's full name. The time period and the building, floor, room and reader columns stay empty, since LNL's levels
are set up in WPI's system. A removal is the same row with "Please remove this access level" in red in Notes.

Making it moves each ticked row on to *requested* or *removal requested*, and keeps the file (``AccessRequest``, in
the private store since it holds WPI IDs) with who made it and when, and a line per row (``RequestLine``) with the end
date as sent. Someone with no WPI ID on record can't be ticked, and a row sent or changed meanwhile is left out.

When WPI answers, mark each line on the request's page (``bulk.settle``): *Done* makes the access active, or removed;
*Refused* needs a reason, and puts it back to *to request* (or *to remove*) with the reason added to its note. Access
changed by hand since it was sent is left as it is, and the page says so. Requests with lines still waiting are listed
first.

Temp IDs
--------

A temp ID is someone's WPI ID added to the loaner level for some dates, usually to crew chief events
(``access/tempids.py``). **Temp ID settings** in the admin (``TempIDSettings``, one row) say which level and reason a
temp ID is, and which officer positions are told of new requests (the President, sometimes the Vice President) and of
approved ones to put in (the Advisor). Positions rather than people, so it follows elections; an interim officer whose
position stands in for one is told in its place (``Officer.acting``).

1. **Asking** (``TempIDRequest``): Active members and officers ask for themselves; anyone who may approve may ask for
   someone else. The form offers the person's coming events as crew chief. Dates left blank are worked out from the
   ticked events: a week before the first occurrence to two days after the last (``tempids.suggest``). Any dates may be
   given; there is no limit, since a person reads every request.
2. **Approving** (``access.approve_tempidrequest``): approve, or decline with a reason the person is told. Approving
   tells the put-in positions and the person.
3. **Putting in** (``access.put_in_tempidrequest``): each approved request is marked *new*, *extend* (with the end date
   now) or *already covered* (``tempids.what_it_does``), from the person's access on the level that is held and not
   past its end. *Mark put in* makes that access, active until the request's end date, or extends it; it never
   shortens it, and access that had ended or been removed starts again (``tempids.put_in``). The person is told.

Crew chiefs are reminded (``access/reminders.py``). A chief is *covered* for an event when, through its last day,
they hold a level in **Levels that need no temp ID** (Current Executive Board) or the temp ID level, with access that
is held or waiting to go in, or have a temp ID asked for, approved or put in for all its days. When someone is made
crew chief of a coming event (``access/signals.py``, once per person and event, as the crew notice is), an Active
member or officer who isn't covered is told to ask, with a link to the form with the event ticked. It says when it
would extend a temp ID they have, and when they hold the **Office level** (Office Group), since some events only need
the office. Those who approve see the rest on the Temp IDs page: chiefs of events in the next two months who aren't
covered, with *Ask for them*. Nothing is sent or listed until the temp ID level is set.

Physical temp cards
-------------------

A request can ask for a physical card (*I need a physical card*), and one for an alumnus always does, since they have
no working WPI ID (``tempids.needs_card``). Approving one tells only the person: the approver hands a card over rather
than the Advisor putting it in, so it is listed under *Physical cards to hand over* for those who approve, not under
the approved ones to put in. *Hand over a card* picks a stored card (``TempCard``), which goes out to the person, and
finishes the request; it makes no access row, since the card is the access (``tempids.hand_over``).

The **Temp cards** page lists every card, *stored*, *out* (with whom, since when, and the request's end date) or
*lost*, with its last few changes (``TempCardLog``). *Returned* puts it back in storage, *Lost* says to email campus
card access to have it deactivated, and *Found* puts it back and says to have it turned back on
(``tempids.change_card``), with the card's number in the message. Cards are added in the admin, with a label and
their 5-digit **card number**, which only officers see: it is on the Temp cards page, not on a request's page. The admin
shows where a card is but can't change it, so every change is logged.

The ``remind-temp-cards`` job (``access/jobs.py``, daily) emails whoever has a card once its request's end date is
**Remind about cards after (days)** past (in Temp ID settings), and again every that many days until it is back.
Blank means never.

The asker or the person can withdraw a request until it is put in. Each step only follows the one before it. A request
is seen by its person, its asker and those who approve or put in.

Keys and the lockbox
--------------------

A **key ring** (``KeyRing``) has a label, the officer position it belongs to, whether it is sealed and its seal's serial
number, and its keys (``Key``: key code, issue number and what it opens). Rings and keys are entered in the admin, by
officers. A ring with nobody holding it is in the box. The admin shows who has it but can't change that, so every move
is logged.

The **Keys** page lists each ring, where it is and its keys. Any Active member can take a ring (they ask exec first,
often in person): *Check out*, *Check in* and *Hand off* each ask them to tick the other rings they can see in the box,
and for a sealed ring checked in, that its seal is there (``lockbox.move``). Each move is a ``BoxEvent`` in the
**lockbox log**, which nobody can edit, not even in the admin; click a ring or a person to narrow it. A ring that should
have been in the box and wasn't ticked is marked *Missing* on the page until it is ticked again, and exec are told by
email, as they are of a seal that wasn't there. The ring's officer (``Officer.acting``, so an interim officer in their
place) is told when it is checked out or handed off, by email or Slack as they prefer, unless they did it or took it
themselves.

Each ring's officer sets **Remind after (days)** with *Change* on the page (anyone who can change rings can too). The
``remind-key-rings`` job (``access/jobs.py``, daily) emails whoever has the ring once it has been out of the box that
many days, and again every that many days until it is checked in. A hand-off doesn't restart the count, so a ring passed
around still comes back. Nobody is reminded about a ring their own position owns. Blank means never.

Who can do what
---------------

.. list-table::
   :header-rows: 1

   * - Permission
     - What it allows
   * - ``access.view_access``
     - The Card access page
   * - ``access.add_access``
     - Add access
   * - ``access.change_access``
     - Change access, see each person's WPI ID on the lists, and make, download and mark bulk requests
   * - ``access.approve_tempidrequest``
     - Approve or decline temp IDs, see every request, and ask for someone else
   * - ``access.put_in_tempidrequest``
     - See approved temp IDs and mark them put in
   * - ``access.view_tempcard``
     - The Temp cards page
   * - ``access.add_tempcard``
     - Add a card in the admin
   * - ``access.change_tempcard``
     - Mark a card returned, lost or found
   * - ``access.use_keyring``
     - The Keys page: check rings out and in and hand them off
   * - ``access.change_keyring``
     - Change rings and their keys in the admin, and set any ring's reminder
   * - ``access.view_reader``
     - The Readers page
   * - ``access.change_reader``
     - Add and change readers

The Officer group holds them all, and also adds rings and keys in the admin (migrations ``0002``, ``0005``, ``0008`` and
``0010``, and ``fixtures/groups.json``). The Active group holds ``access.use_keyring`` (``0010``). Asking for a temp ID
needs no permission, only being in the Active, Officer or Alumni group. Handing a card over needs
``access.approve_tempidrequest``. Levels and reasons are changed only
in the admin, by superusers.

Models
------
.. automodule:: access.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: access.views
    :members:
    :undoc-members:
