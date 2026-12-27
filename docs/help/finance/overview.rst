===========================
The Finance App (Treasurer)
===========================

The finance app is where the Treasurer keeps LNL's books. Workday says how much money is in each of LNL's accounts; the
finance app records *why* (what each purchase was for, whose money paid for it, which show it belongs to) and from
that works out what each fund holds, what each event made or lost, and what LNL is owed.

This page is the map. The other finance guides each cover one job:

- :doc:`import-and-settle`: every month
- :doc:`encumbrances`: before a purchase shows up in Workday
- :doc:`funding-requests`: SGA funding requests, start to finish
- :doc:`events`: what each show made or lost, and marking bills paid
- :doc:`billing`: every bill at the step it is waiting on, from billing the client to closing the event
- :doc:`multibills`: billing several events at once
- :doc:`balances`: fund balances, Workday balances and closing the year
- :doc:`reports`: reports for the board and for budget requests
- :doc:`settings`: categories, suggestion rules and settings
- :doc:`when-things-go-differently`: saving past a check, and what to do when SGA or Workday does something unusual

.. caution::
    **Permission Required:** View the financial subledger

    The finance pages are for Officers, including the Treasurer. Someone with only the *Send bills and mark event paid*
    permission sees just the `Billing` tab. If you do not see `Finance` in the navigation bar, your role does not
    grant you access.

.. seealso::
    For the reasons behind how the app works, and for webmasters looking after it, see the
    :doc:`finance reference </reference/finance>`.

-----

What It Does, and What It Doesn't
---------------------------------

**Workday is the bank.** It knows to the cent how much each account holds and every line that moved it. It does not
know which of that money is LNL's own and which is SGA's, what SGA still owes, or whether a show made money.

