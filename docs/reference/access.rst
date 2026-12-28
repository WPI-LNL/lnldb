Access
======

Card access: LNL's access levels in WPI's card access system and who holds each level, why and until when; the bulk
request form, temp IDs and physical temp IDs; and the key rings in the lockbox. It replaces the spreadsheets an
officer kept by hand and the paper lockbox sign-out. What each level opens (the card readers) and what is on each ring
(its keys and seal) are kept in the wiki, not here. The plan is ``docs/plans/access.md``.

The pages are under People, *Access* (``/db/members/access/``).

Nothing is seeded
-----------------

Levels, reasons, physical temp IDs and key rings are entered in the admin, under *Access*. No migration or fixture holds any
of them, so no WPI detail is in the repository.

Levels
------

An **access level** (``AccessLevel``) has its name exactly as WPI's system and reports show it, a short name for pages,
and an order.

Who holds what
--------------

An **access** row (``Access``) is one person on one level (one row per person and level), with:

- its **reasons** (``AccessReason``): Current Exec, Former Exec, Advisor and so on, entered in the admin. Each says how
  an end date is suggested: a set day in the person's graduation year (their class year, May 31 for the reasons there
  were in 2026), a set day next year (Current Exec: February's last day), never, or typed in each time. The day is the
  reason's own month and day, and a reason with a set day can't be saved without its month.
- its **end date**. Left blank on the form, it is worked out from the reasons (``models.suggest_end``): none if any
  reason never ends, otherwise the latest any reason suggests. If none can suggest one (typed in, no class year, or
  already graduated), the form asks for it. It is blank only when a reason never ends, which is the advisor's case;
  students always have one, since WPI requires it.
- its **status**, following the change through the Student Activities Office: *to request*, *requested*, *active*,
  and for taking it away early *to remove*, *removal requested*, *removed*. Taking access away is only for someone
  who leaves an elected or appointed position early, or misuses their access; otherwise access simply ends on its end
  date and shows as *Ended*, with nothing to change.

The Card access page's *Show* switch has *Current* (what is held and hasn't ended, the default), *Ending soon* and
*Ended* (what ran out on its date or was taken away early). The site doesn't know election dates (interim and special
elections make any rule wrong), so *Ending soon* lists access ending in the next two months, for whoever manages access
to see who to renew.

