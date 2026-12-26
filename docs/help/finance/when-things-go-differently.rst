=================================================
When Things Go Differently (Treasurer)
=================================================

SGA and Workday don't always do things the usual way. SGA may never number a request, Workday may pay two bills with
one ISD, or a file may be imported twice. The finance app is built so you can record what really happened yourself,
without waiting for someone to change the code.

There are three kinds of rule:

- **Checks** say how things *normally* go. You can save past one by saying why.
- **Fixed rules** keep the app's own figures adding up. You can't save past one, but each tells you what to do instead,
  and that is always something you can do from a page.
- **Missing boxes**, such as an amount left empty, just need filling in.

-----


Save Anyway
-----------

When a save breaks a check, the page stops and shows an amber box headed *This isn't how it normally goes*, saying
what is unusual. Nothing is saved yet.

- **If it's a typo**, fix it and save again.
- **If it's really what happened**, tick `Save anyway`, write one line under **Why** (for example *SGA never gave
  this request a number*) and save.

The reason is needed: ticking the box without one saves nothing, and the box asks for it. Anyone allowed to make the
change can save past a check. The amber box only offers `Save anyway` once everything marked in red is fixed.

After that:

- The page for that record shows *Saved despite a check* with your reason, your name and the date, so whoever looks
  next knows it was meant.
- You aren't asked again when you edit something else on it. You are if you change the value the check was about.
- If a later change puts it back to normal, the override is marked *no longer needed*.

In the queue, the amber box opens inside the row. The bulk bars have no `Save anyway`: a row that trips one is left
alone and named, so you can save it on its own row with a reason of its own.

**The checks.** On SGA Funding:

- a request number not in SGA's format
- a request number with another year in it
- more than one budget in a year
- a budget's name not saying its year
- an approved amount below what is already spent
- a line with money on it put back to pending
- two budget lines with one Request ID

On entries in the queue, on a line's page and on an entry's page:

- income in a fund its source doesn't pay into
- SGA's money in without its request or budget
- SGA money spent without naming a line
- a line SGA hasn't approved
- SGA's payment in a fund that doesn't draw on it
- a line its fund doesn't draw on

An encumbrance's lines are checked the same way, and so is a new encumbrance that looks like one already open.

In Billing:

- a worktag or ISD number that doesn't look like Workday's
- a worktag the client hasn't confirmed
- an ISD already on another bill
- an ISD created, or a bill sent or paid, after today
- a bill sent before it was made
- a multi-bill fee or discount beyond 100%
- a rental priced below zero
- closing an event with money still owed on it
- a bill or multi-bill below zero
- a bill for an event not reviewed yet, or canceled
- a second bill for an event that has one

On Balances, a transfer naming a fund held in another account.

Four boxes the pages already had are recorded the same way: *Charge a different fiscal year*, the reason for counting
315-AG money on the other side, *Settle anyway* past an open purchase order encumbrance, and *Bill these together*.


The Overrides Report
--------------------

`Reports` › **Overrides** lists every time anyone saved past a check: what it was on, what the page said, why, who and
when. It has three parts: those still in effect, those a later change made unnecessary, and Workday lines that were
removed. Like every report, it downloads as a CSV file. Look through it before the year is closed, or when handing over
to the next Treasurer.


Fixed Rules and What to Do Instead
----------------------------------

======================================================  ===============================================================
Refused                                                 What to do instead
======================================================  ===============================================================
Entries that don't add up to their Workday line         Put the difference on an entry of its own, such as Adjustments.
A refund bigger than what was spent                     Record the rest as income on an entry of its own.
An entry linked to an event and a multi-bill            Pick one: a multi-bill's payment already counts toward each
                                                        of its events.
SGA's payment named on an encumbrance                   Name it on the entry once the Workday line is imported.
A request's type once money is on it                    Move the entries to the other fund first.
A request's or budget line's side once money is on it   `Move to Projection` (or `Move to Event Production`) on the
                                                        request's page, or under the line on the budget's page. See
                                                        below.
A Workday line can't be changed                         If it was imported by mistake, `Remove this line`. See below.
A line with entries can't be deleted                    Move its entries to another line first.
An event on a multi-bill billed on its own              Take it off the multi-bill first.
A multi-bill with payments deleted                      Link the payments to its events first.
A paid bill changed or deleted                          `Mark unpaid` first.
An event marked No bill needed billed                   Undo No bill needed first.
A transfer made by Opening balances or a year-end       Change it on that page, or reopen the year.
close
A transfer dated before the books start                 Use `Opening balances` instead.
======================================================  ===============================================================


Two People Working at Once
--------------------------

Two people can settle, match and bill at the same time. Whoever clicks second waits a moment for the first, and then
works from what the first one left. So a match may take less from an encumbrance than the page showed, and a line the
other person has just settled is refused with `already has entries for its whole amount`.

A page left open can show an old figure. If an encumbrance or an entry was drawn on or changed since you opened its
page, or a line got an entry since you opened it to split it, saving is refused and the message says so. Open the page
again and make the change there.


Remove a Line Imported by Mistake
---------------------------------

A Workday line is Workday's own record, so normally nothing about it changes. But an import can still be wrong: the
wrong file, a line read with its columns shifted, or one imported twice. To take one out, open the line and click
`Remove this line...` at the bottom of the *Workday record* box.

The page lists what goes with it:

- Its entries are removed, the way `Remove` on an entry's page removes one.
- An entry matched from an encumbrance goes back on that encumbrance.
- A bill marked paid from this payment is marked unpaid again if what is left no longer covers it.
- If the line is in a closed year, the page warns that the year's figures will no longer match what was closed.

Say why, and click `Remove this line`. It is listed on the Overrides report under *Workday lines removed*. If Workday
really has the line, the next export that includes it brings it back.

.. note::
    **Permission Required:** importing Workday exports and editing the subledger, plus settling for a line with settled
    entries. A line can't be removed while a refund on another line gives money back to one of its purchases: change
    that refund first.


Move a Request or Budget Line to the Other Side
-----------------------------------------------

Every entry charged to a funding request, and every payment SGA makes for it, takes its side (Event Production or
Projection) from the request. So once money is on a request, its side can't simply be changed in `Edit`. If SGA heard
it as the other kind, click `Move to Projection` (or `Move to Event Production`) on the request's page. For a budget,
each line has its own side: open the line on the budget's page and click `Move this line to ... with its money`.

The page says how many entries move with it. If some are in a closed year, it warns that the year's figures will no
longer match what was closed. If some will then count on the other side from the account they were paid from, which
needs a reason (315-AG money counted as Event Production) your reason below becomes theirs. Say why, and click
`Move to Projection` (or `Move to Event Production`). The request and all its entries move together, and the move is
on the request's page and on the Overrides report.