**The finance app explains Workday.** You import Workday's lines, and for each one you say what it was for. Everything
else (balances, what is owed, each event's margin, reports) is worked out from that.

The app keeps to three rules:

- **It never changes Workday.** An imported line can't be edited. If a line is wrong, it is wrong in Workday; what you
  *can* change is the entries you write for it.
- **It never settles anything for you.** It fills in every box it can, and says where each answer came from, but nothing
  is saved until you press the button.
- **It doesn't store totals.** Every balance and report is worked out fresh each time you open the page, so a late
  line imported in August fixes June's figures automatically.


LNL's Accounts and Funds
------------------------

LNL has two Workday accounts:

- **226-AG** is the main club account. Event Production spends from it, event billing is paid into it, and SGA's
  funding request money goes through it.
- **315-AG** is Projection's account. SGA funds it directly every year.

Inside each account, the money belongs to different **funds**, and they behave differently on June 30:

=========================  ========  ==================================================================================
Fund                       Account   What happens at the end of the year
=========================  ========  ==================================================================================
Legacy                     226-AG    **Carries forward.** LNL's own money: event billing and everything else LNL earns.
SGA Budget                 226-AG    **Unspent money goes back to SGA.** Paid in before the year's spending. LNL does
                                     not have an SGA budget yet, as of October 2026.
SGA Funding Request        226-AG    **Paid back after spending.** LNL spends first and SGA reimburses what was actually
                                     spent. Until it does, SGA owes LNL the difference.
SGA Mandatory Transfer     315-AG    **Carries forward.** Projection's yearly allocation from SGA. This is
                                     not a budget so it does not roll back.
=========================  ========  ==================================================================================

The fund an account carries forward (Legacy in 226-AG) is that account's **own money**. It is the figure that
matters most when deciding what LNL can afford.

Every entry is also on one side of the **Event Production / Projection** split. Usually that matches the account, but
not always: when SGA funds a Projection purchase through a funding request, the money comes out of 226-AG but it is
still Projection spending.


Words You'll See
----------------

**Line** (or Workday line)
    One row of a Workday export: a date, an amount, a memo, and Workday's tags.
**Entry**
    Your record of what all or part of a line was for. A line that paid for three different things gets three entries.
**Settling a line**
    Writing entries for it until they add up to the line exactly. A settled line leaves the queue; until then
    its entries are **Pending**.
**The queue**
    Every line that hasn't been settled yet.
**Encumbrance**
    Money set aside for a purchase that Workday hasn't shown yet. It counts as spent until the real line arrives and
    you match the two up.
**Refund**
    Money back for a purchase. It undoes the spending rather than counting as income.
**Funding request** (FR)
    An SGA award for a specific purpose, numbered like ``F.26.86``, with one or more lines to spend against.
**Budget**
    SGA's money for a whole fiscal year, deposited at its start; one a year. Each line has a four-digit Request ID,
    like ``4521``, and is Event Production or Projection. Lines are nested under categories you make.
**Requested / Approved**
    What LNL asked SGA for on a line, and what SGA approved. A blank approved amount (**?**, `Pending SGA Approval`)
    means SGA hasn't decided; **$0** (`Denied`) means SGA said no.
**Spend category**
    LNL's own label for what money was spent on: Consumables, Maintenance and Repair, Event - Sub-Rental, and so on.
    These spend categories are for internal LNL use only. Note that this can, and often does, differ from the
    categories in an FR, since the language used in FRs can be changed to make it more understandable.
**Revenue source**
    What money coming in was, when it isn't billing for an event: an SGA payment, a gift, a sale.
**Project**
    An optional label for spending that belongs to one project, across categories.
**ISD**
    An Internal Service Delivery: one WPI account billing another. LNL's bills to departments, or any other internal
    WPI entity, are paid as ISDs.
**Workday balance**
    What Workday said an account held at the end of a day. You enter these periodically so the app can check itself.
**Books start**
    The first day the finance app keeps books for: always the start of the fiscal year of the oldest line imported.
    It isn't a setting. Import an older export and the books move back to meet it.
**Fiscal year**
    July to June, named for the year it ends in. FY26 is July 1st 2025 to June 30th 2026.


Reading the Figures
-------------------

Every finance page writes figures the same way:

- **A balance below zero, or money going out, is in parentheses**, like ($1,500.00). A figure above zero has none. Where
  figures add up to a total (Revenue, Expenses and Net, or Approved, Spent and Remaining) the money going out is in
  parentheses, so the figures add up as they read.
- **$0**: nothing. The figure is known, and it is zero.
- **?**: not known yet. For example, an account's cash before you have recorded a Workday balance for it.
- **—** (a gray dash): the figure doesn't apply to that row. For example, SGA's budget starts each year empty, so it has
  no opening balance.

Hover over a **?** or a dash to see why. Bills and invoices sent to clients, and the form sent to SGA, write a credit as
*-$25.00* instead, as clients expect to see it.


The Pages
---------

Open `Finance` in the navigation bar, then use the tabs across the top of every finance page:

=============  ========================================================================================================
Tab            Use it to
=============  ========================================================================================================
Dashboard      See the year at a glance: money in and out, spending by category, what each fund holds, what is owed,
               and the events that lost money.
Ledger         Find any entry. Filter, sort, change many at once, or download as a spreadsheet.
Queue          Import Workday exports and settle each new line.
Events         See what each show made or lost, and mark a bill paid.
Billing        See every bill at the step it is waiting on, and do that step.
Balances       See what each fund holds; record Workday balances, move money between funds, and close a year.
Projects       See spending grouped by project.
SGA Funding    Enter SGA funding requests, and see what SGA still owes on each.
Reports        Print or download reports for the board, for SGA and for budget requests.
=============  ========================================================================================================

What clients paid from year to year, by client, by type of client and by service, is in `Analytics`, on its *Money* tab
(see :doc:`/help/analytics/charts`).

**The filter bar** at the top of every list and report it narrows chooses the **fiscal year** and the side: `Event
Production`, `Projection` or both. A page about today (what each fund holds now, and what is owed) says so. A form, or a
page about one record, has no filter bar; your choice is kept for the next list.

**Every page** opens the same way: its title, often with a line of facts under it (the year, a count), on the left,
and what you
can do from it on the right.
A page you reach from another has a link above the title to take you back.

**Long lists** (the queue, the ledger and the multi-bills) are split into pages. The links under the list go to the
first page, the last page or the pages around the one you are on. To jump straight to a page, type its number in the
**Go to page** box and click `Go`. Any search, sort or filter stays as it is.


Your Routine
------------

**Every month** (at a minimum; more often is better)

#. Export the month's lines from Workday and import them, then work the queue until it is empty. See
   :doc:`import-and-settle`.
#. Record Workday's current balance for each account on the `Balances` tab. If the app's figure disagrees, something
   is missing. See :doc:`balances`.

**When you order something that won't reach Workday for a while**: log it as a purchase in advance so the money
counts as spoken for. See :doc:`encumbrances`.

**When SGA approves a funding request**: enter it on the `SGA Funding` tab, with its lines. See :doc:`funding-requests`.

**After a show**: make sure any gear hired in for it is linked to the show, check the `Events` tab, and mark the
bill paid once the payment arrives. See :doc:`events`.

**After June 30**: once June's lines are in, close the fiscal year from the `Balances` tab. See :doc:`balances`.

**For a board meeting or a budget request**: see :doc:`reports`.

.. tip::
    New to the role? Read this page, then :doc:`import-and-settle`. Most of the job is the monthly import, and the queue
    fills in most of each line for you.

`Last Modified: December 27, 2026`