**Add access** (``views.access_new``, ``forms.AddAccessForm``) asks whose first, then lists a row for each level the
person has no row on: a tick, its reasons and its end date, with one status and note for them all. The status is *to
request* or *active* (for access WPI's system already has). *Requested* isn't offered: a row added that way would be
on no request, so no page could mark it done or refused. Under each date is a
button for each reason that can suggest one for this person (such as *Former Exec: May 31, 2032*), which fills the box.
Several levels go in at once, so Current Executive Board and Office Group are ticked together, each with its own
reasons and date. The temp ID level (the one Temp ID settings names) is left out, since temp ID access is given only
through the Temp IDs page; the admin can still repair a row. A level with a reason or date but no tick is pointed out
rather than dropped. The levels the person
already has a row on are listed under the form, to change instead. With no level left to add, the page says whether that
is because the person is on them all or because no levels are set up yet, with a link to add one for whoever may.

Once saved, a row's person and level are fixed. **Change** (``views.access_edit``, ``forms.AccessForm``) takes its
reasons, end date and note, and never its status, which moves on its own; a wrong one is fixed in the admin. On active
access a new end date asks how WPI hears of it: *Send the new date to WPI on the next request* (the default) makes it
*to request*, so it goes on the next bulk file with the new date; *It's already changed in WPI's system* only records
it. Access not sent yet goes with whatever date it has. While access is *requested* the form refuses a new end date,
since WPI was sent the old one and marking the request done records the row's date as WPI's; the request is marked
first.

Each row also keeps **what WPI's system has** (``in_wpi`` and ``wpi_ends``), apart from the date asked for, so a new
end date WPI refuses loses nothing. Saving keeps them in step (``Access.save``): active access is in WPI's system
until its end date, and removed access isn't in it. While a new date waits, the list shows WPI's date under it and
Change says which is which. If WPI refuses the new date, *Refused, drop it* puts the access back to *active* with
WPI's date, and its note says which date was refused and why (``bulk.settle``). Taking it away while a new date waits
asks WPI to remove it, and *Keep access* puts back WPI's date. Migrations 0018 and 0019 add these and fill them in: access
that is active or on its way out starts in WPI's system until its end date.

**Remove access**, in Change's header while the access is active or waiting to be sent, takes it away early and asks why
(``views.access_remove``); the reason goes in its note. Access WPI has becomes *to remove*, for the next request, and
*Keep access* undoes that until it is sent (``views.access_keep``). Access never sent (*to request*) is removed at once,
with nothing to send. Access that had ended and is waiting to go with a new date loses only the new date: it is ended
again, and can still be renewed. ``access/removal.py`` holds these rules, and what is held today is
``Access.objects.held()`` for a list and ``Access.held`` for one row. Every change is kept in its history
(django-reversion).

The bulk request
----------------

The Student Activities Office sends changes to WPI on its bulk request form. *Requests* (``views.request_list``) lists
the access waiting to go: every row *to request* or *to remove*. Tick the ones to send and *Make the request file*
(``bulk.make``) writes the SAO's form, one row each: the WPI ID as nine digits, first and last name, the end date and
the level's full name. The time period and the building, floor, room and reader columns stay empty, since LNL's levels
are set up in WPI's system. A removal is the same row with "Please remove this access level" in red in Notes, and the
day the request is made as its end date. The file copies the look of the SAO's own form, so it doesn't stand out: its
column widths, the bold heading row in gray with the where-it-is columns in blue, each required column's * in red, and
its date format. The WPI ID is a number shown as nine digits, as people type it, rather than text, which Excel marks
with a warning.

Making it moves each ticked row on to *requested* or *removal requested*, and keeps the file (``AccessRequest``, in
the private store since it holds WPI IDs) with who made it and when, and a line per row (``RequestLine``) with the end
date as sent. Someone with no WPI ID on record can't be ticked, and a row sent or changed meanwhile is left out.

When WPI answers, mark each line on the request's page (``bulk.settle``): *Done* makes the access active, or removed;
a refusal needs a reason and one of two answers. *Refused, send again* puts it back to *to request* (or *to remove*)
for the next request. *Refused, drop it* puts the access back to what WPI's system has: active with WPI's end date (a
refused removal or new date), or removed when WPI never had it. Either way its note says what WPI refused and why
(*WPI refused to remove it: ...*). To call off a whole request that never reached WPI, drop each line. Access changed
by hand since it was sent is left as it is, and the page says so. Requests with lines still waiting are listed
first.

Temp IDs
--------

A temp ID is someone's WPI ID added to the loaner level for some dates, usually to crew chief events
(``access/tempids.py``). **Temp ID settings** in the admin (``TempIDSettings``, one row) say which level and reason a
temp ID is, and which officer positions are told of new requests (the President, sometimes the Vice President) and of
approved ones to put in (the Advisor). Positions rather than people, so it follows elections; an interim officer whose
position stands in for one is told in its place (``Officer.acting``). Someone whose account is deactivated is passed
over.

Everyone the access pages tell (about temp IDs, cards and key rings) hears by email, Slack or both, as their crew
notice preference says (``events.tell.tell_always``). Someone who unticked both still gets the email: these aren't
crew notices, and nothing in Preferences says it turns them off.

1. **Asking** (``TempIDRequest``): Active members, officers and alumni ask for themselves; anyone who may approve may
   ask for someone else, who must be an Active member, officer or alum too. The form offers the person's coming events
   as crew chief, leaving out any called off; picking someone else opens it again for them (``?person=``). Ticking
   events fills in From and To with the suggested dates: **Days before the first event** before the first occurrence
   to **Days after the last event** after the last, set in Temp ID settings (7 and 2 to start; ``tempids.suggest``,
   and ``static/js/temp-id-dates.js`` on the page, which leaves a date the person typed alone). A form opened from a
   reminder starts with them filled in, and dates left blank are worked out on saving. Any dates may be given; there
   is no limit, since a person reads every request.
2. **Approving** (``access.approve_tempidrequest``): approve, or decline with a reason the person is told. Approving
   tells the put-in positions and the person.
3. **Putting in** (``access.put_in_tempidrequest``): each approved request is marked *new*, *extend* (with the end date
   now) or *already covered* (``tempids.what_it_does``), from the person's access on the level that is held and not
   past its end. *Mark put in* makes that access, active until the request's end date, or extends it; it never
   shortens it, and access that had ended or been removed starts again (``tempids.put_in``). The person is told.

Who may take each step, and from which status, is ``tempids.may``: the request's page shows a button for each step it
allows, and each press asks it again. A press that comes after someone else's answer changes nothing, and goes back to
the request saying where it stands. Each step also reads the request again with its row locked, so a button pressed
twice at once does its step and tells people once, and an answer that came first wins. When nobody holds the positions
that are told, the message after asking or approving says so.

Crew chiefs are reminded (``access/reminders.py``). A chief is *covered* for an event when, through its last day,
they hold a level in **Levels that need no temp ID** (Current Executive Board) or the temp ID level, with access that
is active or waiting to go in, or have a temp ID asked for or approved, or a physical temp ID out, for all its days. Once
a temp ID is put in, its access is what counts, so one taken away or given an earlier end date stops covering, as a card
does once it is given back or lost. When someone is made
crew chief of a coming event (``access/signals.py``, once per person and event, as the crew notice is), an Active
member, officer or alum who isn't covered is told to ask, with a link to the form with the event ticked. It says when it
would extend a temp ID they have, and when they hold the **Office level** (Office Group), since some events only need
the office. Those who approve see the rest on the Temp IDs page: chiefs of events in the next two months, or not over yet (an event ends with its last part), who aren't
covered, with *Ask for them*. Nothing is sent or listed until the temp ID level is set.

Physical temp IDs
-----------------

Physical temp IDs are for alumni without WPI IDs: a request for an alumnus always asks for one, since they have no
working WPI ID (``tempids.needs_card``). Anyone may tick *I need a physical temp ID*, and the form doesn't check why.
Approving one tells only the person: the approver hands a card over rather
than the Advisor putting it in, so it is listed under *Physical temp IDs to hand over* for those who approve, not under
the approved ones to put in. *Hand over a physical temp ID* picks a stored card (``TempCard``), which goes out to the person, and
finishes the request; it makes no access row, since the card is the access (``tempids.hand_over``). From then on the
request says *Card handed over*, *Card returned* or *Card lost*, from the card's log (``TempIDRequest.stage``).

The **Physical temp IDs** page lists every card, *stored*, *out* (with whom, since when, and the request's end date) or
*lost*, with its last few changes (``TempCardLog``). *Mark returned* puts it back in storage, *Mark lost* says to
email campus card access to have it deactivated, and *Mark found* puts it back and says to have it turned back on
(``tempids.change_card``), with the card's number and WPI ID in the message. Cards are added in the admin, with a
label, their 5-digit **card number** and their 9-digit **WPI ID**, which only officers see: they are on the Physical temp IDs
page, not on a request's page. The admin shows where a card is but can't change it, so every change is logged.

The ``remind-physical-temp-ids`` job (``access/jobs.py``, daily) tells whoever has a card to bring it back once its request's
end date is **Remind about cards after (days)** past (in Temp ID settings), and again every that many days until it is
back. Blank means never.

The asker or the person can withdraw a request until it is put in. Each step only follows the one before it. A request
is seen by its person, its asker and those who approve or put in.

Keys and the lockbox
--------------------

A **key ring** (``KeyRing``) has a label, its **owner** (a person) and an **order**; its keys and seal are in the
wiki. Rings are entered in the admin, by officers, and listed lowest order first everywhere: in the rings to tick, and
on the Keys page after the rings that are out and then any missing at the last box check. A ring with nobody holding
it is in the box. The admin shows who has it but can't change that, so every move is logged.

The **Keys** page lists each ring and where it is; on a phone each ring is one short card with its buttons at the right,
and its reminder only when one is set or you may change it. Anyone with ``access.use_keyring`` can take a ring (they ask
exec first, often in person). *Check out* and *Check in* ask them to tick the other rings they can see in the box, shown
as tiles to tap on a phone (with every other ring out there is nothing to tick, and the form asks for nothing); *Hand
off* asks only who to, since hand-offs happen in an event space or outside, away from the box, and a ring can only be
handed to someone who has it too (``lockbox.move``, ``lockbox.may_hold``; the form, what a check found
missing and the log's table are shared with the radio charger, in ``helpers/moves.py`` and ``partials/_move_log.html``). Each move is a ``BoxEvent`` in the
**lockbox log**, which nobody can edit, not even in the admin; click a ring or a person to narrow it. A ring the page
asked about that should have been in the box and wasn't ticked is marked *Missing* on the page until a later check out
or check in ticks it, and the President's list is emailed (``events.tell.tell_president``, at the address in *Club details*) at each
check that finds one missing. The owner is told when their ring is checked out or handed off, by email or Slack as they
prefer, unless they did it or took it themselves.

The owner sets **Remind after (days)** with *Change* on the page (anyone who can change rings can too). The
``remind-key-rings`` job (``access/jobs.py``, daily) tells the owner who has their ring once it has been out of the box
that many days, and again every that many days until it is checked in, so they can get it back. A hand-off doesn't
restart the count. Nothing is sent while the owner has it, for a ring with no owner, or when it is blank.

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
     - The Physical temp IDs page
   * - ``access.add_tempcard``
     - Add a card in the admin
   * - ``access.change_tempcard``
     - Mark a card returned, lost or found
   * - ``access.use_keyring``
     - The Keys page: check rings out and in and hand them off
   * - ``access.change_keyring``
     - Change rings in the admin, and set any ring's reminder

The Officer group holds them all, and also adds rings in the admin (migrations ``0002``, ``0005``, ``0008`` and
``0010``, and ``fixtures/groups.json``). The Active and Alumni groups hold ``access.use_keyring`` (``0010`` and
``0015``). Asking for a temp ID needs no permission, only the Active, Officer or Alumni role (:doc:`accounts`, "Group roles"). Handing a card
over needs ``access.approve_tempidrequest``. Levels, reasons and Temp ID settings are changed only in the admin, by
officers (migration ``data`` 0033). A level or reason the settings name can't be deleted until they name another. Nor can a reason somebody's
access is held for, or a physical temp ID with a log.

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

-----

Forms
-----
.. automodule:: access.forms
    :members:
    :undoc-members:

-----

Bulk requests
-------------
.. automodule:: access.bulk
    :members:
    :undoc-members:

-----

Temp IDs
--------
.. automodule:: access.tempids
    :members:
    :undoc-members:

-----

Reminders
---------
.. automodule:: access.reminders
    :members:
    :undoc-members:

-----

Lockbox
-------
.. automodule:: access.lockbox
    :members:
    :undoc-members:

-----

Taking access away
------------------
.. automodule:: access.removal
    :members:
    :undoc-members:

-----

Daily jobs
----------
.. automodule:: access.jobs
    :members:
    :undoc-members:
