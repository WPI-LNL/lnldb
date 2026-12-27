============================================
Encumber Money Before a Purchase (Treasurer)
============================================

A purchase can take weeks to reach Workday. Until it does, the money looks unspent, and a funding request looks like it
has more left than it really does. An **encumbrance** sets the money aside now: it counts as spent on the funding
request, on the `Balances` tab, until the real Workday line arrives and you match the two up.

Log one whenever you commit to spending money that won't show up in Workday for a while: an order placed, a rental
booked for a show, an invoice on its way.

.. caution::
    **Permission Required:** Create and edit subledger entries

    Officers can add encumbrances. If you do not see `Add encumbrance` at the right of the Finance tabs, your role
    does not allow it.
    Encumbering from Workday's purchase order report also needs permission to import Workday transactions, which
    Officers have too.

-----

Add an Encumbrance
------------------

#. Click `Add encumbrance` at the right of the Finance tabs.
#. Fill in the top of the form:

   - **Description**: what the purchase is. Nobody else will know later.
   - **Receipt or quote**, if you have one.

   There is no date to fill in. The money counts as encumbered from the day you log it until its Workday line arrives,
   so its lines are dated today.

#. Fill in a line for each fund the purchase is charged to. Most purchases need only one. Click `Add a line` for more.

   - **Amount**: what you expect that part to cost. Type it as a positive number.
   - **Description**: leave it blank to use the one at the top, or say what this part is.
   - **Fund** and **Spend category**: as you would settle the purchase. For a funding request, also choose the
     **SGA line**; pick the request in the box above it first to list only its lines. See :doc:`funding-requests`.
   - **Incurred for event**: for gear hired in for a show. Booking a rental is exactly when you know which show it is
     for, so it is worth filling in here.
   - **Project**, if it has one, and **Projection** for Projection spending.

#. Click `Add encumbrance` under the lines.

Each line shows in the `Ledger` with the type *Encumbrance*, and in the *Encumbered* column beside its fund on the
`Balances` tab.

A line is checked the way a queue row is: an SGA line still pending approval, say, stops the form with an amber box.
Fix it, or tick `Save anyway` and say why. When the Workday line arrives and you match it, the entry it becomes carries
the same reason, so you aren't asked again.

If an open encumbrance for the same total looks like the same purchase, the form stops and links to it. Tick `Save
anyway` if it really is a second one.


Encumber Purchase Orders From Workday
-------------------------------------

Anything bought on a Workday purchase order can be encumbered from Workday's own report instead of typed in. The amounts
include each line's share of the order's freight, and the boxes are filled in from the line memo the same way the queue
fills them in.

#. In Workday, run the **Purchase Order Status - CR V2** report for 226-AG for the whole fiscal year, and export it to
   Excel. Run it for the whole year every time: what is already encumbered or charged is recognized and skipped.
#. Click `Import Workday export` at the right of the Finance tabs and drop the file onto the box. You can drop the journal export with it;
   the journal is imported first. Uploading the report needs permission to edit the subledger as well as to import,
   since it encumbers money. Without it, the queue says so and nothing is imported, not even a journal export dropped
   with it: upload the journal export on its own instead.

   A row of the report lnldb can't read (for example a purchase order number longer than 32 characters, which
   means a column was read wrong) is left out, and the page lists it at the top. The rest of the report still
   works.
#. The `Purchase orders` page lists what the report would encumber, under these headings:

   - **New**: open order lines with nothing encumbered yet. Each one is encumbered for what is still to be charged:
     the goods, plus the line's share of freight, tax and other charges, less anything already imported.
   - **Replaces your encumbrance**: an encumbrance you made by hand that looks like this order. Applying it swaps your
     encumbrance's line for the order's lines at the order's amounts, and keeps your fund, SGA line, category and event.
     Check the order is the right one; it is ticked only when one order fits.

     Your encumbrance looks like the order when its amount is within a quarter of the order's, **and** it names the
     order in one of these ways: the supplier's name, the order number, a distinctive word from the order's memo or
     item, or the SGA line the memo names. For the supplier, lnldb looks for the first word of its name that isn't an
     everyday word, so *The Home Depot* is found by "Home", not by "the". Writing the supplier's name in an
     encumbrance's description is the surest way to have it replaced.
   - **Changed in Workday**: order lines already encumbered whose amount Workday changed since the last upload. The
     encumbrance changes by the same amount, so a change you made to it yourself is kept. A line split between funds
     changes in proportion. A line is also listed here when lnldb holds less for it than is still to be charged, for
     example after a credit was settled without going back on the encumbrance; untick it if you lowered it on purpose.
   - **Finished: release what's left**: money still encumbered on lines that won't be charged again: Workday has
     closed the purchase order, or the ledger has charged the line in full. Applying it removes what is still
     encumbered; what was charged stays. A line Workday still expects a charge on isn't ticked.

     An encumbrance you made by hand is listed here too, **not ticked**, when it looks like an order line the
     ledger has already charged: that happens when the charge was settled the ordinary way instead of matched, so
     the purchase is counted twice. lnldb can only tell from the description and amount, so tick it only if it is
     the same purchase.
   - **Needs you**: lines lnldb couldn't fill in well enough to save, with the reason above them. They are not ticked.
     Fill them in and tick them, or leave them.

     A line is also here when its memo names an SGA line the line can't be charged to as it stands, with the reason
     above it:

     * **The SGA line is from another fiscal year.** This happens most with an order from a year you have since
       closed: the encumbrance is dated the first day of the next open year, but the memo still names last year's
       line. Pick the SGA line yourself. If it really is last year's line, tick `Charge another year` under the box first.
     * **The SGA line's request is closed**, or SGA approved nothing on that line. Pick another line.
   - **Charged, then credited back**: lines Workday charged and then credited back, but still holds open. That
     happens when an order is canceled, and also when the supplier will bill again, for example once the delivery is
     received in Workday. They are not ticked: tick them if you expect to pay, or ask procurement to close the
     purchase orders the section lists.

   An encumbrance always stays on the SGA line (funding request or budget) that the memo names, even when the line
   has less left than the order costs. A warning above it says by how much it goes over, so you can change the line
   or charge part of it elsewhere. Charges and credits for the same order line that are still waiting in the queue
   are counted, so a credit you haven't settled yet doesn't look like a shortfall.

   Only charges that reached the journal count. A supplier that ships the wrong thing may bill for it and credit
   the bill, again and again; Workday lists every one of those documents on the order, but each bill and its credit
   cancel out, and a bill that never posted changes nothing. If the journal shows a line charged **more** than it
   was ordered for, nothing is encumbered for it, and a warning under the lists says by how much, since a credit
   should follow.
   A line with a charge still waiting in the queue is left alone until you match the charge: matching it draws on the
   encumbrance, and until then the line looks charged twice.

   If a purchase order with money encumbered isn't in the report at all, or one of its lines is gone, a warning under
   the lists names it. Check
   the report was run for the whole fiscal year.
