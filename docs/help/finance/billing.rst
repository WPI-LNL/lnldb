============================
The Billing Page (Treasurer)
============================

Every event LNL bills goes through the same steps: you bill the client, the client sends the worktag to charge, you
create the Internal Service Delivery (ISD) in Workday and record its number, the client approves it and the money
arrives, you mark the bill paid, and you close the event. The Billing page lists every bill at the step it is waiting
on, longest-waiting first, with a button for what comes next.

.. caution::
    **Permission Required:** Send bills and mark event paid

    Officers, and anyone else with this permission, can use the Billing page. Find it under `Finance` > `Billing`, or
    click the `Billing` tab on any finance
    page.

-----

The Stages
----------

The page has one tab for each stage, with the number of bills at it.

=====================  ============================================================  ===============================
Tab                    What it means                                                 What to do
=====================  ============================================================  ===============================
Ready to bill          The VP has reviewed the event for billing, and no bill has    `Bill`, or tick events and
                       been sent. A bill you made but never sent is listed here      `Multi-bill ticked events`, or
                       too, marked *Not sent*.                                       `No bill needed`. For a bill
                                                                                     not sent: `Email client`, or
                                                                                     `Mark sent...`,
                                                                                     `Enter worktag` or
                                                                                     `Mark paid...` without
                                                                                     emailing it.
No bill needed         You decided the event is not billed.                          `Close`, or `Undo`.
Waiting on client      The bill has been emailed or marked sent, and no worktag has  `Email again`, or
                       come back.                                                    `Enter worktag` if the client
                                                                                     replied by email, or
                                                                                     `Mark paid...`.
Create ISD             The client sent the worktag.                                  Create the ISD in Workday, then
                                                                                     type its number and click
                                                                                     `Record ISD`. Or
                                                                                     `Mark paid...`.
Waiting on approval    The ISD is in Workday, waiting for the client to approve it   Settle the payment when it
                       and the money to arrive.                                      arrives, which marks the bill
                                                                                     paid; or `Mark paid...`.
Paid                   The bill is paid, and the event is still open.                `Close`, or tick several and
                                                                                     `Close ticked events`.
=====================  ============================================================  ===============================

Events appear only once they are reviewed for billing, and leave once they are closed. An event in a group appears once
the whole group is reviewed. An event can also be closed from
its own page, which warns and asks why if its bill isn't paid.

The stages are the usual order, not a rule. A bill does not have to be emailed: if you handed it over some other way,
click `Mark sent...` (see *Ready to Bill*), `Enter worktag` when the client sends one, or `Mark paid...` once it is
paid. `Mark paid...` is on every bill not
yet paid, at any stage, so a bill paid by cash or check goes straight to *Paid* from wherever it was.

**Days** is how long a bill has been at its stage:

- *Ready to bill*: since the event was reviewed, or, for a bill not sent, since the bill was made.
- *No bill needed*: since you decided it.
- *Waiting on client*: since the bill was last emailed, or the day you marked it sent if that is later.
- *Create ISD*: since the worktag came in.
- *Waiting on approval*: since the day the ISD was created in Workday.
- *Paid*: since the day it was paid.

When the client sends the worktag through the bill's form, the day comes from the event's history. An event with no
record there, such as one changed outside the site, counts from the day the bill was last sent.

**Owed**, on the *Waiting on client*, *Create ISD* and *Waiting on approval* tabs, is what is still owed on the bill and
for how many days since it was billed. These are the same figures as the *Owed to LNL* report (see :doc:`reports`). A
bill whose payments have all been received shows *Received in full*, with `Mark paid...`. A bill for an event from before
the books start shows a **?**, because its payments were never imported, so what it still owes isn't known.

**Fiscal year.** The fiscal year in the top bar shows only events that started in that year. Each tab says how many
more are in other years, because a show in June is often billed in July. Click the link to see them. The multi-bill list
follows the year and the side too, by its first event.

**Partition.** A purple bar at the left of a row means an event on it is a film. *Projection* shows the films, whatever
services they book; an Event that booked a projection service is Event Production's. A multi-bill counts as Projection
when every event on it does. *Event Production* shows everything else.


Ready to Bill
-------------

This tab has up to four sections:

- **Bills made but never sent.** Click `Email client` to send the bill. If the client already has it, such as one
  you handed over at a meeting or emailed from your own inbox, click `Mark sent...`: give the day and, if you like, how
  it was sent. It moves to *Waiting on client* as an emailed bill does, and its *Last sent* says *Not by email*. Click
  `Change` there to fix the day, or `Mark not sent` on that page to undo it. You can also click `Enter worktag` for
  the worktag the client sent, or `Mark paid...` if they have paid. A day after today, or before the bill was made,
  stops the form; tick `Save anyway` and say why if it's right. `Mark paid...` does the same for a day after today.
- **Bill on its own.** Click `Bill` to make the event's bill, as on the event page. An event in a group has `Bill with
  its group` instead, which opens the group's page: click `Create group bill` there.
- **Bill in bulk.** Events marked to be billed in bulk, grouped by client. Click `Multi-bill these` to start
  a multi-bill with all of one client's events.
- **Canceled, with costs nobody has billed.** A canceled event that LNL spent money on, whatever its year. Click `Bill
  costs` to move it up to be billed. The tab's count leaves these out.

**When the form asks first.** A bill below zero, for an event not reviewed yet or canceled, or for an event that already
has a bill, stops with an amber box. Fix it, or tick `Save anyway` and say why. If the event would charge a client whose
shows SGA normally pays for, the page says so, and you can go on.

A row marked *Also on the paid multi-bill* has an unsent bill of its own as well: open it and delete it if the
multi-bill covered everything.

To put any other set of events on one bill, tick them in either section and click `Multi-bill ticked events`. The new
multi-bill opens with those events already ticked. If one of them is not marked to be billed in bulk, the list widens
to every event that can be billed, so it is still there. If the events are for different clients, the form asks you to
confirm before billing them together. See :doc:`multibills`.


No Bill Needed
--------------

Some reviewed events are never billed. Click `No bill needed` beside the event and choose why:

- **SGA-funded.** SGA pays for the show, and it had no sub-rentals or one-off charges, which are the only things an
  SGA-funded show is charged for.
- **Billing not applicable.**
- **LNL's own event.**
- **Other.** Say why in the note.

An event marked *SGA-funded* that comes to $0 is tagged *SGA-funded, $0* on the *Ready to bill* tab. Its `No bill
needed` button is the main one, and the form opens with *SGA-funded* already chosen, saying why. Nothing is saved until
you click the button.

Events LNL puts on itself, such as its own weekend films, are ticked *LNL's own event* on the event's `Edit` page.
They are
marked *No bill needed* straight away, and reports list them apart from your clients' events.

Most $0 events never wait for you. When an event that comes to $0 is reviewed, the review marks it *No bill needed*
itself, and the site closes it soon after, or once the event is over if it was reviewed early. The same goes for events
that are never billed, such as trainings: they don't appear on the Billing page at all. If one shouldn't have closed,
reopen it from its own page.

An event you mark yourself moves to the *No bill needed* tab, and the site closes it too if it was reviewed after
statuses were added; otherwise it stays there until you close it. Click `Undo` if it should be billed
after all; it goes back to *Ready to bill*. An event with a bill cannot be marked, and an event marked *No bill needed*
cannot be billed or put on a multi-bill until you undo it. On the finance *Events* page it shows as *no bill needed*
rather than *not billed*.


The Client's Worktag
--------------------

The bill's email links to a form where the client sends the worktag and fund to charge. When they use it, the bill
moves to *Create ISD* by itself.

If the client replies by email instead, click `Enter worktag` on the *Waiting on client* tab and type what they sent.
The form starts with the worktag on file for that client from their last bill, if there is one, and says so. Confirm the
worktag with the client for every event, then tick `The client confirmed this worktag`. A multi-bill has no form for the
client, so its worktag is always entered this way.

To go ahead before the client confirms it, leave the box unticked and save. The page stops and asks: tick `Save anyway`
and write one line under **Why**. The Billing page and the event's `Billing` tab then say *Not confirmed* beside the
worktag. When the client does confirm it, open `Enter worktag` or `Change ISD` again, tick the box and save.


Create the ISD
--------------

The *Create ISD* tab shows everything to type into Workday, each with a `Copy` button:

- **Amount**: what the client was billed. If the price has changed since, it says *Now ...*. The ISD should charge what
  the client was billed, unless you send them a new bill first.
- **Worktag** and **fund**: what the client sent, with any comments they wrote. If you entered a worktag on the bill
  and the client then used the form with a different one, it says *Form says ...*: check with the client.
- **Requester**: the event's contact, or for a multi-bill, the client's owner, or its first event's
  contact if the client has none.
- **Memo**: *Lens and Lights services for* and the event's name, or the multi-bill's name. The ingestion queue reads
  the event back out of this memo when the payment arrives, so keep it as it is.

`Bill PDF` opens the invoice. Once the ISD is in Workday, type the number Workday gives it (such as 25000001-ISD; the
digits alone will do) in the box on its row and click `Record ISD`. That records the ISD with the worktag, fund and
amount on the row, dated today, moves the bill to *Waiting on approval*, and stops the client changing the worktag. To
record anything different, such as another amount or an earlier day, click `Change` for the whole form.

An ISD number normally pays one bill, so the page stops on one that is already on another bill. It also stops on a
worktag or an ISD number that doesn't look like Workday's, on a worktag the client hasn't confirmed, and on an ISD
created after today. If it's a typo, fix it.
If it's really what happened (Workday paid two bills with one ISD, say) tick `Save anyway`, write one line under
**Why**, and save. The bill's ISD page then shows *Saved despite a check* with your reason, and it is on the
**Overrides** report.


Waiting on Approval
-------------------

Each row shows the ISD's number and the day it was created. When the money arrives, settle it in the finance queue: see
*When the Money Arrives* below.

`Change ISD` opens the form again. Use it to correct a number, or click `Remove the ISD` there if it was entered by
mistake or canceled in Workday: the bill goes back to *Create ISD*, and the client's form opens again.

Deleting a bill that has an ISD opens the client's form again too, but **it does not cancel the ISD**. The page reminds
you: cancel it in Workday, or record it on the corrected bill.

A bill marked entered into Workday before ISD numbers were recorded shows *not recorded*. Click `Record ISD` to add its
number.

**If a bill changes after its ISD.** Changing a multi-bill's events or charges, or a bill's amount, after its ISD is
recorded warns you first that the ISD will no longer match. Afterwards the bill shows what the ISD charged beside what
the bill now comes to. Change the ISD in Workday, then record the new amount with `Change ISD`.

**If you bill an event again after its ISD.** The new bill needs an ISD of its own, so it starts at *Ready to bill*, or
at *Create ISD* if the client's worktag is still on the event. The client can send a new worktag from its email.


When the Money Arrives
----------------------

The payment comes in a Workday export, and you settle it in the finance queue (see :doc:`import-and-settle`).

- **The queue finds the bill by its ISD number.** The payment names the ISD it pays, such as *Internal Service
  Delivery: 25000001-ISD*. When that number is recorded on a bill, the queue fills in the event, with the caption *ISD
  number recorded on the bill*. For a multi-bill, it fills in `or multi-bill` instead, and each of the bill's events is
  credited with its share. A bill with no ISD number recorded is still found by the event the memo names.
- **One ISD on two bills.** If you recorded the same ISD on two bills, the queue can't tell which one a payment is for,
  so it fills in neither and the row names both. Click `Split` and give each bill its share.
- **Mark the bill paid as you settle.** When the payment covers the bill, the row has a ticked box, *Mark bill paid on*
  the day the money arrived. Click `Settle`, and the bill is marked paid on that day. Untick the box to leave it
  unpaid. If you choose the event yourself and the payment covers its bill, the row says so once it is settled: mark it
  paid from the Billing page. A payment linked to a multi-bill has the same box, *Mark multi-bill paid on*, and so does
  a multi-bill's split page.

**Mark paid...** is for everything else: a check or cash, a bill from before the books start, or a payment settled with
the box unticked. It is on the Billing page, the event's page and the multi-bill's page. It asks for the day the bill was
paid. That starts as the day the last payment arrived when the payments received cover the bill, and as today when they
don't. When they don't, it also asks how the bill was paid, such as *check from the department*. The *Paid* tab shows
what you wrote.

`Mark unpaid`, in the event's *Next step* box or on the multi-bill's page, undoes it. Editing a bill does not change
whether it is paid. Undoing or removing the payment a bill was marked paid from, or linking it to another event, marks
the bill unpaid again when what is left received no longer covers it; a bill marked paid by hand, saying how, is left
alone.

Every change to a bill or a multi-bill (marked paid or unpaid, sent, its worktag or ISD, its charges and total) is
kept in its history, with who made it and when. The site admin shows a bill's history to whoever has the *Can view
billing* permission. No page shows a multi-bill's: it is in the copy of the books (see :doc:`settings`).

The event's contact, whoever submitted it, its crew chiefs and the client's people can see its bills on its page, but
not the buttons that change them, which take the *Send bills and mark event paid* permission.


Multi-bills
-----------

A multi-bill is one row, under its name, with its events listed underneath. It goes through the same stages as a bill
for one event: enter the worktag the client sends back, record the ISD, then settle its payment,
which marks it paid. Its page has the same buttons. An event on a multi-bill is billed there, so it can't also have a
bill of its own: take it off the multi-bill first.


Closing Events
--------------

Closing an event is the last step. It locks the event, so nothing on it can be changed, and takes it off every list.
Reopening it needs the *Reopen a closed, declined, or canceled event* permission, which officers have.

On the *Paid* and *No bill needed* tabs, click `Close` beside an event, or tick several and click `Close ticked
events`. The box at the top of the table ticks every one on the page; a long tab has a hundred to a page. This does exactly what the `Close` button on the event's page
does, recording who closed it and when. Closing a multi-bill's row closes every event on it that is still open.

.. caution::
    **Permission Required:** Lock an event after everything is done.

    Officers have it. Without it, the tabs show no `Close` buttons.

**An event with money still owed asks why.** A bill can be marked paid with less received in Workday than it
was billed for: the money hasn't arrived, or it has arrived and isn't settled yet. The *Paid* tab tags that bill *$...
not received*, and it can't be ticked with the others. Settle the payment in the queue, and it can be closed like any
other. If it was paid some other way that will never reach Workday, click its `Close…`: the page says how much is owed,
and closes the event once you tick `Save anyway` and say why. After that only the *Owed to LNL* report shows the debt. A
bill for an event from before the books start is closed as it is, because its payments were never imported.

**An event that isn't over yet is not closed here**, such as Sunday's showing when its group was reviewed on Saturday.
Closing it would stop its crew checking in. Close it once it's over, or from its own page if you have to.


The Weekly Digest
-----------------

Once a week the site emails you, at lnl-t@wpi.edu, what is ready to bill and the billing that has waited too long:

- **Ready to bill:** every event reviewed and not billed yet, and any bill made and not sent, however long it has
  waited.
- **Waiting on the client** 14 days or more since the bill was last sent, by email or marked sent. Email them again
  from the *Waiting on client* tab: the digest only reminds you, and never emails a client.
- **Waiting on approval** 21 days or more since the ISD was created. Check the ISD in Workday, or ask the client to
  approve it.
- **Ready to close:** events paid, or needing no bill, that are still open: the ten newest, and how many older. Any with money still owed, or that aren't
  over, say so.

Every line links to its event or multi-bill. Every fiscal year counts, and test events are left out. When nothing is on
any of the lists, no email is sent. To change the 14 and 21 days, see :doc:`settings`. The digest is sent on
Mondays at 8 AM.


The Event Page
--------------

The top of an event's `Billing` tab shows a **Next step** box once the event is reviewed. It says which stage the bill
is at and gives the button for the next step, such as `Create bill`, `No bill needed`, `Enter worktag`, `Record ISD` or
`Mark paid...`. It also says how much has been received for the bill so far. The box reads the same stages and figures
as the Billing page.


Where the Old Pages Went
------------------------

The billing pages in the `Events` menu were replaced by the Billing page. Bookmarks to them still work, and open the
matching tab. Their calendars were dropped.

=====================================  =================================================
Old page (Events menu)                 Now
=====================================  =================================================
Events to be Billed                    Billing > Ready to bill
Events to be Billed in Bulk            Billing > Ready to bill, *Bill in bulk*
Events Billed, Pending Payment         Billing > Waiting on client
Events Awaiting Workday Entry          Billing > Create ISD
Events Entered Into Workday            Billing > Waiting on approval
Events Paid                            Billing > Paid
MultiBills                             Billing > `All multi-bills`
=====================================  =================================================

*Pending review* is one of the lists on the `Events` page. The `Mark Entered Into Workday` button the event lists had is
gone: recording the ISD does the same, and keeps its number. The `Mark paid` buttons on the event lists and the event's
bills open the *Mark paid* form, instead of marking the bill paid today.

.. seealso::
    - :doc:`/help/events/create-bill` for making and emailing one event's bill.
    - :doc:`multibills` for billing several events at once.
    - :doc:`reports` for the *Owed to LNL* report, which shows each client's debt with its bill's stage.

`Last Modified: December 25, 2026`
