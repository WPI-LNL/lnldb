===================
Reports (Treasurer)
===================

The `Reports` tab lays the finance app's figures out to print, hand to the board, or open in a spreadsheet. Every
report prints cleanly from the browser and downloads as a CSV file.

.. caution::
    **Permission Required:** View the financial subledger

    Anyone who can see the finance pages can open the reports. The *Funding Request Report Form*'s and the *Budget
    Report Form*'s PDFs have the receipts in them, so downloading them also needs permission to view receipts, which
    Officers have.

-----

The Reports
-----------

======================================  ==================  ===========================================================
Report                                  Covers              Use it for
======================================  ==================  ===========================================================
Income and spending                     a fiscal year, or   What came in, by client type and source, and what went out,
                                        any dates           by spend category, beside the same dates a year earlier.
                                                            The starting point for a budget request. Can be narrowed
                                                            to one fund.
Profit and loss                         a fiscal year       What the club made or lost, beside the year before. A bill
                                                            counts in the year of the bill and SGA's money in the year
                                                            it was spent, whenever either is paid. See below.
Balance sheet                           a fiscal year's     What the club has: cash, what clients owe and what SGA
                                        last day, or today  owes, less what goes back to SGA. See below.
Fund balances                           a fiscal year       Each fund's opening balance, what moved, its closing
                                                            balance and its encumbrances, account by account, adding
                                                            up to Workday's cash. Also what bills not yet paid still
                                                            owe, and what Legacy will have free once they are paid.
Events                                  a fiscal year, or   Every event's billing, payments, costs and margin, grouped
                                        any dates           by type of client, with costs SGA paid for shown apart.
Owed to LNL                             today               What SGA owes on each funding request and each client owes
                                                            on each bill, and for how long: 0-30, 31-60, 61-90 and over
                                                            90 days. Each bill shows its stage, and the
                                                            :doc:`Billing page <billing>` shows the same days.
Funding Request Report Form             one funding         What SGA asks for before it pays a funding request back:
                                        request             every purchase charged to it, line by line, with its
                                                            receipt. Downloads as the PDF to submit. See below.
Budget Report Form                      one budget          SGA's proof of spending for the year's budget: a payment
                                                            request for each line item, with SGA money and group
                                                            funds, the date and the undergraduates who benefited.
                                                            One PDF a line, or all of them in a zip. See below.
Overrides                               everything so far   Every time someone saved past a check, with what the page
                                                            said, why, who and when: those in effect first, then those
                                                            a later save made unnecessary, then Workday lines removed.
                                                            See :doc:`when-things-go-differently`.
======================================  ==================  ===========================================================

Below the reports, the tab also links to the **Ledger** download.


Choosing What a Report Covers
-----------------------------

Reports use the **fiscal year** chosen in the filter bar. The **side** (Event Production, Projection or both) narrows
*Income and spending*, *Events* and *Owed to LNL*; the other reports always show both sides.
While a year is still running, the report covers it up to today and calls it, for example, "FY27 to date".
On the *Events* and *Owed to LNL* reports, `Projection` shows the films and `Event Production` every other event, each
with all its payments and costs, whichever account they went through.

The type of client comes from the client's category. See
:doc:`/help/events/client-categories`.

Reports that can cover any dates have **From** and **To** boxes on the report page. Leave them blank for the whole
fiscal year.

*Term and year comparison* (once *Event activity*) and *Work by client type* (once *Student organizations and
departments*) are under :doc:`Analytics' Reports </help/analytics/reports>`
now. They say what LNL did, whoever paid, where the reports here say what money moved. An old link to one goes there.


Print, Save as PDF, or Download
-------------------------------

- **Print**: click `Print` on the report, or use the browser's own. The page is laid out for paper, with a header
  saying what the report is,
  what it covers and when it was printed.
- **PDF**: print, and choose *Save as PDF* as the printer.
- **Spreadsheet**: click `CSV` on the Reports tab, or the download link on the report. The file opens in Excel with one
  row per line of the report. Amounts are plain numbers with a minus sign below zero, so columns add up. A figure that
  is not known yet, or doesn't apply, is an empty cell.

The **Ledger** downloads too: filter it however you like, and the download has every entry those filters select, with
every column but *Services* and the receipt.


The Funding Request Report Form
-------------------------------

SGA pays a funding request back only after you submit a *Funding Request Report Form*: a breakdown of everything spent
on the request, with a copy of the receipt, invoice or ISD for each purchase. SGA won't fund an item without proof of
purchase. This report puts the breakdown and the receipts together for you from the ledger.

#. Open it from the request's own page (`Report form`), or from the `Reports` tab and pick the request.
#. Read the warnings at the top and fix what you can. Purchases with no receipt are shown in red: click one to open
   its entry and attach the receipt. The report also warns about a receipt that may be a quote, a receipt the PDF
   can't take (an iPhone ``.HEIC`` photo, say), spending on the request still waiting in the queue, and a request
   with no SGA number or approval date.
#. Click `PDF for SGA`. The PDF starts with the breakdown: the request's number, approval date, amount approved and
   total spent, then each line of the request with every purchase charged to it. Then come the receipts, in the
   order the breakdown numbers them, each page labeled with its receipt number.
#. Submit it on myWPI: open the *Student Government Association* page, the `Surveys` tab, then *Funding Request
   Report Form*, and attach the PDF.

**What's counted.** Every purchase charged to one of the request's lines that has reached Workday, with refunds taken
off. Money that is only encumbered isn't on the form, because SGA pays back only what has been spent.

**Where a receipt comes from.** The receipt attached to the purchase's entry. If a purchase was split across two lines
of the request, one receipt on either entry covers both. If the purchase was logged in advance as an encumbrance with
a receipt or quote attached, that file is used, and the report reminds you to check it is a receipt: a quote isn't
proof of purchase.