#. Change any box you need to, untick anything you don't want, and click the button. It says what it will do, for
   example `Encumber $1,100.00 and apply 2 changes`. Nothing is saved until you click it.

   With nothing ticked, or nothing to tick, the button says `Save the purchase orders`. Click it all the same: the
   report's invoice numbers are what match the charges in the queue to their orders.

   Click it once. It grays out while the page works, which can take a few seconds for a long report. If you click
   twice anyway, or apply the same report in two tabs, each line is still encumbered only once: the second click
   finds the lines already encumbered, leaves them alone, and names them in a warning.

   **If a ticked line can't be saved**, nothing is saved. The page comes back with `Fix the lines marked below, or
   untick them`, and the problem in red under each line that has one. Only ticked lines are checked, so a line you
   left unticked never shows an error, even with boxes left empty.

Afterwards, a message for each account compares what Workday still has to charge on the purchase orders in the report
with what lnldb has encumbered for them, and says where they differ: lines left unticked, or a journal export older or
newer than the report. It also gives what is encumbered by hand for things not on a purchase order.

**If you click** `Cancel`, nothing is saved at all, and the next upload of the report shows everything again. **If you
leave a line unticked** and save the rest, that line isn't remembered either: the next upload offers it again. A cut
in Workday's amount comes back unticked, since you left it out once. **If a
line changes somewhere else** (matched in the queue, or edited in another tab) after the page was drawn, it is left
alone and named in a warning, as the page showed it (for example *26000002-PO · line 2*), so upload the report again
to see it.

Each encumbrance is dated the day its purchase order was raised, which is when Workday committed the money, so it counts
in that order's fiscal year however late you upload the report. An order from a year you have closed is dated the first
day of the next open year instead, so a closed year's figures never change. A purchase order's new lines go into one
encumbrance named for the supplier and the order number, with you as the person who added it. When their charges are
imported, the queue finds them for you: see *Charges on a Purchase Order* below.

An encumbrance made from a purchase order shows the order under **In Workday** on its page: its status, and for each
line what was ordered, invoiced and still to be charged, what is encumbered, and whether it has been received and paid,
as of the last report you uploaded. So you can answer "has this been paid?" without opening Workday. In the `Ledger`,
the *Workday ref* column of a line still encumbered names its order line.

.. note::
    Only a funding request number in the memo decides the fund. A memo that ends in a fund's name, such as *Legacy*,
    while Workday's Tracking says SGA Funding Request, goes under **Needs you** with a note saying both, so you choose.


When the Charge Arrives
-----------------------

When the matching line is imported, its row in the queue is tagged `Maybe encumbered`, and `Already encumbered?` above
the row's boxes lists the open encumbrances that could be it, each with what was encumbered, when, and how far it is from
the real amount. An encumbrance with several lines is listed whole, with its lines indented under it.

#. Choose the right one. Nothing is chosen for you, because matching the wrong one charges the wrong budget line.

   - Choose the **whole encumbrance** when this one Workday line is the whole purchase. Each of your lines takes its own
     amount, in the order you wrote them, so the line is divided between the funds the way your lines were. If the
     charge is smaller, the lines it doesn't reach stay encumbered; if it is a little larger, the last line takes the
     difference.
   - Choose **one of its lines** when Workday charged that part on its own.

#. Click `Match & settle`.

The line takes its fund, category, event and funding request line from the encumbrance (you don't fill anything in
again) and its date becomes the date the money actually went out. Its description becomes the Workday memo, as on any
other settled line; the encumbrance keeps its own description for whatever is still encumbered.

.. warning::
    **Don't settle the line the ordinary way** while its encumbrance is open. That records the purchase twice: once as
    encumbered and once as spent, and the funding request looks short by the encumbered amount.

**If the amounts differ:**

- **The charge is smaller** than what was encumbered: the line takes what it needs and the rest stays encumbered, ready
  for the next charge. A rental invoiced in parts works this way.
- **The charge is a little larger** (the encumbrance is short by up to 10% of the charge, unless :doc:`settings` says
  otherwise): the encumbrance stretches to cover it and closes. The extra is charged to the same fund and funding request line as the encumbrance.
- **The charge is a lot larger:** the encumbrance covers only what it was for, and the rest of the line stays in the
  queue for you to settle separately.

Whenever the charge is larger than what was encumbered, by any amount, you get a warning saying how much more it was and
where the extra went, so you can check it was meant.


Charges on a Purchase Order
---------------------------

When a charge's invoice is listed on a purchase order line in the last report you uploaded, and its memo is that line's
memo, lnldb knows exactly which encumbrance it is:

- The row is tagged with the order line, for example `On 26000002-PO · line 2`, and under `Already encumbered?` that
  line's encumbrance is already chosen. Click `Match & settle`.
- At the top of the queue, `Match & settle all` lists every such charge, and matches them all with one click, oldest
  first. Each can still be undone on its own row.
- If you split the order line between funds (two thirds SGA, the rest Legacy) every charge is divided the same way.
- If the report you uploaded is older than the charge, so its invoice isn't listed yet, the order line is offered first
  in the list but not chosen. Check it is the same order, or upload a newer report.
- If the charge was already imported when you encumbered the order, the encumbrance is only for what was still to come.
  Its order line is in the list but not chosen: settle the charge the ordinary way.

**You can't settle a charge the ordinary way** when lnldb has chosen its encumbrance: that would count the purchase
twice,
and saving is refused with a message saying so. If the charge really isn't that encumbrance, tick `Settle anyway` (on
the row, or on the split page) and save again. The entry's history records that you did. `Settle selected` skips such
charges and names them.

**Credits.** A supplier's credit on an order line has `Refund of` filled in with what that line was charged, so its
money goes back to the same fund and SGA line. If the charge it credits was matched to the encumbrance, and Workday
still has the order open, the credit also puts that money back on the encumbrance: the supplier is expected to bill
again. A warning says so. That keeps a supplier who ships the wrong thing, bills, and credits the bill over and over
from wearing the encumbrance away: every bill takes from it and every credit gives back. Undoing the credit takes the
money off the encumbrance again, and so does choosing another purchase on the refund's own page or making it income.


One Encumbrance, Many Workday Lines
-----------------------------------

When one order arrives as many Workday lines, tick each of their rows in the queue, choose the encumbrance (or, for one
with several lines, the line) in the bar at the bottom, and click `Draw selected`. The lines are matched oldest first
until the encumbrance runs out, and the page lists which were covered in full, which only in part, and which it didn't
reach. The last line it reaches can stretch the encumbrance a little, as a single match does. Whenever the lines need
more than was encumbered, the page warns you.


Change or Cancel an Encumbrance
-------------------------------

You never have to match an encumbrance to a Workday line to get rid of it. If the purchase falls through, delete it.

Find it in the `Ledger` (search for its description, or choose the `Encumbrance` type) and open it.

- To cancel **that line**, click `Remove` on its page. The money stops counting as encumbered. If it was the
  encumbrance's only line, the encumbrance is deleted too.
- To change the encumbrance or cancel **all of it**, click its name at the top of the page. There you can change its
  details, add or remove lines, or click `Delete` to cancel the whole purchase.

Either way, lines already matched to Workday are kept.

To undo a match, click `Undo` on the row before it disappears, or, later, open the Workday line and click
`Undo settling`. The line goes back to the queue, and the money goes back on the encumbrance as it was before you matched
it, at what was encumbered rather than what was charged. A warning says that both happened, so check the encumbrance is
still wanted. Removing one matched entry, with `Remove` on its page or the X on the split page, puts its money
back the same way.

The money goes back with its original date. A hand-made encumbrance's line is dated the day you logged it, and a
purchase order's line the day the order was raised, so undoing a match never moves money into another fiscal year. Part
of a purchase order line that comes back on its own is still that order's line, and the next report upload treats it
as one.

`Last Modified: December 25, 2026`