**Receipt files.** The PDF takes PDFs and JPEG, PNG, GIF, BMP, TIFF and WebP images, with every page of a scan, and
turns phone photos the right way up. Anything else gets a page in its place saying it is submitted as a separate file,
so attach that file to SGA's form yourself, or upload it again as a PDF or JPEG.


The Budget Report Form
----------------------

SGA wants proof of spending for **every line item** of the budget: a *payment request* for each one. **A line with no
payment request is cut from next year's budget.** For each line the form gives what the line was used for, "Expense",
how much SGA money and how much of LNL's own money (*group funds*) was spent, receipts matching those amounts, the date
the money was spent (the last day, if it was spent over several) and how many undergraduates benefited. SGA's
form also asks how each was paid (purchase order, invoice, P-Card and so on); the app leaves that to you.

It isn't known yet whether SGA wants one payment request per line or one per purchase, so the form gives both: each
line's totals, and every purchase under it with its own amounts, date and receipt.

#. Open it from the budget's own page (`Report form`), or from the `Reports` tab and pick the budget.
#. Read the warnings at the top. **Lines with nothing spent on them come first, in red**: SGA will cut them next year.
#. For each line, type how many **Undergraduates** benefited, then click `Save answers`.

#. Click `PDF for SGA` on a line to download that line's payment request: SGA's questions answered, its purchases,
   then its receipts, each page labeled with its number. `Every line's PDF (zip)` at the top downloads them all.
#. Submit each line's request to SGA the way SGA asks.

**Group funds** are the rest of the same Workday line charged to money that carries forward, such as Legacy: if a
$260 purchase was $200 from the budget line and $60 from Legacy, the line shows $200 of SGA money and $60 of group
funds, and the receipt should show $260.

**Receipts** come from the same places as on the Funding Request Report Form, and are numbered line by line, because
each line's PDF stands on its own. A receipt that also covers money charged to something else (another budget line,
a funding request) is flagged, since it won't match the amounts on the form.

The form also warns about purchases with no receipt, lines with no Request ID or no count of undergraduates, spending
past what SGA approved, spending on the budget still in the queue, and money still encumbered.


Keep a Copy
-----------

A report is worked out again every time it is opened, so its figures move when somebody settles a line or corrects an
entry. To keep the figures you handed over:

#. Open the report and pick what it covers.
#. Click `Keep a copy`.

The copy is listed under *Kept copies* on the `Reports` tab, with the day and who kept it. `View` opens it with the
figures as they were that day, and `CSV` downloads the same figures. At the top of the copy, `See the report with today's
figures` opens the report itself. Everyone who can open finance's reports can open the copies. You can delete the ones
you kept, and an Officer can delete any.

A copy has the report's tables, not the headline figures, the warnings or a PDF for SGA. A copy of *Profit and loss* or the
*Balance sheet* also has the notice at its top.


Profit and Loss, and the Balance Sheet
--------------------------------------

Both cover the whole club, Event Production and Projection together, and both are **without depreciation**: gear counts as a
cost in the year it was bought, and what LNL's gear is worth isn't included. A year with a big purchase looks worse than it
was, and the years after it look better. Both say so at the top, in the download and in a kept copy.

*Profit and loss* isn't the same as *Income and spending*, which counts money on the day it moved:

- **Event income** counts when the bill is dated, not when it is paid. The line *Plus the change in what clients owe on bills*
  turns one into the other.
- **Money from SGA** counts when it is spent. Spending on a funding request is income as soon as it is charged, because SGA
  owes it. A budget is income only as it is used, because what is left goes back.
- **Workday lines not settled yet** are a row of their own. Settle them and they join the lines above.

*What is left* on the *Balance sheet* changes by exactly the year's profit. The bottom of both reports says whether they
agree. If they don't, a warning gives both figures; look for imported lines on an account LNLDB doesn't know.

- An account with no Workday balance shows **?**, and so does every total with it. Enter the balance on the *Balances* tab.
- *Paid back by SGA beyond what was spent* usually means that SGA's payment is settled and the spending it paid for is still
  in the queue, or was charged to another fund.
- A payment SGA refused can be written off when you close the year (see :doc:`balances`). It counts as a loss in that year.


Reading a Report
----------------

- **Lines still in the queue aren't in a category or a fund.** *Income and spending* leaves them out and says how many
  there are, and *Fund balances* says how much they come to. *Profit and loss* and the *Balance sheet* count them, on a row
  of their own and in the cash. Settle them first for final figures.
- **Figures are always as they stand today,** except on a kept copy. A closed year's report shows today's figures. *Fund balances* lists at the
  top anything that has changed since the close.
- **Costs SGA pays for aren't LNL's losses.** On the *Events* report, costs paid from a funding request or the SGA
  budget are shown separately and don't reduce an event's margin.
- **$0, ? and the dash mean different things.** $0 is nothing, **?** is not known yet (an account's cash with no
  Workday balance, say) and a gray dash is a figure that doesn't apply to that row. Below zero is in parentheses. See
  *Reading the Figures* in :doc:`overview`.
- **Money going out is in parentheses.** On *Income and spending*, *Money in* plus *Money out* is the Net, and on the
  *Events* report a cost is in parentheses wherever it is shown. The CSV files carry the same signs, as a minus. The
  two forms for SGA keep the figures SGA asks for, as their PDFs do.
- **Fund balances adds up across.** As on the *Balances* tab, *Spent* and *Encumbered* are in parentheses, so
  Opening + Came in + Spent + Transfers is the Closing (*Now*, while the year is open), and that plus Encumbered is what is
  Available.

`Last Modified: December 27, 2026`
