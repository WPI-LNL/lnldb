Finance
=======

The financial subledger. It sits between Workday, which knows how much money
LNL has, and lnldb, which knows *why*.

The module never invents financial data. It ingests Workday journal exports
verbatim, then lets the Treasurer attach internal meaning to each line by
linking it to what lnldb already holds (events, funding requests and project
tags) and to the fund whose money it was.

Start here
----------

This page is for whoever looks after the finance app: usually the webmaster,
and any Treasurer who wants to know *why* a figure is what it is. This first
part is the map: what the app is for, how money moves through it, the words
it uses, which page does what and where the code for each piece lives. Every
part after it takes one area in depth and explains the decisions inside it,
many of which were made after the obvious approach went wrong on real data.

For the steps rather than the reasons (importing an export, working the
queue, closing a year) see the Treasurer's guide, starting at
:doc:`/help/finance/overview`.

What the app is for
~~~~~~~~~~~~~~~~~~~

LNL's money sits in two WPI accounts in Workday: **226-AG**, the club account
Event Production works from, and **315-AG**, which SGA funds directly for
Projection. Workday is the system of record. It knows to the cent what each
account holds and every line that moved it, but it cannot answer what a
Treasurer gets asked:

* How much of the money is LNL's own, and how much is SGA's?
* What does SGA still owe on each funding request, and which client has not
  paid?
* Did the show with the $20,000 video wall make money or lose it?

lnldb already knows the events, the clients, the bills and the funding
requests. The finance app joins the two: it imports Workday's lines exactly as
exported, the Treasurer says what each one was for, and every figure is worked
out from those two things.

How money moves through it
~~~~~~~~~~~~~~~~~~~~~~~~~~

::

    Workday: Find Journal Lines for one account, exported as .xlsx or .csv
        |
        |  Import Workday export (tab row)           finance.importers
        v
    Bank lines (WorkdayTransaction), every one of them
        |  never edited after import
        v
    The queue: every line not yet settled           finance.views.ingest
        |  boxes arrive filled in wherever the        finance.suggestions
        |  export states the answer; a person
        |  checks them and presses Settle
        v
    Entries (ParsedTransaction): how much, which fund, which spend category
    or event, which funding request, which project
        |
        +--> Ledger, Projects, Funding    every entry, filtered and summed
        +--> Balances                     what each fund holds   finance.balances
        +--> Events                       what each show made    finance.calculators
        +--> Dashboard, Reports                                  finance.calculators
                                                                 finance.reports

Three rules hold everywhere, and most of the design follows from them.

**Workday's lines are never edited.** A bank line is written by the importer,
or by importing a books file, and the model refuses updates and deletes. If a line is
wrong, it is wrong in Workday. What LNL decides about a line lives in its
entries, which can be changed or undone freely.

**Nothing that can be worked out is stored.** Fund balances, what SGA owes,
each event's margin and the reports are all worked out from the lines and
entries whenever a page asks. A June purchase imported in August corrects last
year's closing balance and this year's opening at once. The only figures
anybody types are ones nothing else knows: what Workday said an account held on
a day, an opening split, a transfer between funds.

**Nothing is settled without a person.** The queue fills in every box the export
answers, and says which column each answer came from, but a person presses the
button. A guess is only ever offered as a chip to click; see *Lookups and
guesses*.

Words used throughout
~~~~~~~~~~~~~~~~~~~~~

========================  ============================================  ===============================
Word                      Means                                         In the code
========================  ============================================  ===============================
Bank line, Workday line   One row of a Workday export: a date, an       ``WorkdayTransaction``
                          amount, a memo and the worktags
Entry, slice              LNL's account of all or part of a bank line:  ``ParsedTransaction``
                          what the money paid for or came from. One
                          line can carry several
Settling                  Writing entries against a line until they     ``views.ingest.reconcile``,
                          add up to it exactly, then marking them       ``WorkdayTransaction.settle``
                          Settled, in one click. The UI never says
                          filed, allocated or reconciled
The queue                 Every line that is not settled, however old   ``WorkdayTransactionQuerySet``
                                                                        ``.unreconciled``
Encumbrance               Money set aside for a purchase Workday has    An ``Encumbrance``; each of its
                          not shown yet, drawn down when it does. One   lines is a ``ParsedTransaction``
                          or more lines, each on its own fund           with no ``parent_transaction``;
                                                                        ``finance.encumbrances``
Purchase order (PO)       A Workday order to a supplier, from the       ``PurchaseOrder``,
                          Purchase Order Status report. Its open lines  ``PurchaseOrderLine``,
                          are proposed as encumbrances                  ``finance.purchase_orders``
Refund                    Money back for a purchase. It un-spends       ``refund_of``
                          rather than earning
Account, org code         226-AG or 315-AG, read from Workday's         ``PartitionCode``
                          Student Organization worktag
Partition                 Event Production or Projection: which         ``is_projection``
                          activity an entry was for, whichever
                          account paid
Fund                      Whose money it is, inside an account:         ``FundSource``,
                          Legacy, SGA Budget, SGA Funding Request,      ``FundBehaviour``
                          SGA Mandatory Transfer
Own money                 The fund an account carries forward:          ``account_own_funds``
                          Legacy in 226-AG, the mandatory transfer in
                          315-AG
Funding request (FR)      An SGA award for a purpose, numbered like     ``FundingRequest``,
                          F.26.86, with lines LNL spends against. SGA   ``FRLineItem``
                          pays the spending back afterwards
Budget                    SGA's money for a fiscal year, one a year,    ``FundingRequest``
                          deposited at its start. Each line has a       (``kind='budget'``),
                          four-digit Request ID and its own side,       ``BudgetCategory``
                          nested under categories the Treasurer makes
Requested / Approved      What LNL asked for on a line, and what SGA    ``FRLineItem.amount_requested``,
                          approved. A blank approved amount is SGA      ``.amount_awarded``
                          not having decided; $0 is a line denied
Revenue source            What income that is not event billing was:    ``RevenueSource``
                          an SGA payment, a gift, a sale
Spend category            LNL's own category for spending               ``SpendCategory``
Pass-through, sub-rental  Gear hired in for one show, whose cost        ``SpendCategory``
                          belongs to that event                         ``.is_event_passthrough``
Project tag               An optional grouping across categories, in a  ``ProjectTag``
                          tree
Books start               The first day the ledger counts: the start    ``books_start_date``
                          of the fiscal year of the oldest line. Never
                          set by hand
Workday balance           What Workday said an account held at the end  ``BalanceCheckpoint``
                          of a day
Transfer                  Money moved between two funds in one          ``FundTransfer``
                          account. No cash moves
Closing a year            Recording June 30's balances and squaring     ``FiscalYearClose``
                          what cannot carry forward. Locks nothing
Lookup, guess             An answer the export states, which fills the  ``Suggestion.source``
                          box; our own reading, offered as a chip
ISD                       Internal Service Delivery: WPI billing WPI.   ``WorkdayTransaction``
                          LNL's event bills arrive as ISDs              ``.document_type``
Bill                      What LNL asked a client to pay for one event  ``Billing``
Multi-bill                One bill covering several events              ``MultiBilling``
Multi-bill charge         A line on a multi-bill other than an event:   ``MultiBillingCharge``
                          a one-off, a sub-rental, or a percentage
Stage                     Where a bill stands: Ready to bill, No bill   ``finance.billing``
                          needed, Waiting on client, Create ISD,
                          Waiting on approval, Paid
ISD number                The number Workday gives an Internal Service  ``ISDRecord.isd_number``
                          Delivery: digits, then -ISD. The payment
                          carries the same number
No bill needed            The decision that a reviewed event is not     ``NoBillNeeded``
                          billed, and why. The Treasurer's, or made by
                          the review of an event that comes to $0
                          or by ticking *LNL's own event*
Fiscal year               July to June, named for the year it ends:     ``fiscal_year_for``
                          FY26 is July 2025 to June 2026
========================  ============================================  ===============================

The pages
~~~~~~~~~

Every page is under ``/db/finance/``. Looking needs ``view_subledger`` (the
*SGA Funding* tab needs ``view_fundingrequest`` as well); the last
column is what changing anything there needs besides. Every page is a tab across the
top of the others, and the site's *Finance* menu lists the same pages in the
same order, to the same people. The *Queue* tab is the exception: the page
opens for anyone who can look, but the tab is shown only to those who can
edit, and someone who may import but not edit reaches it through *Import
Workday export*. Under the tabs are *Import Workday export*, for
whoever can import, which opens the queue with its import panel unfolded
(``?import=1``), and *Add encumbrance*, for whoever can edit the subledger.

===========  ==============  ===============================================  ==========================
Tab          URL             What it is for                                   To change anything
===========  ==============  ===============================================  ==========================
Dashboard    (the root)      The year at a glance; see *Dashboard metrics*
Ledger       ``ledger/``     Every entry: filtered, sorted, edited in bulk,   ``edit_subledger``
                             downloaded as CSV
Queue        ``queue/``      Importing exports and settling each new line     ``edit_subledger``;
                                                                              importing needs
                                                                              ``import_workdaytransaction``
Events       ``events/``     What each show made or lost, and *Mark paid*     ``events.bill_event``, for
                             for a bill paid in full                          *Mark paid*
Billing      ``billing/``    Every bill by the stage it is at; see *Billing   ``events.bill_event``, to
                             stages*                                          look as well; closing
                                                                              events also needs
                                                                              ``events.close_event``
Balances     ``balances/``   What each fund holds; Workday balances,          ``edit_subledger``; closing
                             transfers, opening balances, closing a year      needs ``close_fiscalyear``
Projects     ``projects/``   Spending by project tag                          ``manage_projecttag``
SGA Funding  ``funding/``    Funding requests and budgets: what SGA owes,     ``manage_fundingrequest``
                             each one's lines and burndown, and *Add* at
                             the right of the tabs for either
Reports      ``reports/``    Nine reports to print or download
===========  ==============  ===============================================  ==========================

Among the pages reached from those: one bank line
(``transaction/<pk>/``, with its split form and undo), one entry
(``entry/<pk>/``, with its receipt and audit trail), and *Add encumbrance*
(``encumbrance/new/``; an existing one is changed at ``encumbrance/<pk>/`` and
deleted at ``encumbrance/<pk>/delete/``). Uploading Workday's purchase order report
opens *Purchase orders* (``queue/upload/purchase-orders/``), where its proposed
encumbrances are checked and applied; it needs ``edit_subledger`` as well as
``import_workdaytransaction``. Outside the app, an event's *Billing* tab shows that
event's figures, and the Django admin's *Finance lists and settings* section holds
everything in *What is editable without a deploy*.

The billing pages are under ``billing/``:

* ``billing/``: the Billing page, every bill by the stage it is at, one tab per
  stage. It replaced the events app's six billing lists; see *Billing stages*.
  ``billing/close/`` closes the events on its *Paid* and *No bill needed*
  tabs.
* ``billing/event/<event>/``: creating, editing, deleting and emailing one
  event's bill, which moved here from the events app with the bills and still
  behave as they did there; marking it sent some other way (``<pk>/sent/``);
  marking it paid or unpaid (``<pk>/paid/``, ``<pk>/unpaid/``); recording the worktag and the ISD the bill is charged to
  (``<pk>/worktag/``, ``<pk>/isd/``); and deciding the event needs no bill
  (``no-bill-needed/``), or undoing that. They are reached from the event's own page and
  from the Billing page.
* ``billing/multibills/``: the multi-bill list, which the Billing page links
  to. Each multi-bill has its own page (``billing/multibills/<pk>/``), from
  which it is edited, given charges of its own, emailed or marked sent, given its
  worktag and ISD, marked paid or unpaid, and drawn as an invoice; see *Multi-bills*.

They need ``events.bill_event``, which Officers hold, not ``view_subledger``.
The invoice needs ``events.view_event_billing``. The client's worktag form is
not one of them: it stays in the events app, because every bill email ever sent
links to it there. Whoever sends it is recorded on the event, and isn't added to
the client's people.

Where the code is
~~~~~~~~~~~~~~~~~

===========================================  ===========================================================
Where                                        What it holds
===========================================  ===========================================================
:mod:`finance.models`                        Every table, the accounting rules, the fiscal year and
                                             money helpers, and the cached settings. A package split by
                                             subject (``basics``, ``vocabularies``, ``projects``,
                                             ``funding``, ``workday``, ``ledger``, ``balances``,
                                             ``bills``, ``records``); its ``__init__`` brings every
                                             name back, so import from ``finance.models``
:mod:`finance.importers`                     Reading a Workday export into bank lines, and telling a
                                             journal export from the purchase order report
:mod:`finance.purchase_orders`               The purchase order report: what it would encumber or
                                             change, and applying that; see *Encumbrances from purchase orders*
:mod:`finance.suggestions`                   What the queue fills in, and what it only offers
:mod:`finance.forms`                         Every form, and the rules that remove a field rather than
                                             validate it. A package split by subject (``fields``,
                                             ``uploads``, ``entries``, ``encumbrances``, ``splits``,
                                             ``bulk``, ``funding``, ``balances``); its ``__init__``
                                             brings every name back, so import from ``finance.forms``
:mod:`finance.billing`                       The stage each bill is at, which everything that shows a stage
                                             reads; see *Billing stages*
:mod:`finance.checks`                        The rules that can be saved past with a reason, and recording
                                             it; see *Checks, fixed rules and overrides*
:mod:`finance.corrections`                   Removing a line imported by mistake, and moving a request or
                                             budget line to the other side with its money
:mod:`finance.encumbrances`                  What settling a bank line does to an encumbrance
:mod:`finance.billing_forms`                 The bill and multi-bill forms, moved from the events app
                                             with the bills; see *The bills moved here from the events
                                             app*
:mod:`finance.calculators`                   The dashboard's figures, each event's figures, and what
                                             SGA and clients owe
:mod:`finance.balances`                      Each fund's balance and each account's cash, on any day
:mod:`finance.reports`                       The reports, as data one template draws and one function
                                             writes as CSV
:mod:`finance.frrf`                          The Funding Request Report Form: a request's purchases, the
                                             receipt behind each, and the PDF for SGA
:mod:`finance.brf`                           The Budget Report Form: each budget line's payment request,
                                             one PDF a line and a zip of them all
:mod:`finance.multibill_invoice`             A multi-bill's invoice: what it draws, what it comes to,
                                             and the PDF
:mod:`finance.activity`                      What LNL's work was worth, priced from the events app
:mod:`finance.downloads`                     Sending a report as a file, which analytics uses too
:mod:`finance.filters`                       The filter bar: fiscal year and partition
:mod:`finance.locks`                         One change to the books at a time; see *Two people at once*
``finance/views/``                           One module per tab (*SGA Funding* is in ``projects``), plus
                                             ``detail`` for the line and entry pages, ``billing`` for
                                             the bill and multi-bill pages, ``corrections`` for
                                             removing a line and moving a request's side, and
                                             ``shared`` for what they all use
:mod:`finance.lookups`                       The event autocomplete
:mod:`finance.admin`, :mod:`finance.apps`    The admin, and the signals that drop cached settings
``finance/books/``                           The books file: what is in it and the figures an import is
                                             checked against (``format``), writing one
                                             (``export``), reading one back (``load``) and bringing an
                                             older one up to date (``upgrades``); see *The books file*
``finance/management/commands/``             The billing digest, the books file and development tools; see
                                             *Management commands*
``finance/jobs.py``                          When the weekly billing digest runs
``finance/tests/``                           The test suite; its map is :mod:`finance.tests`
``site_tmpl/finance/``                       The templates, whose comments explain the layout choices
``static/js/``, ``static/css/finance.css``   ``queue.js``, ``routing.js``, ``split.js``,
                                             ``encumbrance.js``, ``fr_lines.js``, ``budget.js``,
                                             ``ledger.js``, ``charts.js``, ``po_review.js``,
                                             ``billing.js``
``fixtures/groups.json``                     Who holds the finance permissions
===========================================  ===========================================================

Page layout
~~~~~~~~~~~

Every page extends ``finance/base_finance.html``, which draws the fiscal year and the
side as a strip joined to finance's tab row, over the title (``area_bar``). A form, or a
page about one record, empties that block: neither choice changes anything there, and both
are remembered for the next list. A page only one of them narrows empties the other's
block, ``area_year`` or ``area_side``: a fund's balance has no side, and what is owed to
LNL is always as of today. The billing pages extend ``finance/base_billing.html``, the same page
without the read-only line: they take the events app's *Bill event* permission, so
whoever reaches one may change it. A page fills in the header's blocks like any other page of the site
("Page headers" in ``docs/develop/front-end.rst``): ``page_back`` is the way back
from a record or a form, ``page_title`` the title, ``page_actions`` the buttons on
the right, and ``page`` everything below. ``page_sub`` is a line under the title
for facts about this period or record, such as its date and amount. It
never says what the page is for: a tab has no ``page_sub`` unless it has a fact to
give. How a page works goes in the help pages, or, if it has to be on the page,
folded away in a ``fin-howto`` ``<details>`` so the page opens on its figures. A
page with its own printed heading sets ``page_head_class`` to ``d-print-none``.

Panels, stat tiles, tables, tags, empty states and the gray dash are the site's
("Shared pieces" in ``docs/develop/front-end.rst``). ``finance.css`` holds only what
no other page has, under names that start ``fin-``.

A button's size comes from where it sits, in ``lnl-theme.css`` for the whole
site, not from a class: 30px by default, and 24px in a table row, a card header
or an alert. So ``btn-sm`` has no place in these templates, nor
``form-control-sm``: a field is 30px like a standard button. On a touch screen
all of them grow by themselves ("On a touch screen" in
``docs/develop/front-end.rst``), so a page sets no size of its own.

Gold (``btn-primary``) is the one main action of a group, gray (``btn-outline-secondary``)
any other action, a link the quiet ones, and solid red is the last step of a
delete. A page that is one form is an ``lnl-form-page`` with no card, and its
buttons are in an ``lnl-form-actions`` row in the site's order: the main one
first, at the left, then *Cancel*, then *Remove* as a red link. A form titles itself with the
words of the button that opened it (*Add bill*, *Mark paid*) and its way back names the page it
came from (``finance.views.billing._way_back``), so the record is under the title unless the way
back names it. The tab of a record or a form says whose it is (``title_of``). A list's search and menus are the
site's ``lnl-filters``, over the table they narrow. A row of a table is removed with an X, class ``lnl-x``, in a column with
no heading. A form's table of lines uses the site's X and *Add* button
(``partials/_row_remove.html``, ``partials/_row_add.html`` and
``js/formset_rows.js``; see "Tables of lines" in ``docs/develop/front-end.rst``).
Icons come from Bootstrap Icons (``<i class="bi
bi-NAME">``), and each meaning has one: ``plus-lg`` to add, ``pencil`` to edit,
``download`` to download, ``file-earmark`` for a PDF or form, ``bookmark`` for an
encumbrance, ``scissors`` to split, and ``lock`` for anything locked, closed or
read-only. Run
``tools/icon_font.py`` after using an icon the site has not used before.

A page's own script goes in its ``finalsay`` block, through ``{% asset %}`` and with
``defer``, and Chart.js is loaded only where there is a chart. ``{% asset %}``
(:func:`finance.templatetags.finance_extras.asset`) gives a file an address that
changes when the file does, so a browser never runs an old copy.

A bar on the page takes its colors from the charts. A burndown uses those of
*Money in vs money out*, ``--lnl-alert-strong`` for spent and ``--lnl-ok-strong``
for what is left, and the darker ``--lnl-alert`` when it is overspent. Every bar
is ``--fin-bar-height`` tall.

The colors and type sizes are the site's tokens, set at the top of
``lnl-theme.css``, the colors once for each mode. A page's white surfaces are
``--lnl-surface``, never a written ``#fff``. Any color that carries words clears
4.5:1 against what it sits on, in both modes, and ``--lnl-faint`` is for marks,
never words. A Projection row has the class ``lnl-row-projection``, the
site's thin purple bar, and the partition switch is the site's ``lnl-partition`` (``DESIGN.md``, "The two sides").
Spacing that a component does not set itself uses Bootstrap's utilities (``mt-2``,
``mb-3``); inline styles are left only for what a script toggles or a
value decides.

How it was built
~~~~~~~~~~~~~~~~

The app arrived in stages, and the order explains some of its shape. The first
release was the ledger, the queue, funding requests, project tags,
encumbrances and the dashboard. Five later stages each answered one of the
Treasurer's questions:

1. **Costs that belong to one event**: linking spending to a show, and the
   *Events* page.
2. **Fund balances and the year end**: the *Balances* page, Workday balances,
   transfers and closing a year.
3. **Where income comes from and what LNL is owed**: revenue sources that
   decide the fund, SGA's payments tied to their request, multi-bills, and
   *Mark bill paid*.
4. **Reports**, and the two reports priced from the events app, which analytics
   has now (*What the work was worth*).
5. **Older exports**: importing Workday lines from earlier years, every one settled by hand.

The stages were built through forty-one migrations, all against one
development database, and none of them had ever run anywhere else. They were
collapsed twice before the app was first deployed, into four, and the rest have
been added since:

==========================================  ======================================================
Migration                                   What it does
==========================================  ======================================================
``0001_initial``                            The tables of the ledger, the queue, funds and
                                            funding requests
``0002_seed_reference_data``                What a new install starts with: spend categories,
                                            funds and how each behaves at year end, revenue
                                            sources and the fund each goes into, account codes,
                                            suggestion rules and the settings row
``0003_bills_from_events``                  Takes the bills over from the events app; see *The
                                            bills moved here from the events app*
``0004_…_squashed_0021_…`` (see below)      Every schema change since: billing, encumbrances,
                                            revenue sources, the SGA paperwork, and the forecast's
                                            removal
``0005_sga_budgets``                        SGA budgets: a request's kind, budget categories,
                                            requested and approved on every line, a budget line's
                                            Request ID, side and undergraduates,
                                            ``FundSource.draws_on`` in place of the yes/no
                                            ``requires_funding_request``, and no project on a line
``0006_officer_finance_permissions``        Gives the Officer group the finance permissions on a
                                            database that already has the group; see *Who holds
                                            them*
``0007_held_before_match``                  What an encumbrance line held before the charge that
                                            finished it, for undoing that charge
``0008_purchase_orders``                    Workday's purchase orders and their lines, and the
                                            PO an encumbrance and each of its lines is for; see
                                            *Encumbrances from purchase orders*
``0009_returned_to_encumbrance``            What a credit put back on an encumbrance, so undoing
                                            the credit takes exactly that off again
``0010_rule_overrides``                     ``RuleOverride``: a check saved past, with its reason;
                                            see *Checks, fixed rules and overrides*
``0011_isd_not_unique``                     An ISD number no longer has to be unique, so one ISD
                                            on two bills can be saved past its check
``0012_no_bill_needed_automatic``           Marks a *No bill needed* the site made by itself
                                            (``automatic``)
``0013_freeze_billed_prices``               Freezes the prices of every event that already has a
                                            bill
``0014_kept_invoices``                      The invoice each multi-bill email sent, kept with it
``0015_wording``                            Help texts reworded; no change to the tables
``0016_books_transfer``                     The log of books file exports and imports, and the
                                            ``transfer_books`` permission; see *The books file*
``0017_officers_transfer_books``            Gives the Officer group ``transfer_books`` on a
                                            database that already has the group
``0018_help_text_wording``                  Help texts and rule choices reworded; no change to
                                            the tables
``0019_help_text_wording_2``                More help texts reworded, and an invented example ISD
                                            number; no change to the tables
``0020_help_text_wording_3``                Help texts of the settings, funds, revenue sources and
                                            spend categories reworded; no change to the tables
``0021_american_spelling``                  American spelling in help texts and in *Service color*;
                                            no change to the tables
``0022_help_text_wording_4``                Help texts of the billing digest, funds and revenue
                                            sources brought up to date; no change to the tables
``0023_help_text_wording_5``                Help texts of the column alias, a request's *Closed*
                                            box, and the fund and line of an entry corrected; no
                                            change to the tables
``0024_help_text_wording_6``                Help text of the student organization fund says it is
                                            read only when the client's category gives no answer;
                                            no change to the tables
``0025_bill_names_and_project_tags_kept``   A project tag in use can't be deleted; names in the admin
``0026_service_colors``                     A color row for the lighting, sound and projection
                                            categories that had none, in the colors code drew them;
                                            a new install gets them from ``fixtures/services.json``
``0027_workday_funds``                      Workday's funds become rows, seeded with the eight the
                                            code had and the student organization fund marked;
                                            that setting is dropped, and how close an encumbrance
                                            must be to warn or to stretch joins the settings
``0028_names_in_sentence_case``             Names of the lists in the admin; no change to the
                                            tables
``0029_kept_report``                        Reports kept as they stood
``0030_officer_kept_reports``               Lets the Officer group note, open and delete those in
                                            the admin, on a database that already has the group
``0031_spending_target``                    What exec means to spend on a category in a year, set in
                                            the admin and shown by analytics
``0032_officer_spending_targets``           Lets the Officer group set those, on a database that
                                            already has the group
==========================================  ======================================================

Tables and seed rows are kept in separate files because production runs on
MySQL, where creating a table cannot be rolled back. The first collapse, into
``0001`` and ``0002``, kept the old names, so it has no ``replaces`` list; the
docstring of ``0001_initial`` explains why. The second changed the names, so
``0004_multibill_names_and_charges_squashed_0021_encumbrance_no_date`` lists
the eighteen migrations it replaces, and a database that ran them all counts it
as applied without running anything. Any change from here on
is a new migration; see *Changing reference data*.


The ledger
----------

What the app stores, and the rules that hold whatever code path writes it.

The two-table ledger
~~~~~~~~~~~~~~~~~~~~

Raw bank data and internal interpretation are deliberately kept in separate
tables:

``WorkdayTransaction``
    The immutable bank truth. Written only by the importer and by importing a
    books file; the model
    refuses updates and deletes outright. Re-importing the same export is a
    safe no-op; see `Line identity`_ for how a line is identified, which is
    less obvious than it sounds. A line imported by mistake is taken out
    from its page (*Ways through*, below), never edited.

``ParsedTransaction``
    A mutable *allocation slice*. Many slices may point at one bank line (the
    split-purchase case), or at none at all (an encumbrance logged before the
    bank feed catches up).

Entry types
~~~~~~~~~~~

``ParsedTransaction.entry_type`` distinguishes four shapes, because "positive
means revenue" is not quite true:

===========  ===============================  =============================================
Type         Condition                        Routing
===========  ===============================  =============================================
Revenue      ``amount > 0``, has a bank line  Event or revenue source; the fund it goes
             and no ``refund_of``             into; the request SGA is repaying
Expense      ``amount < 0``, has a bank line  Fund, spend category, FR line (or the request
                                              SGA took money back for); an event
Refund       ``amount > 0`` + ``refund_of``   The purchase's routing (contra-expense)
Encumbrance  ``amount < 0``, no bank line     Expense routing
===========  ===============================  =============================================

A refund is a *contra-expense*, not revenue. Because expenses are stored
negative and refunds positive, a return credit restores the budget line it came
out of purely by arithmetic: no special-casing in the burndown code.

That only works if the refund is charged where the purchase is, so a refund has
no routing of its own. The fields in ``ParsedTransaction.REFUND_INHERITED``
(fund, spend category, FR line, SGA request, event, project and side) are
copied from the purchase in ``clean()`` and on every save
(``_take_routing_from_purchase``), and saving a purchase carries a change to
its refunds (``_carry_routing_to_refunds``). No form, bulk action or shell
write can move one away: the ledger's bulk bar skips refunds for fund,
category and project (a refund ticked with its purchase moves with it), and a
refund's entry page shows where it is charged instead of offering the boxes
(``AllocationForm._apply_direction_rules``).

The purchase, for its part, can't come to less than what has been refunded
against it, or become money coming in: ``clean()`` refuses the amount, on the
split page and the entry page alike. The refund rule (``_check_refund``) is otherwise checked only from the
refund's side, and splitting the purchase again smaller would have given its
fund and FR line back more than was spent.

An encumbrance is money set aside for a purchase that has not happened yet, so the
ledger's Type column gives it a word of its own rather than *Expense*: no money has
left the account, there is no bank line behind it, and it stops being an
encumbrance when the real charge is matched to it. Only the word differs. An
encumbrance carries expense routing, answers yes to ``is_expense``, and uses up its
SGA line and fund as an expense does.

The ledger's Type dropdown offers the same four words, and each one matches
exactly the rows the column labels with it: ``ParsedTransaction.entry_type_q``
is ``entry_type`` as a query, and the dropdown, the filter
(``ParsedTransactionQuerySet.of_type``) and the column's sort all use it.
*Expense* leaves out refunds and encumbrances, unlike
``ParsedTransactionQuerySet.expenses()``, which the ledger's *Expenses* total
still uses: every row that isn't revenue, so that Revenue and Expenses make Net.
How every column sorts is ``SORTABLE`` in ``finance/views/ledger.py``:
ascending follows that column's own dropdown, blanks go last either way, and
rows that tie stay newest first.

An encumbrance can have several lines. One order paid partly out of Legacy and
partly off a funding request is one ``Encumbrance`` row (the description and
the quote) with a line on each fund. The lines are the
``ParsedTransaction`` rows described above, linked by ``encumbrance``, so every
balance and burndown reads them exactly as it read a single-line
encumbrance and never reads the ``Encumbrance`` row at all. A line keeps the
link after it is matched, so the entry it became can say where it came from.
A line with no description of its own takes the encumbrance's.

Undoing the charge that finished a line puts back what the line held just
before it, which the match records in ``held_before_match``. It can't come from
the line's history: ``RevisionMiddleware`` makes a whole request one revision,
which keeps one version of a row, so a bulk draw that wrote a line down three
times leaves only what it held before the first.

An encumbrance has no date. Money is encumbered from the day it is logged
until it is matched, so its open lines are dated that day
(``Encumbrance.logged_on``) and count on every balance from then. It used to
ask for "roughly when the money will go out", and the Balances tab counts an
encumbrance only from its date, so one dated next month left the money free
to spend until then. The migration that dropped the field moved any open line
dated after its encumbrance was logged back to that day.

A line made from a purchase order is the exception: it is dated the day the PO
was raised (:func:`~finance.purchase_orders.encumbrance_date`), when Workday
committed the money, which can be weeks before the report was uploaded and the
encumbrance logged. Everything that re-dates an open line keeps to that:
``EncumbranceLineForm.clean`` leaves a PO line's date alone when the
encumbrance page is saved, and undoing a match puts it back on the PO's date
(see `Undoing settling`_).

Enforced accounting rules
~~~~~~~~~~~~~~~~~~~~~~~~~

Seven rules are enforced as database ``CheckConstraint``\ s, so they hold even if
application-level validation is bypassed by a bulk action, a data migration or
a shell session:

* an allocation amount is never zero;
* an encumbrance (no parent bank line) can never be ``Settled``;
* an expense or refund may not be classified as non-event revenue, or as a
  multi-bill's payment;
* revenue may not carry a spend category or a funding request line. The event,
  the fund and the SGA funding request are the routing both directions share
  (``ParsedTransaction.SHARED_FIELDS``);
* a refund is always positive;
* an entry names a funding request line or the request SGA is paying for,
  never both (see *SGA's payments name the request*);
* a multi-bill's payment names the bill, and no event or revenue source.

The other tables have their own: a fund transfer moves a positive amount between
two different funds, an account has one Workday balance per day, a multi-bill's
charge has the kind of price its kind calls for, and a *No bill needed* for some
other reason says which.

Three further rules depend on other rows, so they live in
``Model.clean()``, the first with a transactional helper:

* the sum of a bank line's slices must equal its ``net_amount`` exactly before
  any slice may be marked ``Settled`` (:meth:`~finance.models.WorkdayTransaction.settle`);
* a refund points at an expense, never at itself, and no more comes back against
  a purchase than was spent on it. A purchase with refunds stays money going
  out, and never comes to less than they do;
* the partition rules, described below. The funding request's side is applied
  in ``save()`` as well as ``clean()``, so it holds whatever the code path. The
  written reason for leaving 315-AG is asked only in ``clean()``, which every
  finance form, the bulk bar and the admin run.

Checks, fixed rules and overrides
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The rules above keep lnldb's own figures adding up. Most of the others only say
how things *normally* go (SGA numbers a request A.27.16, a year has one
budget) and SGA and Workday do things nobody predicted. So finance sorts its
refusals into three kinds (``finance/checks.py``):

**Checks** can be saved past. The rule calls ``check()`` in a model's
``clean()`` or ``check_form()`` in a form's, naming the record and a
*fingerprint*: the value the check is about, such as the request number. The
page shows its checks in an amber box (``partials/_override_box.html``) with
*Save anyway* and *Why*, offered once nothing else on the page is wrong. Ticked
with a reason, the next save lets exactly the checks the page showed through
(each has a token made from the rule, the record and the fingerprint), and
``record_overrides()`` writes a ``RuleOverride`` for each: the record (a generic
relation), the rule, the message, the fingerprint, the reason, who and when.

A record keeps its override while the fingerprint stays the same, so editing
something else doesn't ask again; a later save that no longer trips the check
sets ``cleared_on``, and the override is kept as no longer needed. The record's
page shows the overrides in effect (``partials/_overrides_note.html``), and the
*Overrides* report lists them all. Anyone allowed to make the change may save
past a check; the reason is required, and there is no bulk override. The admin
runs the same ``clean()``: it respects overrides already made but doesn't
offer *Save anyway*.

**Fixed rules** (everything in the lists above, and a request's type or side
once money depends on it) stay plain refusals. Each refusal names another way
to record the odd case.

**Missing input** (an empty box) has nothing to override.

The checks so far (``RULES``): on the SGA Funding pages, a request number not
in SGA's format or with another year's number, more than one budget in a year, a
budget's name not giving its year, an approved amount below what is spent, a
charged line put back to pending, and two budget lines sharing a Request ID. On
entries (the queue row, the split page and the entry page) income in a fund
its source doesn't pay into, SGA's money in without its request or budget, SGA
money spent without a line, a line SGA hasn't approved, SGA's payment in a fund
that doesn't draw on it, and a line its fund doesn't draw on. An encumbrance's
lines are entries, so its page asks the same checks. On the billing pages, a
worktag or ISD number not in Workday's format, an ISD already on another bill,
an ISD created, or a bill sent or paid, after today, a bill sent before it was
made, a multi-bill fee or discount beyond 100%, a sub-rental entered as a
credit, a worktag the client hasn't confirmed, closing an event that still
has money owed on it, a bill or multi-bill below zero, a bill for an event that isn't
reviewed or was canceled (one whose costs are being billed asks nothing),
and a second bill for an event that has one. On a new encumbrance, one still
open that looks like the same purchase. On the Balances tab, a transfer naming a fund held in another account
with nothing in this one.

Four older boxes already worked as an override, and are now recorded as one
(``note_override``, ``TICKED_RULES``): *Charge another year*, the
reason for counting 315-AG money on the other side, *Settle anyway* past an
open purchase order encumbrance, and *Bill these together* on a multi-bill for
different clients. Charging an unapproved line, *Settle anyway*, closing
with money owed, billing before the review, a second bill and a repeated
encumbrance are about a moment (``ONE_OFF_RULES``), so a later save never
marks them no longer needed.

A check about another record passes it as ``about``, and the amber box links to
it (*Open it*).

A page that asks only some of a record's checks passes ``rules`` to
``record_overrides()``, so it clears only those: the worktag form leaves the
ISD's overrides alone. When what an override was about goes away (the ISD
removed, the bill marked unpaid or not sent, the charge deleted)
``clear_overrides()`` marks it no longer needed; an override whose record has
been deleted is listed as no longer needed too. Money drawn from an encumbrance
line is decided about when the line was, so ``draw_from_encumbrance()`` hands
the line's overrides to the new entry (``inherit_overrides()``) with their
original reason and author, and a line that SGA has since put back to pending
or denied doesn't stop it. A credit put back on an encumbrance is the same.
Once the money is on its bank line it can count on the other side from its
account, for the reason written on the encumbrance: that is recorded then as a
``partition-crossed`` override, whether the charge took part of the line or the
whole of it.

On the queue the box is drawn by ``queue.js`` from the row's JSON
(``checks_payload``), inside the row's form so its fields post with the next
save. Without JavaScript the row's message says to open the line instead. The
bulk bars have no override (``bulk_refusal``): a row that trips a check is left
alone and named, with the hint to save it on its own row.

**Ways through** (``finance/corrections.py``). Every fixed rule's refusal names
what to do instead, and that is always a page, never a shell on the server.
Two had none, and now do:

* *Remove this line* on a Workday line's page (``LineRemoval``,
  ``remove_workday_line``; ``finance:txn-remove``). Each entry is withdrawn as
  *Remove* on an entry's page withdraws one (back onto its encumbrance
  (``put_back_on_encumbrance``), a credit's give-back taken off
  (``take_back_from_encumbrance``), bills paid from it unpaid when no longer
  covered (``unpay_uncovered``)) refunds before their purchases, then the
  line is ``hard_delete()``-d. It needs ``import_workdaytransaction`` and
  ``edit_subledger`` (and ``settle_subledger`` for settled entries), is
  refused while a refund on another line points at one of its entries
  (``refund_of`` is ``PROTECT``), and warns about a closed year. A
  ``line-removed`` override keeps what the line was (``describe_line``) and
  the fingerprint; the Overrides report lists these in a section of their
  own. Importing an export with the line brings it back as occurrence 1.
* *Move to Projection / Event Production* on a request's page, or under a
  budget line (``SideMove``, ``move_side``; ``finance:fr-move-side`` and
  ``fr-line-move-side``). The record's side is changed and each entry that
  took its side from it (spending on its lines, SGA's payments for it) is
  saved again, which re-reads the side
  (``_adopt_partition_from_funding_request``). An entry that then crosses the
  partition on an account that needs a reason, and has none yet, gets the move's
  reason as its ``audit_explanation``, noted as a ``partition-crossed`` override. A
  ``side-moved`` override (in ``ONE_OFF_RULES``) records the move. It takes
  ``manage_fundingrequest`` and ``edit_subledger``, and ``settle_subledger`` when
  an entry is settled; a closed year is warned about.

``test_odd_data.py`` builds one of every kind of data an override lets in
(written straight to the tables, as ``clean()`` never sees it) and opens every
finance page, form, report, CSV, PDF and admin list over it. A new check's odd
data goes into its ``OddWorld``.

**Adding a rule.** A new refusal is a check unless breaking it would make the
figures contradict each other; a fixed rule must say what to do instead. Add the
check's code and words to ``RULES``. Then find every reader of the data it
guards and make it cope with what an override lets in, which is most of the work
of a new check. For example, with two budgets in a year or two lines sharing a
Request ID, ``budgets_for_year()`` and the queue's budget suggestions fill
nothing in and say why, and the Budget Report Form's zip names the second
line's PDF apart. With one ISD on two bills, the queue matches its payment to
neither and says so (``suggest_bill_by_isd``); a multi-bill whose discount takes
it below zero still draws its page, invoice and the billing reports.
``test_checks.py`` covers the SGA Funding and entry checks and their readers,
``test_checks_billing.py`` the billing, balance and encumbrance ones; a new
check's tests go beside its kind.

Cents, and only cents
~~~~~~~~~~~~~~~~~~~~~

Every monetary figure crosses back into whole cents through
:func:`finance.models.money` at the point it leaves the database.

It has to. Everything here is stored as
``DecimalField(decimal_places=2)``, so it is tempting to assume what comes back
is already cents, but SQLite quantizes a plain column read and *not* an
aggregate. ``Sum('amount')`` therefore returns fifteen significant digits and
the float noise with them: ``Decimal('-1234.56000000000')`` for a column that
only ever held ``-1234.56``. Subtracting two of those gives ``Decimal('0E-11')``,
which is zero, prints as ``0E-11``, and reads to a Treasurer as a bug.

Rounding at the display layer would not have fixed it, because the raw value was
never only on screen: it reached JSON payloads, form initial data and the text
of validation errors. So the quantize happens where the number is read, not
where it is printed.

The Event Production / Projection partition
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Which account paid for something and which activity it was for are different
questions, and for a while this module answered both with one field.

Two organization codes say which account a Workday line came out of:

==========  ==================  ==============================================
Org code    Side by default     Counting it on the other side
==========  ==================  ==============================================
``315-AG``  Projection          Allowed, but the entry needs a written reason
``226-AG``  Event Production    Allowed, with a warning
==========  ==================  ==============================================

They used to be locks. But LNL buys Projection equipment out of the main 226-AG
account whenever SGA funds it through a funding request, because the
reimbursement comes back into 226-AG. The money is 226-AG money and the expense
is a Projection expense, both at once. A lock made that entry impossible to
record, so the only entry that could be saved was a wrong one.

315-AG is different because SGA funds it directly for Projection every year, for
the things that do *not* go through funding requests. Money leaving that side is
the direction that would breach the isolation the university cares about, so
that crossing is still allowed but cannot be saved without saying why. The
asymmetry is a field, ``PartitionCode.crossing_requires_reason``, not a special
case in code, so an installation that renumbers or adds a code configures it in
the admin.

Three things decide where an entry sits, in increasing order of authority:

1. **The org code on the bank line**, which sets the starting position: the
   tick box arrives already ticked, or not.
2. **The Treasurer**, who has the final say. Crossing shows a warning wherever
   the entry appears: on the queue row, on the entry page, and as a marker in
   the ledger's partition column.
3. **The funding request**, if one is named. An award was heard as either a
   Projection request or an Event Production one, and that decision is more
   specific than which account the money happened to leave from, so choosing an
   FR line moves the entry to that side. This is applied in ``save()`` as well
   as ``clean()``, because a bulk action that paid, without warning, a Projection award
   from the Event Production side would corrupt two burndowns at once.

.. note::

   ``is_projection`` is a plain boolean, so "Event Production" and "nobody said"
   look identical on the instance. ``ParsedTransaction`` records which it was:
   the field being passed to the constructor counts as stated, and so does a
   form that renders the tick box, via ``state_partition()``. Everything else
   takes the org code's answer. Without that distinction every slice from the
   split form (which has no room for a column nobody usually changes) would
   land on the Event Production side, with no warning.

.. important::

   These codes live in Workday's **Student Organization** worktag, *not* the
   Ledger Account. A real export puts GL codes in Ledger Account
   (``71100:Supplies``, ``74100:Repairs & Maintenance``) while the org column
   reads ``226-AG Lens & Light Club``. Two separate revisions read them from
   Ledger Account; the second was the Event | Projection filter itself, which
   also hard-coded ``315-AG``, so the Projection view of the queue matched
   nothing at all.

The codes are rows in the :class:`finance.models.PartitionCode` table, each
carrying the worktag it is read from, so a renumber (or a move to a different
worktag) is an admin edit rather than a deploy. They are cached in process and
the cache is invalidated by a signal. Matching tolerates the trailing
description (``226-AG Lens & Light Club``) without matching a longer code such
as ``226-AGX``.

The Event | Projection filter treats "Event Production" as *everything that is
not* Projection, rather than ``226-AG`` only, so a line with a blank or
unfamiliar org code appears in one view rather than neither. On a bank line the
filter asks about the account, since nothing in the queue has been settled yet; on
the ledger it asks about the entry, since by then somebody has decided.

Getting Workday lines in
------------------------

How a Workday export becomes bank lines: the files it reads, how it tells a new
line from one already imported, and the confirmation in between.

File formats
~~~~~~~~~~~~

The importer reads CSV and ``.xlsx`` alike. Workday will hand you either, and
which button someone happened to press should not decide whether the ledger can
read the file. :func:`finance.importers.read_table` reduces both to the same
rows-of-cells shape, and nothing downstream of it knows which one arrived.

Format is decided by the file's own bytes before its name, because browsers and
operating systems both get content types wrong and a workbook saved as ``.csv``
is a common mistake. Four things only spreadsheets do are handled there:

* Workday's export-to-Excel puts a report title and the filters used *above*
  the table, so the header row is searched for rather than assumed to be first;
* a workbook may carry several sheets (a summary tab, last term's export left
  behind) so the sheets are searched for the one holding a journal;
* cells arrive already typed, so a date needs no parsing, and a number must not
  be stringified on the way past or an Operational Transaction of ``25071234``
  becomes ``25071234.0``;
* a sheet is read at the width of the cells it actually contains, not the width
  it claims; see below.

.. warning::

   **A workbook's declared size can be a lie, and openpyxl believes it.**

   Sheet XML opens with a ``<dimension ref="A1:R300"/>`` element naming the
   extent of the table. In ``read_only`` mode openpyxl trusts it and clips
   every row to that width. Workday's exporter writes one that understates the
   table, so a thirty-column export arrived one cell wide: the header row read
   simply ``Accounting Date``, and the importer rejected a perfectly good file
   with *"This doesn't look like a Workday journal export"*.

   Nothing about it looked like a truncation bug. The file opened, the sheet
   was found, the header was located, and the only symptom was an importer
   insisting a real export was not one. Excel never showed a thing, because
   Excel ignores the element and reads the cells, so the file looks correct in
   the one place anybody would check it.

   :func:`finance.importers._read_xlsx` calls ``reset_dimensions()`` on every
   sheet, which makes openpyxl work the extent out from the cells while it
   streams. It costs nothing on a workbook whose dimension was honest.

.. note::

   Only the *delimiter* is sniffed on a CSV, never the whole dialect.
   ``csv.Sniffer`` guessed ``doublequote=False`` on the real FY26 export, which
   breaks RFC-4180's ``""`` escape: a memo reading ``Acme 20" monitor``
   came back with a stray quote on the end, and nothing on screen suggested
   it.

Reading ``.xlsx`` needs ``openpyxl``, which is in ``requirements.txt``. If it
is missing the importer says so and points at CSV rather than failing obscurely.

A workbook is read only up to the size of a real export: 50 MB once unpacked
(``XLSX_MAX_UNPACKED``) and two million cells over all its sheets, an empty row
counted as one (``XLSX_MAX_CELLS``). Past either the importer says it is not a
Workday export and reads no further, and a sheet damaged part way down gets the
same kind of message as a workbook that won't open. Each file inside the
workbook is read no further than the size that file gives for itself. openpyxl parses a workbook's XML with
``defusedxml``, which the site installs for single sign-on;
``tests/test_files_in.py`` fails if that guard is ever missing.

Line identity
~~~~~~~~~~~~~

Nothing Workday exports identifies a journal line.

``Operational Transaction`` names the **document**, not the line: one supplier
invoice routinely covers a dozen exported rows, and every journal entry line
carries none at all. Using it as the duplicate guard discarded every line of
an invoice but the first, and errored on those with none.

So identity is the whole exported row:
:func:`finance.models.workday_fingerprint` hashes the date, amount,
Operational Transaction, supplier, employee, memo and the worktags listed in
:data:`finance.models.FINGERPRINT_WORKTAGS`. That list is fixed rather than
"whatever columns the file had": if Workday adds a column, existing lines must
keep the fingerprints they already have, or the next re-import would look like
a file full of new transactions.

That still leaves a genuine ambiguity, because two identical rows can be two
real charges: the same Spotify subscription billed twice in a month. It is
decided by counting rather than guessing:

    the ledger holds as many copies of a line as the fullest export has
    ever shown

Each row therefore carries a ``fingerprint_ordinal``: which occurrence of that
line it is. A file listing the charge twice imports both, as occurrences 1 and
2. Re-uploading it imports neither, because two are already on file. A later
export covering the same period plus a third charge imports exactly the third.
The arithmetic is done per file, so ordering inside the file is irrelevant, and
``UNIQUE(row_fingerprint, fingerprint_ordinal)`` enforces it in the database as
well as the importer.

.. note::

   The known limit: an export deliberately narrowed to a single line cannot add
   a *second* copy of a charge already on file: it is indistinguishable from a
   re-upload. Those rows are reported as already imported, with the held count
   spelled out once the ledger holds more than one copy. Import the wider export, or log the odd genuine case as an encumbrance.

Because a line may have no Operational Transaction at all,
:attr:`~finance.models.WorkdayTransaction.reference` is what the UI shows: the Operational
Transaction if there is one, else the journal number (``25000003-JE``).

Naming the counterparty needs the same care. An Internal Service Delivery is
WPI billing WPI (LNL invoicing a department, campus shipping, campus
catering) so it carries neither a Supplier nor an Employee, and neither do
journal entries. Every one of those lines used to read "(no payee)". :attr:`~finance.models.WorkdayTransaction.payee` now falls
back to :attr:`~finance.models.WorkdayTransaction.document_type`, taken from the Operational
Transaction's own prefix, so those lines read "Internal Service Delivery" or
"Journal Entry" and the memo carries the rest.

Two-step import
~~~~~~~~~~~~~~~

Choosing a file writes nothing. :func:`finance.views.ingest.upload` parses it
with ``dry_run``, stages the bytes in the file store and renders a confirmation
naming the count: *you are about to add 200 lines to settle*.
:func:`finance.views.ingest.upload_confirm` re-reads the same bytes and does the
real insert.

The page shows the count because an import is the one action on the page that is
awkward to walk back: every line it creates is work somebody now has to do,
and undoing it means removing them one line at a time, each from its own page
and with a reason (*Ways through*). It runs once a month
against a file exported by a system nobody here controls, and the two ways it
goes wrong are picking last month's export and picking a file that is not an
export at all. Both parse perfectly, read correctly, and are obvious the moment
a number appears, and invisible before it.

Staging exists because the file is gone by the time the question is answered: a
browser will not re-submit an ``<input type=file>`` it never kept. Staged
uploads live under ``finance/staged_imports/`` with unguessable names, and the
token is held in the session rather than in a form field, so it cannot be
replayed by anyone else. They are consumed on confirmation, deleted on cancel,
and expire after six hours (``STAGING_MAX_AGE``): a confirmation left open
overnight should not import itself in the morning unseen. ``read_staged``
refuses and deletes one that old when it is confirmed, and the next upload
purges any left behind. A token is only ever the name of a file straight inside
that folder: any other name is no staged upload, and is neither read nor
deleted.

Two cases skip the question, because it would be asking twice: *Preview only*,
which is already a request to look and not touch, and a file with no new lines,
where the button does nothing either way.

**An older export moves the books.** Every line imported goes into the queue,
however old. The books start on the first day of the fiscal year of the
earliest line on file (see *How the balances are worked out*), so an export
older than everything on file moves them back, and the confirmation says so
before anything is saved (``ImportResult.new_books_start``). It also lists what
was entered for the old start (the opening split, and each funding request's
*Owed by SGA when the books started*) because each is right only for the day
it was entered for. It changes neither: once the older lines are settled they
say what each fund held, and the Treasurer decides what the opening should
then be.

Settling lines in the queue
---------------------------

The queue is where a bank line is given its meaning. These sections cover what
is filled in for the Treasurer and why, how a row is laid out, and the guard
rails, bulk actions and undo around it.

Lookups and guesses
~~~~~~~~~~~~~~~~~~~

Settling should be confirming rather than typing, so the queue's form
arrives with the boxes already answered. What may be answered, and what may only
be offered, is decided by where the answer came from.

A **lookup** is something the export already states, read through a table a
Treasurer maintains: the ledger account, Workday's own Spend Category, a request
number written into the memo, the Fund worktag. There is no
opinion in it, so the form selects it and captions the box with the column it
came from. An **inference** is our own reading of the line: a word noticed in
some prose, a resemblance somebody might not agree with. Those stay a chip to
click (``routing.js`` applies one, on the queue and the purchase order review
alike) and never fill anything in, because a pre-selected dropdown gets accepted
without being read, and that is precisely the wrong thing to do with a guess.

Linking an event moved from the second category to the first, which shows the
difference.

There used to be a scorer that ranked candidate events by how close they ran to
the accounting date, whether the client worktag matched, and whether the billed
total came out the same, then offered its best five under the box. Every one of
those was a guess, and five of them left the Treasurer to work out which was right
while trying to settle a deposit.

What replaced it reads the memo. LNL bills event work through Internal Service
Deliveries, and those memos are written to a house format that names the event
outright::

    Lens and Lights services for Paper Lantern Festival D26
    Lens and Lights Services for Live at the Side Window (Apr 27) D26
    LNL Services for C26 Chess Social Movies

The memo is the person who raised the invoice writing down which event the money
is for, at the time, from the same lnldb the queue's form is reading. Matching it is a lookup in
exactly the sense a funding request number quoted in an expense memo is, so it
fills the box in and captions it.

:func:`finance.suggestions.event_name_from_transaction` handles both shapes seen
in practice: the house format above, and the event name alone with just a term
code ("Winter Carnival C26"). The bare form is only read off a document Workday
itself calls an Internal Service Delivery, because there is nothing in the text
to separate it from any other short memo.

The match is **exact**, case-insensitively, and nothing fuzzy is attempted. A
near-miss would attribute several thousand dollars of revenue to the wrong show,
and it would do it in a box already showing an answer: the one box nobody
re-reads. Where the same event name has run in several years, the one nearest
the accounting date wins, since an ISD is raised within weeks of the show, and
the caption names the event's date so the year can be checked at a glance. A
term code in the memo limits the match to that term, and only events that count
in statistics and weren't called off are matched. On
a year's export this fills in every ISD line that names an event, and leaves
the journal entries and credit memos alone.

**The ISD number comes first.** The Treasurer records the number Workday gives
each ISD on its bill (see *Billing stages*), and the payment's Operational
Transaction names the same ISD (``Internal Service Delivery: 25000001-ISD``)
so :func:`finance.suggestions.suggest_bill_by_isd` looks the number up among
the bills before the memo is read. A bill's event fills the box in, captioned
*ISD number recorded on the bill*. A multi-bill fills in the *Linked
multi-bill* box instead (``linked_multibill``), since one payment pays all its
events, and the event is left blank. The memo is still read when no
bill has the number: for bills from before numbers were recorded, and for ISDs
whose number never was.

The distinction is a field on the rule, not a convention:
``SuggestionRule.match_mode`` is one of *is exactly*, *starts with*, *contains*
or *contains the whole word*, and the first two count as lookups. *Contains the
whole word* matches the word or its plural, so *gel* finds *gels* but never
*Angela* or *gelatin*. It used to be
implied by the column (ledger accounts matched their start, everything else
matched anywhere) which left an exact account code and a keyword spotted in
prose indistinguishable to whatever consumed the result.

For the spend category, :func:`~finance.suggestions.suggest_spend_category`
runs from the most specific evidence to the coarsest. Everything the memo says
comes before anything Workday says:

1. **What the funding request line was awarded for.** If the memo names a line
   and a category was recorded against it when the award was entered, the
   question has been answered once already.
2. **What the memo says.** The middle field of LNL's house format is usually a
   category by name (``Velcro restock, consumables, (A.27.16)``) and it
   outranks Workday's, because WPI's list is not LNL's: everything LNL buys
   arrives as "Supplies" or "Audio Visual Equipment" whatever it was for.
3. **What the quoted request was awarded for**, when the line is not known
   but every line of the request is awarded for the same category.
   ``Acoustic foam, foam, (F.27.90)`` on a request whose lines are all
   Equipment - Capital is Equipment - Capital, whichever line it is.
4. **Workday's own Spend Category, matched exactly.** The finest code in the
   export. "Printing", "Supplies - Office" and "Supplies - Medical" all sit
   under the ledger account ``71100:Supplies`` and are not the same thing.
5. **The ledger account, matched on its number.** Coarser, but still a code WPI
   assigned, so it covers Workday categories nobody has mapped yet.
6. **Anything matched by wording**, which is a guess and stays a chip.

When the memo quotes a request whose lines are awarded for several categories,
passes 4-6 may only fill the box with one of those. A Workday category no line
was awarded for contradicts the memo, so it is offered as a chip only. Every
filled-in category is marked ``data-fin-inherited``, so picking an FR line
replaces it with that line's award (``routing.js``, rule 2). Before this, a
wrong category from Workday stayed put when a line was picked.

**The request comes before the line.** A memo that quotes a request lnldb holds
fills in the queue's *Funding request* box, unless the request is closed or two
requests share the number
(``BaseAllocationForm.fr_request``, see
:func:`~finance.suggestions.suggest_fr_request`), even when the line cannot be
told. The box is not saved, because the line already names its request. It
narrows the line picker to that request's lines (``routing.js``, rule 6), and
the form refuses a line from a different request
(:func:`~finance.forms.fr_request_mismatch`). The same box sits beside every
line picker (the entry page, the encumbrance form, the split form and the
queue's bulk bar as well as a queue row) and :func:`~finance.forms.offer_fr_lines`
fills both in, so a line is picked the same way everywhere. On a saved entry
the box starts on the request of the line it holds. Finding the line is
:func:`~finance.suggestions.match_fr_line`. It tries, in order: the hint as the
line's name, as its awarded category, or as part of one name, each only when
exactly one line fits; then the memo's wording. The wording pass picks the one line whose name shares the most words
with the description and hint, with digits split from letters so that
``10 foot ... sticks`` meets ``10ft Truss``. It must lead outright. A wording
match fills the box in at medium confidence, with a caption that says to check
it.

Every expense line on a 226-AG export carries a ledger account and a Workday
spend category, and the seeded table covers the whole chart of accounts. Where LNL has no category meaning the same thing
(Travel Expense, Licenses & Fees, Other General Expense) no exact rule is
seeded on purpose: the ledger-account rule catches those (Travel Expense
under Club Operations, for instance) and one admin row promotes any of them
to a category of their own.

So the export itself answers the spend category on every line, from the Workday
spend category or else the ledger account. It answers the fund only where a memo
quotes a request number, a few lines in a hundred, and that is deliberate; see
below.
Every other line now arrives with the account's own money, captioned as the
fallback it is, because a fund left blank on every row was worse than one that
says plainly it was assumed.

The project is never filled in. Projects used to carry a short code, and a memo
that quoted one filled the project in, but typing a code was the one required
step in making a project that nobody had a reason to care about, and it
answered a handful of lines a year. The field is gone, and a project is known by its
name everywhere: on the pickers, the ledger search
and every table.

After an import, any Workday spend category that no rule covers is named in a
warning with a line count, because each one is a question the Treasurer would
otherwise answer by hand on every line carrying it, forever.

Fund codes are admin data
~~~~~~~~~~~~~~~~~~~~~~~~~

Which Workday Fund code means which LNL bucket was an ``if '810' in fund`` in
``suggestions.py``. It is WPI's numbering and LNL's bookkeeping convention, so
it is now ``FundSource.workday_fund_codes``: a comma-separated list on each
fund. A code matches at the start of the Fund value, as a partition code does,
so ``810`` matches ``810-FD Agency`` and ``220`` is not the fund in
``9220 Other``. A fund with no codes configured is never chosen for you, which is how an
SGA award stays identified by its number rather than by a fund code.

**810-FD is mapped to nothing at all.** It is
the agency fund the whole 226-AG account sits in, so every LNL line from FY18
to FY26 carries it, whoever actually paid. SGA budget money, funding-request
money and legacy money are identical on the worktag. The
original ``if '810' in fund`` read it as "SGA budget" and the first pass at this
table copied that across unexamined, which meant the Fund source box arrived
pre-filled and high-confidence on nearly every line, on no evidence. An exact
code match fills the form in rather than offering a chip, so being wrong there
is expensive: a filled box is the one nobody re-reads. 810-FD is now mapped to
no fund, so it fills in nothing.

Only the memo and, from FY27, the *Tracking* worktag can tell the buckets
apart. When nothing on a line does, the queue fills in the account's own money
and says so in those words; see *Money coming in names a fund* below for the
full order.

When a memo quotes a request number lnldb has never heard of, the fund is still
filled in (every SGA number is a funding request) but the line is flagged
*Unknown request*, or *A.27.16 or F.27.16?* when the same number exists under
another body's letter. Either the award has not been entered yet or the memo is
mistaken, and both are worth fixing before the line is filed anywhere. A number
that is only on a closed request is flagged *Closed request* instead, and the
row says to reopen it. One that several requests have is flagged *Number on 2
requests*, and a payment whose ISD is recorded on several bills *ISD on 2 bills*;
the row names them and fills in none of them.

How a queue row is laid out
~~~~~~~~~~~~~~~~~~~~~~~~~~~

The queue is worked twenty-five rows at a time, so what appears on each row
decides how fast it goes. Three rules, each kept by the templates rather than by
remembering:

**One field component, used everywhere.** Label, control, and at most one
caption underneath. It lives in ``finance/_queue_field.html`` and each field is
one ``{% include %}``. Writing it out per field is what produced four
near-identical twelve-line blocks that had already drifted apart: different
label markup, captions beside the control on some fields and under it on
others, and inline ``style="margin-right:10px"`` on every wrapper.

**Fixed control widths, captions underneath.** The same field sits in the same
place on every row, and a row is the same height whether or not it has anything
to say, so the eye can run down a column instead of re-finding it each time. A
caption beside a control pushes the next field along by however many characters
the reason happened to be.

**Rarely-used fields fold away.** Fund and Spend Category are needed on every
expense; Project appears on a few lines in a hundred, a sub-rental is rarer,
and the partition tick box and the cross-year opt-in are rarer still. Those sit
behind *More*, so an ordinary row reads as two boxes and a button. The view
unfolds it per row whenever that line has something in there worth seeing
(an event we found, a partition that is not the ordinary one, a crossing that
has to be explained) and ``queue.js`` unfolds it if a validation error lands
on a field inside, since an invisible error is worse than the clutter the fold
removes.

Two smaller things follow the same logic. Every widget gets ``form-control`` from
``BaseAllocationForm._style_widgets()``, because Django renders a bare
``<select>``, crispy adds the class itself and django-ajax-selects does its own
thing, so one row could look like three different form libraries depending on
the page. And the import drop zone is collapsed behind a button: importing
happens once a month, settling is what the page is for, and the drop zone was
the first thing between the Treasurer and the work.

An answered box never also nags. A field the export filled in gets a quiet
dashed caption naming the column it came from; a field we can only guess at gets
a colored chip that fills it in when clicked. Never both; see *Lookups and
guesses* above for which is which.

.. warning::

   If only script could open the fold, anything that stops ``queue.js`` running
   would leave those fields unreachable, not just hidden. So the fold is a class the server renders, script toggles, and
   a ``<noscript>`` rule in ``base_finance.html`` undoes. Without JavaScript
   every field is simply on screen, as it was before the fold existed.

   An old copy of ``queue.js`` kept by the browser looks the same: a button that
   does nothing. So :func:`finance.templatetags.finance_extras.asset` changes a
   file's address when the file changes. In production ``collectstatic`` names
   each file after its contents (``data.storage.HashedStaticStorage``); in
   development the address carries the file's modification time.

Guard rails
~~~~~~~~~~~

The subledger is meant to be hard to get wrong. It uses three techniques, in order of preference:

**Remove the option.** The strongest guard is a field that is not on screen.
A revenue form has no ``lnl_spend_category`` or funding request line picker;
an expense form has no ``non_event_revenue_type`` or ``linked_multibill``; and the line picker is
hidden even on an expense unless the chosen fund draws on one. Nothing to
mis-click. The fields are *deleted* in
:meth:`finance.forms.BaseAllocationForm._apply_direction_rules` rather than
validated away, so a revenue form is structurally incapable of submitting
expense routing even with the client-side script bypassed.

Three fields survive on both sides, because each means something on both, and
each is relabeled rather than removed:

* the event: "Linked event" on revenue, "Incurred for event" on an expense;
  see *Costs that belong to one event* below;
* the fund: "Into fund" on revenue, "Fund" on an expense; see *Money coming
  in names a fund*;
* the SGA funding request: "Reimburses request" on revenue, "SGA took back
  money for" on an expense; see *SGA's payments name the request*.

**Offer the likely, gate the unlikely.** Where something is legal but usually a
mistake, the usual case is the default and the exception costs one deliberate
tick. Charging FY25 spending to an FY26 funding request is the worked example:
the picker lists this year's requests, and *"Charge another year"*
widens it. Submitting another year's line without that tick is refused by name:
"This is FY26 spending but FY25 Grant is an FY25 request." The tick is that
rule's *Save anyway*, and is recorded as an override like one. The same
thinking narrows the refund target list to this fiscal year and the one before
(:func:`finance.models.refund_window`): a credit lands within weeks of its
purchase, but those weeks can cross June 30. The queue's refund suggestions
look back no further, so it never suggests a purchase the picker refuses. The
purchase a refund already refunds is always on its own picker, even once that
refund has credited it in full, so the entry can be saved again.

**Put the number where the decision is.** The funding request line picker
lists each request as a heading carrying its year, with its lines indented
under it carrying what is left on each, the way the project pickers nest a
sub-project (:func:`finance.models.nested_option_label` is the format for
both)::

    FY26 · F.26.6 A Term Films
        └ Fixtures — $340.00 left

So the year and the remaining balance are in front of you at the moment you
choose, rather than on a page you would have to go and look at. The headings
are ``<optgroup>``\ s (:class:`finance.forms.FRLineChoiceIterator`), so a
request cannot be picked in place of a line.

**Match what is written down, do not guess at it.** Workday memos routinely
quote the SGA request a purchase was approved under: "Lantern Show Film Rights
(F.26.6)", "Rights for Night Train (F.26.86)". That is the Treasurer's own
reference, recorded at the time, so
:func:`finance.suggestions.suggest_funding_request` matches it against
``FundingRequest.reference`` and offers both the fund and the request line at
high confidence.

When the memo's words name no line (see *Lookups and guesses*), the line is
filled in only when the request has exactly one approved line:
nothing in "(F.26.86)" says which of several lines a purchase belongs to, and
an arbitrary pick would be worse than no pick.

.. note::

   The suggestion table used to ship with twelve "supplier contains stagecraft →
   Consumables" rules and seven "memo contains tape → Consumables" ones. Those
   were guesses about what a vendor usually sells, and they have been removed:
   a suggestion that must be read carefully is not saving anyone anything.

   They cost nothing to lose: every expense line on the FY26 export gets its
   category from Workday's own accounting codes. The ``supplier`` and ``memo``
   match types remain available in the admin for a rule someone genuinely wants.

**Never ask twice for something already recorded.** Choosing a funding request
line fills in the spend category that line was approved for: the
award already said what the money was for, so re-typing it per transaction is
the double data entry this module exists to remove. Only a box the page filled
in itself is ever overwritten: a value chosen by hand survives switching
between lines. The pairing is carried on the ``<option>`` by
:class:`finance.forms.FRLineSelect`.

The queue posts one row at a time over XHR rather than reloading. Reloading
discarded whatever was typed into the *other* rows on screen, and the queue is
designed to be worked a screenful at a time. Errors come back keyed by field so
they land beside the input that caused them. Without JavaScript the same forms
submit, redirect and report through the messages framework exactly as before.
A row waits 30 seconds for its answer (``ANSWER_MS`` in ``queue.js``), on
settling, matching and *Undo* alike. Then it says there was no answer from the
server and can be sent again, with what was typed in the other rows still
there. A save that did land after all refuses the second press with its own
message.

**A page of the queue is drawn and looked up at once.** Its twenty-five forms
hold some 2,600 options, so their dropdowns are drawn in Python by
``forms.QuickSelects`` (the forms' renderer) and not through the select
template, which took a third of the page's time. ``tests/test_forms.py`` holds
its markup to the site's select template, character for character, so a change
to that template has to be made in both. What a line could be about is looked
up once for the page too: ``suggestions.Candidates`` reads the events any of
the page's memos name, the bills with any of its ISD numbers, the multi-bills
for any of its amounts and the purchases any of its credits reverse, and
``suggest_all`` is handed it. Each line is suggested exactly what it would be
alone. Where only the database can say (a name that differs from an event's
only by its capitals, or has a letter outside ASCII, which each database
compares by its own rules; two events equally near the line's date; one ISD
number on two bills) the line asks for itself, as it does on its own page. ``tests/test_page_speed.py`` holds the two to the same
answers, and the page to the same number of queries however many rows it has.

Rules live at the layer that cannot be bypassed, and are then *repeated* higher
up for the error message. The fund/funding-request pairing is enforced in
``ParsedTransaction.clean()`` (so the forms, bulk actions and the admin all
obey it; in the shell, call ``full_clean()`` before saving) and again in ``BaseAllocationForm`` so the message lands on the field
you have to change. Which fund needs a funding request line, and which a
budget line, is ``FundSource.draws_on``, a setting on the row (*Charged to
lines of*: nothing, funding requests or budgets), so it survives SGA renaming
things. Its values are ``FundingKind``'s, so a fund may be charged to a line
when its ``draws_on`` is the line's request's ``kind``;
``models.line_charge_problem`` words every one of these checks, for the model
and every form alike. They are checks the Treasurer can save past (see *Checks,
fixed rules and overrides*); the bulk bars refuse them and say to save the row on
its own. ``FundSource.requires_funding_request`` and ``draws_on_budget``
read it.

Bulk actions get particular attention, being the one place a single click can
be wrong hundreds of times. The ledger's bar refuses to offer a fund that would
need a per-entry FR line, skips revenue rows when asked to apply expense
routing (a database constraint would otherwise turn the whole action into a
500), leaves entries already charged to a funding request alone, and validates
every row individually before writing: anything the rest of the app would have
rejected is reported and left untouched.

Settling in bulk
~~~~~~~~~~~~~~~~

The per-row form is the right tool when the rows differ. When they do not (a
dozen supply orders on one export, every one of them Consumables out of
Legacy) it asks the same two questions a dozen times and gets the
same two answers a dozen times. :func:`finance.views.ingest.bulk_reconcile` is
the ledger's bulk bar pointed at the queue: select rows, answer once, apply.

Each selected line gets one slice for whatever is still left to settle on it,
which is what the single-row form does, so a part-settled line is finished
off rather than double-counted. Every row is then validated on its own and the
failures are named: a bulk action must never be the thing that writes a row
the rest of the app would have rejected.

Four kinds of row are reported and left alone rather than forced:

* **revenue**, because "the same settings" for money coming in means "the same
  event", which is a different question with a different picker and is seldom
  true of a batch. The database refuses expense routing on revenue anyway, so
  including them would take the whole action down;
* **lines with nothing left to settle**, which have nothing left to slice;
* **bills on a purchase order line with money encumbered**, which are named so
  each can be matched to its encumbrance on its own row;
* **anything the chosen settings would invalidate**, named individually.

Every fund is offered, funding-request money included. Choosing a fund that
draws on a request shows a line picker beside it, as on a single row, listing
every open request's lines with the year first, because a selection can span a
July. Each row is checked against its own year, and *Other year* is the
deliberate tick for charging another year's request. A batch charged to one
award is the ordinary shape of a funding request being spent, so leaving those
funds out (as this bar once did) left out the batch it was most needed for.
The ledger's bulk bar still leaves them out: it has no line picker, so every
entry it touched would be left invalid.

The checkbox appears on expense rows only. A revenue row has nothing to offer
this bar, and an empty slot keeps the amounts in their column.

Undoing settling
~~~~~~~~~~~~~~~~

A line settled wrong is usually noticed right after the click, so taking it back
is one click too (:func:`finance.views.ingest.unreconcile`), rather than opening
each slice and deleting it through a confirmation page.

Undo deletes every slice of one bank line, settled or not; slices are marked
Settled in the same click that writes them whenever the line balances, so an
undo that refused to touch settled slices could never undo anything. The Workday
row itself is untouched: it is immutable bank truth, and only what LNL decided
*about* it is being withdrawn.

Undoing a settled line needs ``settle_subledger``, as settling it did. One case
is refused rather than forced: a slice with a refund recorded against it
is load-bearing, since the refund exists to reverse *that* purchase, and the
database will not orphan it. The queue says so instead of returning a 500, and
so do removing the entry on its own page and removing its row, with the X,
on the split. Likewise a funding request line with entries or encumbrances charged to
it can't be deleted from the request's edit page
(``BaseFRLineItemFormSet.clean``).

On the split page a refund is an expense, as on a queue row, even though the
credit line's table shows the money-coming-in columns. It keeps the routing it
took from its purchase (``SplitLineForm._keep_refund_routing``), since its
spend category and FR line are not on the row and would otherwise be posted
blank.

An entry that came from an encumbrance (it names one in ``encumbrance``) is not
deleted but put back on it, by
:func:`~finance.encumbrances.put_back_on_encumbrance`. Deleting it would take the
encumbrance with it: the money somebody set aside weeks ago, and why, none of
which came from the bank line. The two shapes a match writes go back differently:

* **The encumbrance line itself**, which the match that finished it moved onto the
  bank line, goes back to the amount it held just before (``held_before_match``) and
  the description its revision history says it had: the newest version with no
  ``parent_transaction``. So a $200 encumbrance stretched over a $203.55 charge comes
  back at $200.00. A row with no such version comes back under the encumbrance's
  description.
* **A slice drawn off a larger line** has no history from before the match. Its
  money goes back onto the open line it came from (the one on the same
  encumbrance with the same fund, category, FR line, project, event and side)
  and the slice is deleted. If that line has closed since (a later charge took
  it), or the slice has a receipt on it, the slice becomes an open line itself.

Either way the line is dated as an open line of its kind is: a purchase
order's on the day the PO was raised
(:func:`~finance.purchase_orders.encumbrance_date`), any other on the day the
encumbrance was logged (``Encumbrance.logged_on``). Dating a PO line by
``logged_on`` would move it whenever the report was uploaded after the order
was raised: a PO raised 2026-06-15 and uploaded 2026-07-10 would leave FY26 for
FY27 on its first undo, and the balances and burndowns of both years would
change. ``test_po_queue`` undoes both shapes on a PO line and checks the date.
A slice keeps its ``po_line`` (``_slice_from_encumbrance`` copies it), so one
that becomes an open line again is still the PO's, and a later upload never
mistakes it for a hand-made encumbrance it could replace. The
message is a warning that names both changes (the line unsettled and the
encumbrance restored) because the second is easy to miss when only the first was
meant.

Removing one such entry does the same: *Remove* on its own page
(:func:`~finance.views.detail.entry_delete`) and the X on the split's row put it
back on its encumbrance rather than deleting it, with a warning. A line still
open on its encumbrance has nothing to go back to, so *Remove* on its page
deletes it: that much is no longer encumbered, and nothing has to be matched to
cancel a purchase that fell through. When it was the encumbrance's last line,
matched or open, the encumbrance is deleted with it, so none is ever left with
no lines: the encumbrance's own form refuses that too.

**A bill paid from what is taken back.** A bill marked paid with no
``paid_note`` was paid through Workday: the payments received against it covered
it. Undo, *Remove*, the split page and the entry page (relinking a payment to
another event) read the bills the change could uncover before making it
(:func:`~finance.billing.bills_paid_from`), and afterwards take the paid date off
any that what is left no longer covers
(:func:`~finance.billing.unpay_uncovered`), saying so. A bill marked paid by
hand with a note, or one the payments never covered (the events app's old
one-click *Mark Paid*), is left alone. One with a closed event, or when the
person can't bill, stays paid, and the message says it is no longer covered.

In the queue the undo is offered in the row that was just settled, for twelve
seconds, before the row is removed. The row stays in the DOM for exactly that
reason: undoing has to put the Treasurer's own answers back in front of them,
and the only copy of those answers is the form still sitting in that row. The
transaction detail page carries the same action without a time limit, for when
it is noticed later.

Two people at once
~~~~~~~~~~~~~~~~~~

Settling, matching, splitting, undoing, editing an encumbrance, marking a bill
paid: each reads what is left of something and then writes it. So they take
turns. A page that changes money starts by taking one lock
(:mod:`finance.locks`), and whoever comes second waits until the first is saved,
then works from what the first left: the encumbrance's new balance, or a line
with nothing left to settle, which is refused in words.

* **It is one lock for all of the books**, on the Finance configuration row. A
  change finds the rows it touches as it goes (a credit leads to its purchase,
  then to the purchase's encumbrance, then to the bills a payment covered), and
  with a lock on each of those, two people could each hold what the other waits
  for. With one lock they can't. It is held until the request ends.
* **A bill is emailed after the lock is let go of** (``transaction.on_commit``),
  so a slow mail server keeps nobody else waiting. Its PDF is drawn before, so
  a multi-bill's invoice and the total saved agree. An event's own invoice is
  drawn from the event's price now, so its email page warns when that isn't what
  the bill says. An email that can't be sent shows an
  error page, and the bill lists it as *Not sent*.
* **A view that changes money is decorated** with
  :func:`~finance.locks.locks_books`, under its permission checks. The bill
  pages, which are classes, and the purchase order review, which reads its file
  first, call :func:`~finance.locks.lock_books` themselves before they read any
  figure. The admin pages for the same records take it, and so does importing a
  books file. ``test_locks.py`` goes through every finance address: a new page
  has to take the lock, or be listed there with why it needn't.
* **It needs MySQL's READ COMMITTED isolation level**, where each read sees what
  has been committed by then. Django asks for that level unless ``DATABASES``
  says otherwise, so don't set another. SQLite has no row locks and ignores it.

**A page left open** is the slower version of the same thing. An entry's page,
the split page and an encumbrance's page carry what each box held when they
were drawn (:mod:`data.since_opened`, through ``finance.forms.KeepsOthers`` and
``RowSinceOpened``). A save is held back only when two people changed the same
box: what the other person changed elsewhere is kept, and saving again keeps
this person's. An entry's page draws the shared notice; on the other two, each row
says it at the box. The request box and the *Charge another year* tick
aren't saved, so they aren't compared either: they go with the SGA line. A receipt isn't compared. Money is guarded further. An encumbrance's
page and an entry's page send back the amount they were drawn with
(``amount_seen``), and are refused, saying both figures, when it has changed
since. An encumbrance's page is refused too when one of its lines has been
matched whole or removed. The split page adds up the entries on it, so it is refused when the line
has an entry that isn't on the page, or no longer has one that is. Opening the page again is all either needs.

What an entry has to have
~~~~~~~~~~~~~~~~~~~~~~~~~

On the entry page an expense must name its fund and its spend category. Both
are structural: the reports group by them, so a blank makes the line
uncountable. An amount can be typed with either sign, as on the split page: it
takes the Workday line's, or on an encumbrance, that of money going out.

The audit explanation and the receipt are asked for and not insisted on. They
were mandatory, and that made the page unusable for its commonest job: fixing
a spend category chosen wrong three weeks ago meant first producing a receipt
for somebody else's purchase, or inventing a sentence about it. Missing
paperwork is chased afterwards instead: the entry page says plainly when a
receipt is absent, beside the box that takes one, and the ledger has a Receipt column to show
it.

The page asks only what the entry could be. Money going out has no *Refund of* unless it already is one. Money
coming in that already says what it's for (an event, a multi-bill, a refund or other income) folds the other three
under one line (``FoldedBoxes`` in ``finance/forms/entries.py``), which opens by itself when one of them is filled in or has an
error. The account a line was paid from is a plain row, and turns into a warning only when the entry is counted on the
other side.

The encumbrance form asks for one description, of the whole purchase; it
used to ask "What is this for?" as well, which nearly always got the
description typed twice.

Closing an encumbrance
~~~~~~~~~~~~~~~~~~~~~~

An encumbrance stops being one when the real charge is imported, but nothing
makes that happen by itself: the encumbrance was written before Workday had
ever heard of the purchase, so there is no shared identifier and there cannot
be one. The two have to be matched by a person.

The ingestion queue offers that on the bank line itself. Above the routing form
(above, because it answers a question asked earlier than "where does this go")
a line that resembles an open encumbrance carries an *Already encumbered?*
picker listing the candidates, each labeled with what was encumbered, when, and
how far it is from the amount that actually cleared::

    Gaff tape order — $200.00 encumbered Aug 20, 2025 · $3.55 over

An encumbrance with more than one open line is offered whole, with its lines
indented under it (:func:`~finance.suggestions.encumbrance_match_options`)::

    Spring gear order — all 2 lines, $500.00 encumbered Oct 1, 2026 · $3.55 over
      ↳ Lights — $300.00 from Legacy · $203.55 over
      ↳ Cable — $200.00 from SGA Funding Request · $303.55 over

Choosing the whole encumbrance divides the bank line the way its lines are
divided, line by line in the order they were written
(:func:`finance.encumbrances.draw_whole_encumbrance`). Only the last line may
stretch over an estimate's difference: if each could, a $480 line would stretch
over a $500 charge on its own and leave the $20 line beside it encumbered for
money already spent. Choosing one line matches only that line, for an order
that arrives a piece at a time; the bulk bar's *Draw selected* also works one
line at a time.

The ranking behind that list is deliberately **not** symmetric about the line's
amount, because the two directions mean opposite things. An encumbrance smaller
than the charge has failed to cover it and something else will have to; an
encumbrance *larger* than the charge is the ordinary shape of the whole feature,
and scoring it by the raw difference would bury a $1,000 encumbrance under every
$80 stray on an $80 line: the exact row the Treasurer opened the picker to find.
So :func:`~finance.suggestions.encumbrance_match_score` sorts on what an
encumbrance fails to cover first, ignoring a shortfall small enough that the
draw will stretch over it anyway; then on whether the payee is named in what
somebody typed; and only then prefers the tightest sufficient encumbrance, with
the dates last. Nothing is pre-selected, except the encumbrance of a purchase
order line whose invoice Workday lists (see *Encumbrances from purchase
orders*): matching the wrong row files a purchase
against the wrong budget line *and* marks a live commitment spent, and neither
is visible once done.

Choosing one draws that line's share out of the encumbrance. Two things are
decided there rather than left to the person doing it:

* **The date becomes the accounting date.** ``effective_date`` is filled in
  only when blank, so an encumbrance otherwise keeps the day it was *written*.
  A June encumbrance settling a July charge would sit in FY25 while its own
  bank line sits in FY26, splitting one purchase across two fiscal years on the
  ledger, the cash-flow chart and the award balance.
* **Routing is left alone.** Somebody already decided what the money was for.
  The invoice arriving is not new information about that.

Drawing down
^^^^^^^^^^^^

One encumbrance usually pays for more than one bank line. It is often
written for a job and Workday then delivers it as ten invoice lines weeks
apart, so the encumbrance is not consumed by the first line that matches it: it
is *drawn down*, and :func:`finance.encumbrances.draw_from_encumbrance` decides
how much each line takes. Three shapes, and the arithmetic has to tell them
apart because charging the wrong one to a budget line is invisible afterwards:

============================  =========================================================
Encumbrance **larger**        The line takes what it needs; the encumbrance stays open
                              for the rest.
Line larger, **not by much**  Within :func:`~finance.suggestions.encumbrance_stretch`
                              (a tenth of the line to start) the difference is estimate noise,
                              so the encumbrance stretches to cover the line and closes.
Line larger **by a lot**      The encumbrance covers only what it says. The rest of the
                              line stays in the queue to be routed on its own:
                              swallowing the difference would charge the budget line
                              money nobody encumbered.
============================  =========================================================

Both of the last two are a warning, however small the difference
(:func:`~finance.encumbrances.over_encumbered`): the message says how much more
the line needed than was encumbered, and either where the stretch was charged or
what is left to settle. A stretch is money nobody encumbered, even when it is
estimate noise, and it should be seen every time rather than absorbed unnoticed. The queue row's note turns amber for it.

How far an encumbrance stretches is not how near one must be for the queue row
to warn that it is there. That is ``encumbrance_close_enough``, a quarter to start,
because a warning about one that turns out not to fit costs a glance. Both are percents in *Finance configuration*. What a
match drew is stored on its entries, so changing either figure changes no match
already made.

The encumbrance is the row that persists. It keeps its primary key, its author
and its whole revision history across every line it pays for, and only the line
that finishes it off takes the row itself. That is what lets ten Workday lines
map to one encumbrance without the encumbrance's identity churning underneath
the Treasurer: it is the same row in the picker on the tenth match as on the
first, reading down toward zero. ``created_by`` on each drawn slice is the
person settling, while the encumbrance keeps whoever wrote it: two different
facts, and the ledger has room for both.

Ten lines at once
^^^^^^^^^^^^^^^^^

Matching ten lines one at a time works, but it is the same repetition the bulk
bar exists to remove, with a running balance to keep in your head between
clicks. So the queue's bulk bar carries a second action beside *Settle
selected*: tick the rows, pick the encumbrance, and *Draw selected* runs the
drawdown across all of them;
:func:`finance.views.ingest.bulk_match_encumbrance`.

Oldest line first, because that is the order the money actually left and it
makes the result reproducible: the same selection and the same encumbrance
always produce the same entries, whichever order the rows were ticked in. It
stops when the encumbrance runs out, and reports all three outcomes: how much
was covered, and by name what was covered only partly and which lines it never
reached. A batch that half-worked and said only "settled 9 lines" is how the
other half gets found a month later. The line that finishes the encumbrance may
stretch it, exactly as a single match does. The stretch, a line covered only
partly and lines never reached all mean the selection needed more than was
encumbered, so each is a warning.

A row that fails validation is left alone and named, and the encumbrance is
reloaded before the next row. The failed draw had already changed it in memory
before the savepoint rolled the database back, and drawing the next row from
that copy would write the encumbrance onto the refused line.

It takes no routing fields of its own, unlike the ordinary bulk settle: the
answer to *where does this money go* is written on the encumbrance already, and
asking again here would let a bulk action contradict the thing it is drawing
from.

Settling the line the ordinary way instead is the failure this exists to
prevent: it writes a *second* entry, so the funding request line is charged the
estimate **and** the actual, and the only symptom is a balance a couple
of hundred dollars short. Hence the *Maybe encumbered* tag on any row with a
encumbrance of roughly the right size open against it. A row whose entries
already add up and only wait to be settled (*Ready to settle*) has no picker
and no boxes, only *Review & settle*. It keeps the tag, which there says to
remove the entries on the line's page first and then match it.

Nothing here is auto-applied, and nothing is pre-selected but an exact purchase
order match. Matching the wrong row charges a purchase to the wrong budget line *and* marks a live
commitment spent, and neither is visible once done, so
:func:`finance.suggestions.suggest_encumbrance_matches` returns a ranked
shortlist and stops there. It ranks on the amount first (the one signal a crew
member cannot be vague about) then on whether the payee appears in what they
typed, then the tightest that covers it, then on how close the dates are. It
filters only what would be *wrong*
to offer: revenue lines, entries already on a bank line, and encumbrances dated
absurdly far from the charge.

The queue's *Undo* is offered after a match as after any other settle. It goes
through the same view as *Undo settling*, which puts what came from the
encumbrance back on it rather than deleting it (see `Undoing settling`_). The
row's note then stays up as a warning saying so.

Encumbrances from purchase orders
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Most of LNL's spending goes through a Workday purchase order, and Workday's
*Purchase Order Status – CR V2* report lists every PO line for the fiscal year:
its memo, its money, and every supplier invoice charged to it so far. Uploaded
in the queue's Import box (on its own or with a journal export, told apart by
its header (:func:`finance.importers.export_kind`)) it proposes the
encumbrances a Treasurer used to type from each order
(:mod:`finance.purchase_orders`).

**What is encumbered** is the line's *Obligation Amount* less what the ledger
has already been charged for it. The obligation is the goods plus the line's
share of the PO's freight, tax and other charges, which is what the journal
charges the line: Workday spreads a PO's freight across its lines by size and
the report shows each line's share. A journal line is the PO line's when the
report lists its invoice on the line and its Journal Line Memo is the line's
memo (:func:`~finance.purchase_orders.ledger_charges`). When one invoice has the
same memo on two lines, the nearer amount decides, and between equal amounts each
line takes one charge in turn. Every invoice on the
first real report that was already imported matched that way, and the figure it
gives agreed to the cent with Workday's own *Obligation Amount Remaining* on
every open line. The ledger is used rather than that column so that, when the
journal export is behind, the encumbrance is there for the invoices still to
arrive. A journal line counts as soon as it is imported, settled or not, so an
invoice waiting in the queue is never encumbered a second time. A closed PO is
never encumbered.

**The same purchase encumbered twice.** Someone may type in an order that is
already encumbered. A new encumbrance for the same total as one still
open, sharing a distinctive word, a PO number or its name (a year or a small
number is nothing alike), is stopped by a
check (``encumbered-twice``, :func:`~finance.purchase_orders.twin_encumbrance`)
that links to it.

**Nothing is written on upload.** The report is staged like a journal export
and shown on a review page (``queue/upload/purchase-orders/``,
:func:`finance.views.ingest.po_review`), read again from the staged file on
every visit so it reflects the ledger as it is. Each proposal is a tick box:

* *New*: an open line with nothing encumbered for it. Its boxes are filled by
  :func:`~finance.suggestions.suggest_all`, exactly as a queue row's are: a
  :class:`~finance.models.PurchaseOrderLine` reads like a journal line (memo,
  supplier, worktags, date, amount), because it is the line that will arrive
  later with the same memo. It starts on the side of its account, as its
  journal line will (``AccountLine``, shared by both).
* *Replaces your encumbrance*: a hand-made open encumbrance line that looks
  like the order: within 25% of the goods or of what is to be encumbered, for
  one PO line, the lines of one PO on one fund, or all of a PO's open lines,
  and naming the supplier (its first word that isn't one of ``COMMON_WORDS`` or
  a single letter, so "Home" of "The Home Depot"), the PO number, a distinctive
  word of a memo or item, or the SGA line a memo names. The report has no requisition
  number, so this is a resemblance and is only ever proposed. Applying it
  replaces the hand-made line inside its own encumbrance and keeps its routing:
  the Treasurer's encumbrance beats the memo (``kept`` captions). It arrives
  unticked when it fits other lines as well.
* *Needs you*: what saving it as filled in would be refused for, said before
  anyone clicks: an org code that is neither account, a request number lnldb
  doesn't have, a fund that draws on a request with no line, an SGA line the
  form doesn't offer for the encumbrance's date (another year's, which a closed
  year's PO dated into the next one names, or a closed request's), or no spend
  category. Unticked. Only a request number, or a budget line's Request ID,
  decides the fund from a memo, so a
  memo that names another fund in words is pointed out, not obeyed.
* *Charged, then credited back*: invoiced at some point, nothing invoiced
  now, still open: the supplier's invoices were credited back and Workday kept
  the line. The report can't tell a canceled order from one the supplier will
  bill again (an Amazon order whose delivery was never received in Workday looks
  exactly like this), so the lines are unticked and the page lists the PO
  numbers in case procurement should close them.

An encumbrance always stays on the SGA line (a funding request's or a
budget's) that its memo names, even past what the line has left. Nothing is
ever moved to another fund to make it fit: the Treasurer chose (2026-11-29) a
warning instead, saying how far over it goes
(:func:`~finance.purchase_orders._over_warning`). What the line has left counts
the PO line's journal lines that are imported but not yet settled as if they
were (:func:`~finance.purchase_orders.waiting_in_queue`): a credit waiting in
the queue gives money back to the line, and a charge waiting there uses it. That
is what keeps a supplier's tangle of credits and re-invoices from reading as a
shortfall, as it did on the first real report, where a credit sat unsettled in
the queue. Proposals on one SGA line in one upload add up.

What is still to come is the obligation less the ledger's charges, never the
report's invoice list. On that order the supplier kept shipping the wrong part,
billing each shipment and crediting the bill; Workday listed four bills and two
adjustments on the line, and only one adjustment ever reached the journal. A
bill and its credit cancel out however often it happens, and a bill that never
posted changes nothing. A line the ledger has charged past its order is not
encumbered and not counted as "charged in full" either: it is listed in
``Review.over_charged`` and warned about under the sections, since a credit
should follow.
Each line is dated the PO's Document Date, the day the money was
committed, or the first day of the next open year when that year is closed
(:func:`~finance.purchase_orders.encumbrance_date`). A PO's new lines go in one
encumbrance named for the supplier and the PO; every line points at its PO line
(``ParsedTransaction.po_line``), and keeps pointing at it once matched.

Applying records the report too (:func:`~finance.purchase_orders.save_purchase_orders`):
``PurchaseOrder`` and ``PurchaseOrderLine`` hold what Workday last showed,
updated in place and saved only when something changed, so their history in
django-reversion has a version per change rather than per upload. Unlike bank
lines they are a status report, not the record of what happened, and no money
lives on them. A second upload proposes nothing already encumbered.

**Keeping in step.** A later upload also looks again at every PO line that has
open encumbrance lines (:func:`~finance.purchase_orders._keep_in_step`).
Hand edits stand: it proposes a change only when Workday's figure moved, or
the ledger shows the encumbrance short.

* *Changed in Workday*: the line's Obligation Amount differs from what the
  last applied upload saved. The encumbrance moves by the same amount, so a
  Treasurer's own change to it is kept. A cut left unticked or skipped is
  offered again by the next upload, no longer ticked: until it is made,
  ``last_obligation`` keeps what was ordered before it, while the line shows
  Workday's amount. It isn't offered while a charge for the line waits in the
  queue. Also here: a line holding less than
  the obligation less the ledger's charges, with nothing for it waiting in the
  queue; a credit settled without going back on the encumbrance leaves that.
  Ticked. A line split between funds is changed in proportion
  (:func:`~finance.purchase_orders._spread`, adding up to the new figure to the
  cent), with the usual over-the-SGA-line warning on any increase.
* *Finished: release what's left*: the PO is Closed or Canceled, a Workday
  cut leaves nothing, or the ledger has charged the line in full or past it.
  Ticked unless Workday still shows money remaining on a line the ledger says
  is charged. Applying deletes the open lines, and the encumbrance with them
  when nothing else is left on it, as *Remove* does. The same section lists,
  **unticked**, a hand-made open encumbrance line that looks like a PO line the
  ledger has charged and that won't be charged again
  (:func:`~finance.purchase_orders._charged_already`, the *Replaces* resemblance
  against the charged amount, and only for lines logged no later than the last
  charge). That is the double count left by settling the charge the ordinary
  way, which the first real report found on one small order.

While a charge for the line is still waiting in the queue, the ledger's figure
isn't judged: matching it will draw on the encumbrance, and until then the line
looks charged twice. A closed PO in that state is counted, not released. Each
change carries what the encumbrance held when the page was drawn
(``held-<key>``); if it holds something else when the page is posted, the
change is left alone and named, as is one whose lines changed between the post
and the write (:func:`~finance.purchase_orders._adjust`). The button says what
it will do (:func:`~finance.purchase_orders.apply_label`). With nothing ticked it
reads *Save the purchase orders*, and still saves the report: its invoice numbers
are what match the charges in the queue.

The review also lists POs with money encumbered that the report doesn't
contain, and a line gone from a PO it does contain
(:func:`~finance.purchase_orders.missing_orders`), since the report
should be the whole fiscal year. After applying,
:func:`~finance.purchase_orders.obligations_check` gives one message per
account: Workday's Obligation Amount Remaining on the report's open lines
against what is encumbered on them, how much of the difference is lines with
nothing encumbered, which way the rest goes (a journal export older or newer
than the report), and what is encumbered by hand off any PO. On the first real
report the whole difference was the lines charged and credited back.

An encumbrance made from a PO shows Workday's side on its page
(:func:`~finance.purchase_orders.workday_status`): the PO's status and, per
line, what was ordered, invoiced and still to charge, what is encumbered, and
receipt and payment status, as of the last upload. Its lines name their PO line,
and in the ledger an open encumbrance line's *Workday ref* is its PO line.

**When the charges arrive.** :class:`~finance.purchase_orders.POLineIndex`
finds the PO line a journal line belongs to. It is *exact*
(:class:`~finance.purchase_orders.POMatch` ``exact``) only when the report lists
the line's own invoice on that PO line and the memos are the same, and, where
one invoice carries the same memo on two lines, the listed amount is the line's
own. An invoice the report doesn't list yet, on an open PO with the
same supplier and memo and money encumbered, is a near match. The queue builds
one index per page; single views use ``POLineIndex.for_transaction``, which
loads only the PO lines naming the invoice or the memo.

* An exact match with open encumbrance lines puts ``po-<po line pk>`` first in
  the *Already encumbered?* picker, selected, with a caption naming the
  invoice; a near match is first but not selected.
  :func:`~finance.views.ingest.match_encumbrance` draws a ``po-`` choice with
  :func:`~finance.encumbrances.draw_po_line`, which divides the charge between
  the PO line's open lines in proportion (each line stretches by the same
  fraction, within ``encumbrance_stretch``) and warns when the PO line is
  charged past its order (:func:`~finance.purchase_orders.over_order_warning`).
  A slice drawn off a line keeps its ``po_line``.
* **A bill already imported when its PO line was encumbered** was left out of the
  amount (``POLineIndex._left_out``). It is offered with a caption saying so, not
  selected, not guarded and not in *Match & settle all*. It is settled the
  ordinary way. A slice, and a line that a credit puts back, keep the
  ``created_on`` of the encumbrance they came from, which is what this goes by.
* **A PO line's encumbrance divided by hand** on its page stays one: the lines
  added take the PO line whose money they took over
  (:func:`~finance.encumbrances.keep_po_line`). A line added on top, for
  something else, has none.
* *Match & settle all* (``bulk_match_purchase_orders``) takes the exact matches
  the queue listed, re-checks each, and draws them oldest first.
* **The double-count guard.** ``reconcile`` and the split page
  refuse to settle an exact match with money encumbered unless
  ``settle_anyway`` is posted. That is recorded as an override
  (``po-double-count``), and the revision comment says "Settled despite open
  encumbrance on <PO line>". ``bulk_reconcile`` skips such lines
  and names them. Credits are never guarded.
* **Credits.** A credit on a PO line gets *Refund of* from
  :func:`~finance.purchase_orders.suggest_po_refund_target`: the purchases
  charged to that PO line for exactly the credit's amount, or with none of those
  the ones the credit fits, filled in when they are all
  charged the same way. When the purchase refunded was drawn from an
  encumbrance and the PO is still open,
  :func:`~finance.purchase_orders.give_back_to_encumbrance` puts the credit back
  on that encumbrance (at most what the purchase drew, less what earlier
  credits gave back) and records it in
  ``ParsedTransaction.returned_to_encumbrance``. Undo, the split page and
  *Remove* take it off again
  (:func:`~finance.purchase_orders.take_back_from_encumbrance`), or say how much
  a later bill has drawn already and has to come off by hand if that bill is
  undone too (:func:`~finance.encumbrances.credit_spent_since`), and changing a
  refund's purchase or amount, or making it income, moves the money to match
  (:func:`~finance.purchase_orders.move_refunded_money`). So a supplier
  that ships the wrong thing, bills and credits over and over leaves the
  encumbrance where it started.


Uploading, reviewing and applying safely
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A review of the first build (2026-11-30) found ways the page could write the
wrong thing, or refuse the right one. Each rule below is what stops one, and
each has a test in ``test_purchase_orders`` or ``test_po_queue``.

**Sorting the upload.** The Import box takes one or two files, and
:func:`~finance.views.ingest._sort_uploads` reads each header with
:func:`~finance.importers.export_kind` to tell a journal export from the report.
Two of one kind are refused ("Upload one at a time"). A single file whose header
is neither is still handed to the journal importer, whose error names the
headings of both exports, so the Treasurer can see what is missing. But a file that is neither, chosen *with* another
file, is named as "neither a journal export nor a purchase order report". If it
were counted as a journal, a real journal beside it would be refused as "two
journal exports", which points at the wrong file.

**Permission.** The review page writes encumbrances, so it needs
``edit_subledger`` as well as ``import_workdaytransaction``. ``upload`` checks
the same pair before it stages a report. Without ``edit_subledger`` it says why
and stages nothing, and a journal export uploaded with the report is not
imported either, so the Treasurer re-uploads it alone rather than half the
upload going through. Before this check, such a user was redirected to a 403,
with the staged report left in their session.

**PO numbers.** ``PurchaseOrder.number`` holds 32 characters
(``PO_NUMBER_LENGTH``). A longer number is a row error, listed with the rows
that couldn't be read. It used to be cut short on the model while the report's
lines stayed keyed by the full number, so the next upload looked up the full
number, didn't find it, and failed on the unique constraint. Workday's numbers
are a dozen characters, so a longer one is a column read wrong, not a real
order.

**Who it is for.** A hand-made encumbrance names the order when it contains the
supplier's *brand*: :func:`~finance.purchase_orders._brand`, the supplier's
first word that isn't in ``COMMON_WORDS`` and isn't one letter. Taking the
first word as it stood made "the" the brand of *The Home Depot*. Almost every
description contains "the", so any hand-made line within 25% of a Home Depot
line became a ticked *Replaces* group, which deletes the hand-made line when
applied. Now "Lamps for the spring show" is left alone and "Home Depot run" is
proposed.

**SGA lines the form can't hold.** A line goes under *Needs you* when the SGA
line its memo names isn't one the form can offer
(:func:`~finance.purchase_orders._not_offered`). The form offers only the open,
chargeable lines of the encumbrance's own fiscal year
(``BaseAllocationForm._offer_lines``), and a pre-fill it doesn't offer is
dropped without a word (``_offers``). Without this check, the group showed as
ticked and ready, its SGA line box rendered empty, and Encumber failed the
fund's "needs an SGA line" rule. Applying is all or nothing, so one such line
stopped every other ticked line from being written. The usual cause is a closed
year: ``encumbrance_date`` moves a closed FY26 order to 2026-07-01, and its memo
still names an FY26 line. The warning names the line, both years, and the
closed year's new date, and asks for the line to be picked, with *Charge another
year* ticked if it really is the old one. A line on a closed request, or one SGA
approved nothing on, gets the same treatment.

**Errors only on ticked lines.** Only ticked groups are validated, but every
row's form is bound to the POST. The template's ``form.errors`` would run
validation on an unticked row too, and show "This field is required" under a
*Needs you* line the Treasurer had deliberately left alone. So a row's errors are
shown only when its group is ticked.

**Lines gone since the page was drawn.** Each group posts ``label-<key>`` with
its tick, carrying the label the page showed (``26000002-PO · line 2``). A tick
whose group no longer exists is named by that label in the warning, instead of
by its raw field name (``apply-l-26000002-po-2``).

**Applying the same page twice** (a double click, or the page applied in two
tabs) writes each line once. Building the review is slow (``suggest_all`` and
a form per line), so a second click is easy to make. Three things stop it from
writing the lines again:

1. ``po_review.js`` disables Encumber on submit. It turns the button back on
   when the page is restored from the browser's back-forward cache, since the
   page would otherwise reappear with the button dead. The button has no
   ``name``, so disabling it changes nothing in the POST.
2. The page takes the books' lock before it works the review out (*Two people at
   once*), so the second POST waits for the first and then finds the lines
   encumbered, with nothing left to propose. It names them in the warning.
3. Each group that adds lines (*New*, *Needs you*, *Credited*, *Replaces*) is
   skipped and named when any of its PO lines already has an open encumbrance
   line (:func:`~finance.purchase_orders._encumbered_since`). The review only
   proposes such a group for a PO line with none, so one found now was written
   after the review was worked out. *Changed* and *Finished* groups have their
   own check, against ``held-<key>`` and in ``_adjust``.

Where the lock does nothing (SQLite), two requests can still try to insert the
same new order, and the second fails on the unique number. ``apply_review`` is
atomic, so that second request writes nothing, and ``po_review`` catches the
``IntegrityError``, says the report was being applied elsewhere, and redirects
to the page, which is rebuilt to show what is left.

**Who made it.** An encumbrance created for a PO by an upload records the
person applying it in ``created_by``, as a hand-made one does. The lines in it
already did.


Costs that belong to one event
------------------------------

``linked_event`` belongs to both directions, as the fund and the SGA funding
request do. On revenue it means "this is what the event earned"; on an expense
it means "this cost was incurred for that event". The sign of the amount
already separates the two readings, so no second field is needed.

The case that forced it is the sub-rental: LNL hires a console for one show and
the invoice is that show's cost, passed straight through, sometimes with a
sub-rental fee on top. Until this existed, a database constraint made
``linked_event`` revenue-only and there was nowhere to record it. The constraint
now forbids only ``non_event_revenue_type`` and ``linked_multibill`` on the
expense side.

Such an expense takes its spend category automatically, from whichever
:class:`finance.models.SpendCategory` carries ``is_event_passthrough``: seeded
as "Event - Sub-Rental", and editable on the category's admin page. The linked
event already says what the money was for, so making the Treasurer also choose
a category is a question with no useful answer; an explicit choice is never
overwritten.

Note that these expenses stay out of the charts of payments in Analytics. Those read
:func:`finance.calculators.revenue_rows`, which selects on the sign, so a cost
billed to an event never reads as income from it.

Finding the event
~~~~~~~~~~~~~~~~~

A rental invoice's memo is written by whoever placed the order, not to a house
format, so the event turns up three ways: in brackets (``DT projector rental
(Quilt Show D25)``), as the whole description, or folded into prose (``WPI Paper
Lantern Festival lighting and sound rental``).
:func:`finance.suggestions.suggest_expense_event` treats them as the two kinds of
answer every suggestion here is one of:

* **An exact name** (a bracketed segment, the description or the memo whole,
  matching an event outright in the term the memo names (or, with no term code,
  within six months of the charge)) fills the box in, captioned as coming from
  the memo. It is somebody writing down which show the money was for.
* **A resemblance** is only looked for on a line that looks like an event cost
  (the pass-through category, or a memo saying "rental"), and is only ever one
  chip. Events from two months before the charge to one after are scored on the
  distinctive words their name shares with the memo, with half a word more for
  an event that billed its client for hired gear and a whole one more when that
  was at about this price. The chip is offered only
  when one event leads outright: being nearer in date is not evidence of which
  show it was.

**A term code says which year.** ``D25`` is the spring-2025 D-term, and the
Theatre department bills projector hire in batches, so ``DT projector rental
(Quilt Show D25)`` arrives in October 2025, nearer to the *next* spring's Quilt
Show than to the one it paid for. Stripping the code and taking the nearest
event filled in the wrong year on the real FY26 export. So when the memo carries
a term code, :func:`finance.suggestions.term_window` turns it into that term's
days (three weeks' slack either side) and both the exact match and the guess
look only there; with no code, the exact match looks six months either side of
the charge. A show from another term is left blank rather than filled in.
The term's days are WPI's own, from :mod:`events.terms`, where it is typed in;
a memo's ``E`` is E-Term 1 and 2 together. A year nobody has typed in, and
``CM`` (Commencement, which is no term), go by rough months
(``WPI_TERM_MONTHS``): it only narrows where the suggestion looks. A code counts only
when its term is within a year of the line's own date, because products look like
codes too (``A24`` rights, ``E26`` lamps).
Event names are matched with and without their term code, since lnldb has both
``Winter Talent C26`` and ``Paper Lantern Festival``.

A line in the pass-through category with no event filled in is tagged
*Which event?* in the queue and its **More** fold opens, because the event is
the one thing that makes the cost count against the show.

The event can also be named on an encumbrance (a sub-rental is booked before
its invoice exists, which is exactly when somebody knows which show it is for)
and drawing the encumbrance down carries it onto every bank line it pays for.

.. note::

   Two places used to lose the link. The split page rendered neither
   ``linked_event`` nor ``audit_explanation`` on expense rows, although its form
   saves both, so re-saving a split posted them blank and wiped them. The
   encumbrance form showed the picker (it is declared on the base form) but
   left the field out of ``Meta.fields``, so a ModelForm threw the choice away.
   ``test_detail`` now asserts that every model field the split form saves is on
   the page.

What each event made or lost
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The *Events* page, a panel on each event's Billing tab, and a dashboard list of
the events that cost more than they brought in all use the same sums
(``calculators._event_figures``; the panel's are
:func:`finance.calculators.event_financials`). Four of its figures are decisions
rather than arithmetic:

**The year is the year the event ran.** All of an event's entries count, in
whatever fiscal year each one landed. A late-June show is billed in July; counting
its revenue and its rental in different years would report half a show twice.
The ledger's ``?event=`` filter sets the year aside for the same reason, and
says so.

**Billed is the latest bill, not the total.** A second Billing row for one show
is nearly always the first one corrected. A multi-bill covers several shows
with one figure, so each show's share is split by what it would have cost alone
(``cost_total``), evenly if none has a price, with the odd cents going to the
shows that lost most to rounding so the shares add up to the bill.

**An encumbrance is set aside, not spent.** It is shown beside the cost and left
out of the margin, which would otherwise report a loss that may never happen.

**A cost SGA pays for is not LNL's.** A cost charged to a funding request or the
SGA budget is still a cost of the event, and is shown as one, but SGA pays for
it: after the spending or before. The margin is what came in less what LNL
paid itself, so such a cost never makes an event a loss. That matters from
FY27, when an SGA-funded show (``Event2019.is_sga_funded``) is charged only for
its rentals and one-off charges: it can have costs and a small bill, or none,
without having lost anything. LNL's own money spent on it is still a loss.

Rentals are compared separately: what the event billed its client for hired-in
gear plus LNL's rental fee, against the linked costs in the pass-through
category that LNL paid. A hire that cost more than both is flagged.

Each event also says where its bill stands and what is still owed on it. The
flags that compare lnldb's *paid* date with the ledger, and the *Mark bill
paid* button, are described under *What clients owe*.

Fund balances and the year end
------------------------------

Workday reports one balance per account: 226-AG holds this much and 315-AG
holds that. What it cannot say is how much of that figure is LNL's own money
and how much is this year's SGA budget, and at June 30 that split decides what
happens to the money, because the two behave in opposite ways. The *Balances* page keeps
the split and proves it adds back up to Workday's figure.

How SGA pays, and what that does to a balance
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

SGA funds clubs three ways, and each fund says which way it is paid
(``FundSource.behaviour``, a hard-coded choice because the close branches on
it):

=========================  ========  ===========================================
Fund                       Held in   At year end
=========================  ========  ===========================================
Legacy                     226-AG    **Carries forward.** LNL's own money: event
                                     billing and everything else LNL earns.
SGA Budget                 226-AG    **Unspent returns to SGA.** Deposited
                                     before the year's spending. A positive
                                     balance on June 30 is owed back, and an
                                     overspend has to be covered from Legacy.
SGA Funding Request        226-AG    **Reimbursed after spending.** LNL spends
                                     first; SGA pays back what was actually
                                     spent, never the award. The balance is
                                     negative in between, and that negative is
                                     money SGA owes LNL.
SGA Mandatory Transfer     315-AG    **Carries forward.** Projection's yearly
                                     allocation, deposited automatically.
=========================  ========  ===========================================

The carry-forward fund held in an account is that account's *own money*
(:func:`~finance.models.account_own_funds`). It holds whatever the account had
when the books started, and it is what the queue fills in when nothing on a
line names another fund.

SGA reference numbers
~~~~~~~~~~~~~~~~~~~~~

SGA numbers every funding request as ``[letter].[year].[number]``. The letter
is the body that approved it, by the size of the ask: **A** for the
Appropriations Committee, **F** for the Financial Board, **S** for the Senate.
Nearly every request is heard by one of those three. Exec hears a few, numbered
**E** (``SGA_BODIES``). SGA's Cabinet and chair-exec almost never hear one, and
their letters are not known, so lnldb does not accept them; add the letter to
``SGA_REFERENCE`` and ``SGA_BODIES`` once one is seen. The year is the last two digits of the fiscal year, so every
FY2027 request has 27 in the middle. The number counts up within each body's
year, so A.27.16 and F.27.16 are two different requests. Mandatory transfers
have no number, and a budget has none of its own; any number in that format in a
memo means funding-request money. A budget's *lines* have a four-digit Request
ID instead (``BUDGET_LINE_NUMBER``); see *SGA budgets*.

SGA's numbering sometimes goes wrong and issues a number with **?** for the
letter, such as ?.27.16. That is still the request's number, because SGA's own
memos quote it, so it is accepted and read like any other. It names no body,
so the request page shows no *approved by* for it.

SGA has also approved a request without numbering it at all (a film
request), and LNL's own records write the missing number as **X**. So either
the letter or the number may be **?** or **X** (``UNKNOWN_PARTS``):
``?.25.X``. The two mean "SGA never gave it" and are compared as the same
(``reference_key``), so a memo quoting ``?.25.?`` finds a request saved as
``?.25.X``. ``FundingRequest.is_unnumbered`` says whether the number is
missing; the request page and the FR Report Form say so, and the report form
warns that SGA's form asks for a number. An unnumbered request never takes part
in the near-miss rule below: it shares its number with nothing.

A funding request's reference is held to that format, and its year has to be
the request's own. The queue only reads A, F, S, E, X and ? out of a memo, so
"Invoice B.25.12" is not taken for a request.

**When several requests share a number.** The queue matches a memo's number
through ``requests_numbered``. When more than one request has it (two
unnumbered requests in one year, or the same number entered twice by mistake)
it fills in neither, and the row's warning names them all so the Treasurer
picks.

**When the letters disagree.** LNL's FY27 memos quote A.27.16 while lnldb holds
F.27.16, and A.27.81 beside F.27.81. By SGA's numbering those are different
requests, so the queue never treats them as one. When a memo's number is not in
lnldb but the same year and number exist under another letter, the row is
tagged *A.27.16 or F.27.16?* and that request's line is offered as a chip, not
filled in. The fund is still filled in, because the memo has said it is
funding-request money whichever request it is. Only the Treasurer can say
which side has the typo. A ? number takes part the same way: a memo quoting
?.27.16 while lnldb holds F.27.16, or the other way round, is tagged
*?.27.16 or F.27.16?*, because SGA may since have given it a letter.

SGA budgets
~~~~~~~~~~~

A budget is a :class:`~finance.models.FundingRequest` with ``kind='budget'``
(:class:`~finance.models.FundingKind`), not a model of its own: it has lines,
burndowns, encumbrances, refunds and *Closed* exactly as a request does. What
differs is where SGA's money comes from (deposited at the start of the year,
unspent money returned at its end) and a few shapes, all held in
``FundingRequest.clean()`` so the admin obeys them too, and the shell does when
``full_clean()`` is called:

* **One a fiscal year**, named for that year: the name gives the budget's
  own year (FY27, FY 27 or FY2027). Both are checks the Treasurer can save past
  (see *Checks, fixed rules and overrides*); with two budgets in a year, the
  queue fills in neither, unless the memo quotes a Request ID only one of them
  has.
* **No number, side or opening figure of its own.** Each line carries a
  four-digit Request ID (``FRLineItem.number``; ``request_id`` would read as a
  key to a request), unique within the budget unless saved past that check,
  and its own ``is_projection``.
  ``reference``, ``is_projection`` and ``owed_at_books_start`` are cleared on a
  budget.
* **Categories** (:class:`~finance.models.BudgetCategory`) nest a budget's
  lines one level deep; they are the Treasurer's own, per budget, and
  unrelated to spend categories. The edit form has a ``BudgetCategoryFormSet``
  beside the lines. A line names its category by key (a saved category's pk,
  or ``new-<n>`` for one added on the page) because a new category has no pk
  until it is saved; ``js/fr_lines.js`` writes each line's key and place from
  where its row sits, the view saves the categories first, and
  ``BaseBudgetCategoryFormSet.by_key`` resolves the keys
  (``views.projects.category_blocks`` lays the form out). Removing a category
  leaves its lines with none; a category may be empty.
* **The type is fixed once money depends on it**: anything charged to its
  lines, or SGA's payment naming it (``has_money``).

Every line, of a request or a budget, has ``amount_requested`` and
``amount_awarded`` (labeled *Approved*). Both may be blank. A blank approved
amount is SGA not having decided, shown as ``?`` *Pending SGA Approval*; ``0``
is a line SGA denied, shown as ``$0`` *Denied* (the ``approved`` and
``requested`` template tags). Both are offered when charging, labeled
*pending SGA approval* or *denied by SGA*, but never filled in by a suggestion
(``FRLineItemQuerySet.chargeable``), and ``ParsedTransaction.clean`` stops an
entry newly naming one with a check the Treasurer can save past; a refund follows
its purchase regardless. The PO report's review only fills in approved lines.
Once anything is charged to a line, blanking its approved amount or cutting it
below what is spent is a check too. Totals
(``FundingRequest.total_awarded``, :class:`~finance.models.LineTotals`) add up
the decided lines and count the pending ones; ``approved_known`` is false only
when none is decided. Lines have no project: requests and budgets don't need
one, and migration ``0005`` dropped ``FRLineItem.project_tag``.

A budget's deposit and the money it returns are SGA's payments naming it, in
the same ``ParsedTransaction.funding_request`` box a reimbursement uses: money
in is ``total_deposited``, money out ``total_returned``, and
``left_in_account`` is what is deposited, less returned, less spending that has
reached Workday. ``sga_receivables`` and the FR Report Form leave budgets out:
SGA never owes on one.

**Charging.** Spending from a fund whose ``draws_on`` is ``budget`` (SGA
Budget, set by migration ``0005_sga_budgets``) names a budget line, and spending
from other funds doesn't (``line_charge_problem``). Money coming into that fund
names the budget (SGA's deposit), and money out of it with no line is
money returned to SGA, naming the budget too. Each is a check that can be saved
past (see *Checks, fixed rules and overrides*). An entry on a budget line takes
the line's own side (``FRLineItem.side_is_projection``); a deposit or a
return stays on its account's side, as a budget has none
(``_adopt_partition_from_funding_request``). A side is copied onto each entry
when it is saved, so it can't change once entries depend on it:
``FRLineItem.clean`` and ``FundingRequest.clean`` refuse the change, and the
forms lock the box (``BaseFRLineItemFormSet.add_fields``,
``FundingRequestForm``). Moving the entries instead would reach into settled
entries in closed years, so it is done only on purpose, with a reason: *Move to
Projection / Event Production* (see *Ways through*).

**Pickers.** ``open_fr_lines`` offers both kinds; ``FRLineChoiceIterator``
heads a budget's lines one ``<optgroup>`` per category (``FY27 · Budget ·
Consumables``, then *No category*), and ``nested_label`` leads with the
Request ID. Each line ``<option>`` and each request ``<option>``
(``FundingKindSelect``) carries ``data-kind``; each fund ``<option>`` carries
``data-draws-on``. ``routing.js`` rule 1 shows only the kind the fund draws
on, and relabels the boxes from their ``data-budget-label`` (*Budget*,
*Budget line*, *Deposit for budget*, *Returned to SGA from budget*). The
ledger's bulk fund bar leaves out every fund that draws on lines.

**The queue.** ``parse_memo`` reads a Request ID off the end of a memo
(``BUDGET_LINE_IN_MEMO``: ``(4521)`` or a last field ``4521``) into
``MemoFields.budget_line``, never alongside a request number.
``suggestions._budget_spending`` takes the budget of the line's fiscal year:

* a Request ID that is one of its approved lines fills the fund, the budget,
  the line and the line's spend category (``MEMO``), at ``MEDIUM`` with
  "check it" when the memo's middle field fits none of the line's names
  (``hint_fits_line``);
* a line pending approval or denied, a Request ID the budget lacks on a line
  tracked "SGA Budget", or a year with no budget is a warning, with its own
  tag (``warning_label``) and, for a missing budget, an *Add budget* link
  (``unknown_budget``);
* Tracking "SGA Budget" without a Request ID fills the fund and the budget
  (``EXPORT``), and a line only when ``match_budget_line`` finds exactly one;
* a four-digit number nothing else ties to the budget is ignored.

SGA's own journal entries tracked to the budget (``_budget_payment``) are the
deposit, for that year's budget, and money going back, for last year's budget
while it has money left (unspent money goes back around June 30), else this
year's. The dashboard's *SGA funding burndown* lists budgets after requests;
the side filter narrows a budget to that side's lines (``LineTotals``). The
ledger's *SGA line* column shows a budget line as ``4521 Gaff tape`` and SGA's
payments as *deposit for* or *returned:*.

The Budget Report Form is described under *The Budget Report Form* below.

Money coming in names a fund
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``fund_source`` is now on revenue as well as expenses: *Into fund* on the
queue, the split page and the entry page, required on all three. A balance
cannot be worked out without both directions. The SGA budget's deposit is what
the year's budget spending draws down, and a reimbursement lands in the
funding-request fund and brings it back toward zero. The queue fills it in:

1. a request number in SGA's journal entry means the funding-request fund (a
   reimbursement quotes the request it repays; a supplier's credit quoting one
   is a refund, and takes its fund from the purchase);
2. Workday's *Tracking* worktag, exported from FY27 on, names the fund in words
   ("SGA Budget", "Student Org Legacy Funds"), matched through each fund's
   ``workday_tracking_values``;
3. a Workday Fund code, as before;
4. the account's own money, so Legacy on 226-AG and the mandatory transfer on
   315-AG;
5. the stated default, for a line on no known account.

The spend category and funding request line stay expense-only, and the
database still refuses them on revenue.

How the balances are worked out
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Nothing is stored. :mod:`finance.balances` works every figure out from the
ledger each time it is asked, so a June purchase imported in August corrects
last year's closing balance and this year's opening at once. For one account:

**The books start** on the first day of the fiscal year of the earliest
imported line (:func:`~finance.models.books_start_date`). It is not a setting:
every line imported is counted and settled, so importing an older export moves
the start back to meet it.

**Cash** comes from a *Workday balance* (:class:`~finance.models.BalanceCheckpoint`):
what Workday said the account held at the end of a day. The earliest one
entered is the anchor, and every other day is that figure plus or minus the
lines in between, counting backwards as well as forwards. Today's balance is
enough to work out what the account held when the books started. Each later
Workday balance is a check, and a difference means lines are missing from the
ledger, a figure was copied wrong, or a line posted after the balance was read.

**Workday's revenue** is a separate export. Workday's report sorts lines into
columns by ledger account, and the export behind a figure holds that column
only: checks and cash sale forms (56000 Contributions, 59500 Other Income) are
under *YTD Revenue*, and everything else, Internal Service Deliveries on 70050
included, under *YTD Expenses*. The two exports have the same columns, so both
go through the one importer into the queue, and nothing in lnldb tells their
lines apart. A check that is in a Workday balance but not imported sits inside
the derived opening, because the anchor holds it and no line says so.

**A fund's balance** is every entry on a Workday line charged to it since the
books started, Pending ones too: money in, less money out (net of refunds, which un-spend rather than earn),
plus or minus transfers. The account's own money also holds the opening cash.

**Unsettled** is whatever part of the lines has no entry yet, in a row of its
own. With that row, the funds always add up
to the cash, so a half-finished queue makes the split vague rather than wrong.

**An event's costs wait for its payment.** An expense (or a refund of one) on a
fund that carries forward and is linked to an event, whatever its spend category,
is not taken from that fund until the event is paid for. Until then it sits in
*Event costs awaiting payment*, a row of its own that counts the events it waits
for, so a big sub-rental for a show
the client has not paid yet doesn't make Legacy look short. An event is paid for
on its bill's *Paid on* date: the bill that stands for it, as
:func:`~finance.calculators.latest_bill` chooses, its own or its multi-bill's.
An event marked *No bill needed*, or closed unpaid, will never be paid for, so its
costs move on that day instead (:func:`~finance.balances.event_paid_days`), and
a declined event's costs never wait. On
that day the cost moves into the fund as a transfer. It was spent by the waiting
row, so the account's *Spent* total counts it once. A cost charged after the
event was paid for goes straight to the fund. A cost on a fund SGA pays for
doesn't wait, because the funding request's own balance already says what SGA
owes. An open encumbrance linked to an event waits the same way, in the row's
Encumbered column. One that names no fund is in no row, so the page says how much
there is (``Statement.encumbered_no_fund``) and links to the lines. Income from the event goes to its fund at once.

**Transfers** (:class:`~finance.models.FundTransfer`) move money between two
funds inside one account. No cash moves, so Workday never sees them. Each is
one row taking an amount from one fund and giving it to another, which keeps
the account's total unchanged by construction. That is the only double-entry
idea the app needs, and it needs it only where money changes hands without a
bank line. A transfer recorded by hand (``FundTransferForm``) stops on a fund
held in another account unless the account's own lines were charged to it;
otherwise the money would appear on this account out of nowhere and leave the
other account's fund untouched. That is a check (``transfer-fund-elsewhere``):
saved anyway, the fund simply gets a row on this account. The year-end close
squares such a fund's row the same way. A transfer between a fund and itself,
or dated before the books start, stays refused; the second says to use
*Opening balances*.

**Opening balances** say how the opening cash was split: for instance, that
SGA already owed $300 for spending before the books started. The page asks for
every fund held in the account except its own money, which is whatever is
left, and a retired fund that has an opening. Clearing the account's own box
deletes the Workday balance it shows. Saving replaces the split rather than adding to it. The split counts
as the opening, not as a first-year transfer.

Encumbrances show beside each fund in their own column. They are not cash, and they
belong to the account their fund is held in.

**Signs on the page.** Every figure on the Balances tab carries its sign, and a
negative one is in parentheses (the ``money`` filter), so a row adds up across
and a column down. ``FundRow`` keeps ``spent`` and ``encumbered`` as positive
amounts going out, as the reports and dashboard read them, so the template turns
them over with the ``negate`` filter. *After encumbrances*
(``FundRow.after_encumbrances``) is the balance less what is encumbered, for
every kind of row: the free figure for a fund that holds money, and below zero
by ``to_reimburse`` for a funding request. A balance is red only when
``FundRow.needs_attention`` says so (money that carries forward overdrawn, a
budget overspent, a funding request reimbursed for more than was spent), since a
funding request below zero is normal. The tiles above each account's table read
``AccountStatement.own_row``, ``unpaid_bills`` and ``owed_by_sga``.

Zero, unknown and not applicable are told apart, at the Treasurer's request,
here and on every finance page (see *How a figure is written* under the reports
below). The page renders figures with the ``figure`` filter, which marks up the
``?`` of a figure not known yet (``None``, e.g. cash with no Workday balance);
zero is ``$0``. A figure that does not apply to the row is a gray dash
(``.lnl-na``), written by the template. ``FundRow.has_opening`` is false for a budget or
funding request that starts the year empty, so its Opening is a dash, though
one still owed from last year shows its figure. ``FundRow.takes_income`` is
false for the waiting row, which holds only costs. The *Not settled yet* row's
movements and the anchor Workday balance's difference are dashes too.

**Billed, not paid** is the money billed events are about to pay in, shown beside
the fund it will land in rather than counted in it. Every event's payment arrives
in the Event Production account (a Projection showing's too) so the bills sit
on that account's own fund, Legacy in 226-AG (``Books.billing_account``: the
account that is not Projection's and has money of its own). Nothing is logged
for it: ``Books.billed_unpaid`` reads the bills. A bill counts from its *Billed
on* date until the day its event stops waiting for its payment (the same day
its waiting costs move into Legacy, by the same rule) and what counts is the
bill (:func:`~finance.calculators.event_billed`, a multi-bill shared out by
price) less the payments settled against the event by then
(:func:`~finance.calculators.multibill_owed` for a multi-bill). A bill not emailed
yet counts. A canceled event (unless its cancellation costs were billed), a test
event, or one before the books start, does not.

This is narrower than the *Owed to LNL* report, on purpose. The report also lists
a bill marked paid for less than it asked, and an event closed with money still
owed. The balances already treat both as never going to be paid, so counting
them here as still coming would contradict the waiting row.

Under it, *free once paid* is what Legacy will have free when every one of those
bills is paid: free now, plus what they still owe, less the costs and
encumbrances waiting for those same events, which move into Legacy on the same
day (``FundRow.free_once_paid``). An event with costs waiting and no bill yet is
left out of both sides, since what it will bring in is not known. The page lists
the bills under the account's table, longest-owed first, with each one's stage.

Closing a year
~~~~~~~~~~~~~~

*Close FY26* on the balance page (``close_fiscalyear``) appears once a year has
ended. It has four parts:

1. **What is still open**: lines in the queue, encumbrances (an earlier year's
   too, since they are in this year's figures), and whether each
   account has a June 30 Workday balance that agrees with the ledger. None of
   these blocks the close. Workday posts into a year for weeks after it ends.
2. **Workday's June 30 balances**, recorded as Workday balances.
3. **Squaring the two balances that cannot simply carry forward.** A budget
   overspend is covered from the account's own money (ticked by default). A
   funding-request balance still awaiting SGA carries into next year, but
   any part SGA has refused can be written off to the account's own money.
   Both are year-end transfers dated June 30. An unspent budget needs no
   transfer: SGA takes it back with a Workday line of its own, and settling that
   line to the budget fund brings it to zero.
4. **The record** (:class:`~finance.models.FiscalYearClose`): every account's
   cash and fund balances as closed, with notes.

Closing locks nothing. If the year's figures later differ from the record, the
balance page lists every change. Reopening deletes the record and takes back its
year-end transfers. The Workday balances stay, because they are still what
Workday said. A year can't be closed twice by two submits at once:
``FiscalYearClose.fiscal_year`` is unique, and the second is told the year is
closed, with nothing of its own kept.

.. note::

   Why no general ledger? Workday already is one: it is the double-entry
   system of record. LNL only sees its own two accounts, so the other side of
   almost every entry would be "226-AG cash", and new treasurers would have to
   learn debits and credits to record nothing new. What the subledger adds is
   what Workday cannot see: how each account's money divides between funds.
   One-row transfers, Workday balances as the trial balance, and the unsettled
   row do that without a chart of accounts.

Where income comes from, and what LNL is owed
---------------------------------------------

Money coming in is one of four things, and each is settled differently: a
purchase credited back (a refund), event billing (linked to the event), SGA
paying LNL, or some other income. The third is where a balance goes wrong most
often, because SGA pays three kinds of money into three different funds.

The source decides the fund
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A :class:`~finance.models.RevenueSource` can name the fund its money goes into
(``credits_fund``, *Goes into* in the admin). Picking the source then fills the
fund in, on the queue, the split page and the entry page, and putting the money
anywhere else is a check, by name: "SGA Funding Request Reimbursement goes into
SGA Funding Request, not Legacy." A source that names no fund is the account's
own money like any other income.

===================================  ======================
Source                               Goes into
===================================  ======================
SGA Funding Request Reimbursement    SGA Funding Request
SGA Budget                           SGA Budget
SGA Mandatory Transfer               SGA Mandatory Transfer
Donations                            (the account's own)
Asset Liquidation                    (the account's own)
Cash Sale and Deposits               (the account's own)
Other                                (the account's own)
===================================  ======================

The *SGA Budget* source has the slug ``sga_baseline``, from its older name
*SGA Baseline*. The slug was kept when it was renamed, so links survive.

SGA's payments name the request
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Spending against a funding request names one of its *lines*. SGA paying for
that spending names the *request* (``ParsedTransaction.funding_request``, *SGA
funding request*). There are two cases:

* **A reimbursement** coming in. Any money into a fund that draws on funding
  requests normally names the request it repays. Without that, it is money in the
  fund that no request can be credited with, so it is a check: saved past only
  when SGA really didn't say (two requests in one deposit, say).
* **Money SGA takes back**, going out, such as a request SGA paid twice and
  then took back. It is settled on the expense side, because money left the account, but it is not LNL spending anything.
  So it names the request instead of a line, and needs no spend category.

An entry names a line or a request, never both, and a database constraint says
so. Otherwise a reimbursement would also count as a draw on the award.
Encumbrances cannot name a request: SGA pays for spending that has happened.

**How the queue recognizes SGA.** SGA moves money with a journal entry that
names nobody, no supplier and no employee, and whose memo quotes the request:
"F.26.86 Film Posters and Popcorn". That shape is the whole test
(:func:`~finance.suggestions.is_sga_transfer`). A supplier's credit quotes the
request too ("Lamp tape, Consumables, (A.27.16)"), but it is a refund, so it
is never offered as a reimbursement. For an SGA journal entry the queue fills
in the source, the fund and the request together, and closed requests count,
because SGA often pays after a request is closed. A request number lnldb does
not have gets the *Unknown request* tag and an *Add F.26.195* link. The link
opens a new request pre-filled with the number, the name written after it, and
the fiscal year the number gives, then returns to the queue row. The near-miss
rule for a wrong letter applies here as it does to spending.

A deposit Workday tracks to a fund that exactly one source pays into has that
source filled in; a deposit tracked "SGA Budget" is the budget deposit. SGA
paying back a request is known only by its journal entry, never by the fund. A
fund the queue assumed because it is the account's own money says nothing
about where the money came from, so it is not read this way.

What SGA owes
~~~~~~~~~~~~~

SGA reimburses spending that has happened, and only what was actually spent,
so what it owes on a request (:attr:`~finance.models.FundingRequest.awaiting_sga`)
is:

  owed when the books started + spending that has reached Workday, net of refunds
  - what SGA has paid, net of anything it took back

Encumbrances are left out, because nothing has been spent yet for SGA to pay
for. *Owed by SGA when the books started* (``owed_at_books_start``) is for a
request whose spending began before the ledger did. Without it, a reimbursement
for that earlier spending would make SGA look overpaid. It can be negative: a
request SGA paid twice before the books started starts below zero by the extra
payment, and SGA taking the money back brings it to zero.

Payments are taken to cover the oldest spending first, so what is still owed
ages from the oldest charge SGA has not yet paid for
(:meth:`~finance.models.FundingRequest.unreimbursed_since`). A refund comes off
the purchase it is of, so one refunded in full never counts.

The *SGA Funding* tab opens with every request SGA owes on, across every year, since SGA routinely pays an FY26 request
in FY27. It checks the total against the balance page: the fund that draws on funding requests should be exactly that
far below zero. When the two disagree, the page says by how much. That is nearly always an opening balance entered on
one side only, or a year-end write-off, which moves the fund but not the request. Each request's own page lists SGA's
payments for it.

What clients owe
~~~~~~~~~~~~~~~~

Each event's figures (see *What each event made or lost*) include where its
bill stands: not billed, no bill needed (the Treasurer decided so; see *Billing
stages*), not billable (its kind is never billed), billed with nothing received,
part received, received in full, or received with no bill in lnldb. The amount still owed is shown
with how many days it has been since the date on the bill
(:func:`~finance.calculators.days_owed`, which the Billing page uses too).

What the shows on a multi-bill owe adds up to what the bill does. A show owes
its share less what it has received, but a payment filed by hand on one show can
come to more than its share. The rest of it paid for the others, so the shows
still short divide what is left of the bill, each in proportion to what it is
short (:func:`~finance.calculators.multibill_owed`). Every reader of what is
owed uses it: the P&L, the Owed to LNL report, the dashboard and *Billed, not
paid* on Balances.

With a side chosen, the P&L, the Events and Owed to LNL reports and the
dashboard's figures for them show the films, or everything but the films
(:func:`~events.models.events_with_projection`), with every entry linked to each.
The entries' own sides aren't read: a film's payment is 226-AG money, and still
pays for the film.

Two flags check lnldb's own *paid* date against the ledger:

* **Paid in full, bill not marked paid.** The payment linked to the event
  covers the bill, and the bill is still unpaid. The event P&L and the event's
  Billing tab offer *Mark paid*, the bill's form (see *Billing stages*), with
  the day the last of the payment reached Workday filled in. It needs the
  events app's ``bill_event``. A multi-bill is covered once the payments for
  every show on it add up to it.
* **Marked paid, no payment received.** lnldb says the bill was paid, and nothing
  is linked to the event. The payment is probably still in the queue. Shows
  that ran before the books start are not flagged, because their payments were
  never imported.

**One payment for several shows.** A deposit for a multi-bill is linked to
the bill itself: ``ParsedTransaction.linked_multibill``, revenue only, and never
together with ``linked_event`` or ``non_event_revenue_type`` (``clean()`` and
the ``finance_multibill_payment_names_only_the_bill`` constraint). The queue
fills it in when the ISD number the deposit names is recorded on the bill, or
when the deposit is exactly the bill's amount and the memo names one of the
bill's shows (:func:`finance.suggestions.suggest_multibill`). When exactly one
multi-bill billed in the year before the deposit, or up to a week after it, has
that amount, it is a chip.

The entry stays one entry, and
:func:`~finance.calculators.multibill_income` shares it across the bill's
events by price (:func:`~finance.calculators.split_by_price`, the share the
event P&L bills each show), to the cent, a free show getting nothing. Every
per-event figure reads those shares: ``received_by_event`` and so
``bill_payments``, ``payment_offer`` and ``mark_paid_from_payments``; the
event P&L, in the year each show ran; ``revenue_rows`` and the revenue charts;
the income report's split by client
type; and the Balances tab's payments against each bill. Revenue by source and
event billing kept add the payment whole. The ledger's
``?event=`` includes payments linked to a multi-bill the event is on, and
``?multibill=`` lists what is linked to the bill and to its events. A
multi-bill with a payment linked to it cannot be deleted
(``on_delete=PROTECT``; the delete page refuses with a message).

**Many events at once.** Sharing a multi-bill out means pricing every event on
it, so a page that adds up a year's events prices each one once: it makes a
:class:`finance.activity.Prices` and hands it to every figure on the page. Where
a page only wants the total, or only the events with something wrong,
:func:`~finance.calculators.billing_totals` and the ``flag`` of
:func:`~finance.calculators.event_pnl_rows` work it out from the bills' rows
(:func:`~finance.calculators.latest_bills`) without loading the rest. They must
agree with ``latest_bill``, ``event_billed`` and the P&L's own rows;
``finance.tests.test_page_speed`` holds them to it, and holds the pages to the
same number of queries however many rows they have.

**Nothing a page does not show.** A statement's unpaid bills
(``FundRow.unpaid_bills``, ``waiting_for_billed``) are found when one is first
read (``FundRow.load_bills``), because finding them loads and prices every event
still owed on, and the dashboard, the SGA funding list and *Owed to LNL* read a
statement for its balances alone. The other events on an event's multi-bills
are loaded as plain events (``calculators._event_queryset``): a share, what is
owed and a bill's stage read which events they are and when they start, never a
field only a 2019 event has. Code that needs such a field from
``bill.events`` on a row of ``event_pnl_rows`` has to load the events itself.
The year and the side picked in the filter bar are written to the session only
when they change (``filters.get_filter_state``), so opening a page saves
nothing.

**Plain lists for a long list of events.** Django's ``prefetch_related`` builds
a manager and a queryset for every event and every relation it loads, most of
them empty, which for every year's events took longer than the queries.
``event_pnl_rows`` loads each event's clients, hired gear, bills and multi-bills
as plain lists instead (``models.as_lists``), and ``activity``'s loaders do the
same for a show's clients. Read them with ``models.held(event, 'billings')``,
which gives the list when there is one and the relation's own rows when there
is not, so it is right for an event loaded any way; ``latest_bill``,
``client_of`` and ``billing.isd_made`` do. Asking the relation itself
(``event.billings.all()``) on such an event is still right, at a query for each
event, and ``tests/test_page_speed.py`` fails a page that starts to. To load
more onto the bill of a row, prefetch on the bills themselves, as *Owed to
LNL* does for their emails: a prefetch through the event (``billings__...``)
loads the event's bills a second time and leaves the row's own without.

**A report's rows are sent lean.** ``partials/_report_tables.html`` wraps its
rows in ``{% lean %}`` (``finance_extras``), as the ledger, the Events tab and
the Billing page do, so the template's indentation is not sent: it was three
quarters of the Events report for every year. Nothing inside it may be a
``<pre>``, a ``<textarea>`` or a script, where spaces and line breaks count.

Splitting by hand is still offered: the row's *Or split across its N events*
tag opens the split page, which lays out one row per show, each with its share
of the payment by price (``split_by_price`` of the bank line, as a linked
payment is shared), so a part payment is laid out by price too and the rows add
up to the line.
The rows are unsaved until the Treasurer checks them and saves, and the page
offers to mark the bill paid with them. Either way each show's figures are the
same.

Multi-bills
~~~~~~~~~~~

A multi-bill covers several events with one invoice and one payment. The
Treasurer's guide is :doc:`/help/finance/multibills`; the code is
:class:`~finance.models.MultiBilling`, :mod:`finance.billing_forms` and
``finance/views/billing.py``.

**The total is worked out, not typed.** :meth:`~finance.models.MultiBilling.breakdown`
adds up each event's price (``cost_total``, what it would be billed on its
own) and then the bill's own charges. The total is still saved in
``amount``, because the queue matches deposits against it and the event P&L
splits it between the events, and that figure must not move once the client
has it. :meth:`~finance.models.MultiBilling.recalculate` saves the current
figure, and is called whenever the events or charges change. It does nothing
once the bill is paid. When an event's price changes after billing, the bill's
page shows the saved total beside the new one and offers *Update the total*.
Bills made before totals were worked out kept the figure typed for them, and
are flagged the same way if it differs.

**What the invoice says it comes to** follows the same rule
(:func:`finance.multibill_invoice.invoice_total`). Until the bill is sent it is what
the prices come to, and the first email saves that figure. Once it is sent or
paid it is the saved total, however often the invoice is drawn again. If the
prices have moved since, an *Adjustment to the amount billed* row makes the
page add up to it. *Update the total* is how the figure changes on purpose.

**The bill's own charges** (:class:`~finance.models.MultiBillingCharge`) are
priced as the same charge on one event would be:

* A one-off is quantity times price. A negative price is a credit.
* A rental adds LNL's rental fee. Its rate is copied from the default pricelist
  (15% if none is marked default) when the fee is added, so a later change to
  the pricelist does not reprice a bill already sent.
* A percentage is of the events' total.

Fees, discounts and rental fees round down to the cent, toward zero, as the
events app rounds an event's own. A database constraint refuses a charge
priced both ways (a price and a percentage), and the form clears whichever
does not apply to the kind chosen. A percentage beyond -100% to 100%, and a
rental priced below zero, are checks. So is any charge that takes the bill below
zero; a discount beyond 100% is asked about once, as itself. The bill's
page, invoice and the billing reports draw a bill below zero as it is. A 0% charge stays refused, having nothing to add.

**When it can change.** A paid bill cannot be changed until it is marked
unpaid. A bill with a closed event cannot be changed at all, as a closed event
locks its own bill.

**A multi-bill stays under $1,000,000,** the most its total can hold. Any change that
would save more is refused, whether a charge or an event's price caused it.

**What was sent is kept.** Each email of a multi-bill keeps the invoice as it
went out (``MultiBillingEmail.invoice``, in the private store), linked beside
it on the bill's page, because the invoice itself is drawn again every time it
is opened. A group's is also one of the documents on the group's page. Emails
from before this have none. A single event's bill is kept with the event's
documents.

**The invoice** is ``site_tmpl/finance/multibill_invoice.html``, drawn by
WeasyPrint in the style of the 2025 single-event invoice.
``get_multibill_data`` in ``finance/multibill_invoice.py`` groups the bill's
charges the way that invoice groups an event's: percentage fees and discounts
under the events, rentals with LNL's fee, and one-offs as additional fees.
``multibill_invoice_pdf`` makes the PDF for the download and the email alike.
When the bill's ``attach_event_invoices`` is set, it appends each event's own
invoice made by ``pdfs.views.generate_event_bill_pdf_standalone``, old style
or 2025 style as the event's pricing calls for. Nothing is kept when one is
drawn. The bill emailed for a single event is kept as an ``events.Document``,
and so is a multi-bill whose events are all in one group, on the group
(:attr:`~finance.models.MultiBilling.group`).

Two pieces stay in the pdfs app, because the single-event invoice uses them
too and copies would drift apart:

* ``site_tmpl/pdf_templates/invoice-2025-style.html``, the stylesheet both
  invoices include. Changing it changes both.
* ``pdfs.views.write_weasyprint_pdf``, the WeasyPrint call with the invoice
  fonts.

The tests swap WeasyPrint for a blank page, because it needs native libraries
(pango) that CI installs and a developer's machine may not have. One test
class draws the invoice for real, and skips itself where WeasyPrint cannot
draw.

**Which events it may cover.** Of a kind that is billed, reviewed (with the whole
of its group, if it is in one), still open, with no bill of their own and not
marked *No bill needed*, and on no other multi-bill
(:func:`finance.billing.billable_events`). The form lists only those marked
to be billed in bulk unless asked for the rest.
Before multi-bills moved here, an event already on an unpaid multi-bill could
be put on a second one.

**Events for different clients** may share a bill, once the Treasurer has
ticked the box the form shows when the chosen events disagree. The tick is
recorded as an override (``mixed-clients``), cleared when the bill is down to
one client again. *Bill to*
defaults to the client most of the events are for, the earlier event breaking
a tie. Events with no client on file do not count as disagreeing.

**A client SGA may pay for.** *Add bill*, an unpaid multi-bill's page and its
email page show the warning an event's *Edit* page gives
(``events.clients.sga_warning``) when an event would charge a client whose shows
SGA normally funds. It only warns.

**Elsewhere in finance:**

* **Payments by client**, in Analytics, credits an event on a multi-bill to
  the bill's *Bill to* (:func:`~finance.calculators.payer_of`), and *Owed by* on
  the Owed to LNL report names the same client.
* **The rental check** credits each event with its share of the bill's
  rentals, fee included, split the way the bill is split.
* **The paid date.** *Mark paid*, the same form as a single bill's, offers the
  day the last payment reached Workday when the payments linked to the
  bill's events cover it, and today otherwise, when it also asks how the bill
  was paid. :func:`~finance.calculators.bill_payments` is the sum the split
  page's *Mark paid* box checks too.

Billing stages
~~~~~~~~~~~~~~

Every bill passes through the same stages: *Ready to bill*, *Waiting on
client*, *Create ISD*, *Waiting on approval* and *Paid*. An event can instead
leave *Ready to bill* for *No bill needed*. The Treasurer's guide
is :doc:`/help/finance/billing`. :mod:`finance.billing` decides which stage a
bill is at, and everything that shows a stage reads it: the Billing page, the
*Next step* box at the top of an event's *Billing* tab, the *Stage* columns of
the Owed to LNL report and of Balances, the weekly digest, officers' Home and the
event's own progress. One place deciding it is what keeps them from disagreeing.
The events app's six billing lists each had their own query, and they did
disagree: "Pending Payment" really meant "waiting on the worktag".

**A stage is read, not stored.** It comes from what the bill and its event
record:

=====================  ======================================================
Stage                  Read off
=====================  ======================================================
Ready to bill          Reviewed, not closed, and no bill; or a bill with no
                       email sent and no ``sent_on``, shown as *Not sent*
No bill needed         No bill, and a ``NoBillNeeded`` row for the event
Waiting on client      An email sent for the bill, or ``sent_on``, and no
                       worktag yet
Create ISD             A worktag: ``worktag_charged`` on the bill, which the
                       Treasurer records, or a worktag on the event, which
                       only the client's form sets. The fund can be on the
                       event without one, so the fund is not read.
Waiting on approval    ``isd_number`` on the bill; or, for a bill from before
                       ISD numbers were kept, ``entered_into_workday`` on the
                       event, when none of its bills has a number and no
                       other bill of its is paid
                       (:func:`~finance.billing.isd_made`)
Paid                   The bill's ``date_paid``
=====================  ======================================================

Only events reviewed for billing and still open have a stage: before the
review the event is the VP's, and closing it is the last step. The bill that
stands for an event is :func:`~finance.calculators.latest_bill`, the same one
the event's figures read, so an event billed again after a paid bill is back
at work. A multi-bill is one row for all its events, listed while any of them
is open. It has no form for the client, so it reaches *Create ISD* only when
the Treasurer records its worktag.

A bill is at the furthest stage that applies to it, and nothing makes it pass
through each.
Every unpaid bill on the Billing page, and an event's own bill in its *Next
step* box, offers *Mark paid*, and a bill not sent offers *Mark sent* and
*Enter worktag* too, so a bill handed over without the app's email is not
stuck at *Not sent*.

**Sent without the email.** Emailing a bill records itself (``sent_at`` on
its ``BillingEmail``). A bill that reached the client some other way is
marked sent instead: ``sent_on`` and ``sent_note`` on either kind of bill, set
by
:class:`~finance.billing_forms.BillSentForm`, which stops on a day before the
bill was made or after today (checks the Treasurer can save past).
:func:`finance.billing.sent_on` reads the later
of the last email and ``sent_on``, and that day is what moves a bill to
*Waiting on client*, starts its days there and fills *Last sent* on the
Billing page, the multi-bill list and the weekly digest. *Mark not sent*
clears both fields; a paid bill is past either.

**The ISD record.** Both kinds of bill carry the same fields
(:class:`~finance.models.ISDRecord`):
the worktag, fund and amount charged, the day the Treasurer recorded a
worktag sent by email, and the ISD's number, the day it was created in Workday
and who recorded it. The number is stored as Workday writes it, digits then
``-ISD`` (:func:`~finance.models.normalize_isd_number` accepts the digits
alone, and lower case). One ISD normally pays one bill, because the payment
that arrives later names the ISD and is matched by it. The ISD form stops on a
number already on a bill of either kind, on a number not in Workday's format,
and on a worktag that doesn't look like one; all three are checks, because
Workday does sometimes pay two bills with one ISD. So the column is indexed but
not unique (migration ``0011_isd_not_unique``), and a payment whose ISD is on
two bills is matched to neither: the queue row says which bills, to split it
between them (:func:`~finance.billing.bills_with_isd`).

* **The worktag form** (:class:`~finance.billing_forms.BillWorktagForm`)
  starts with what the bill already records, else what the client sent
  through the bill's form, else the worktag on file for the client from their
  last bill. It says which, because the Treasurer confirms every worktag with
  the client. One the client sent through the form is confirmed; for any other
  the Treasurer ticks *The client confirmed this worktag*. Unticked, it is a
  check (``worktag-unconfirmed``), so the bill can go ahead with a reason, and
  the Billing page and the event's *Next step* box say *Not confirmed* until the
  box is ticked or the client sends the same worktag
  (:func:`~finance.billing.attach_unconfirmed`). A worktag recorded before
  isn't asked about again. Each submission of the client's form goes on file, unless its
  fund is of the other kind: for a client whose category doesn't say, the fund
  on file decides whether it is a student organization or a department
  (:func:`finance.models.client_type_answer`), so one show paid from elsewhere
  stays on that event alone
  (:func:`finance.models.changes_client_type`). A client whose category does
  say keeps whatever fund it last sent.
* **Recording the ISD** (:class:`~finance.billing_forms.BillISDForm`) ticks
  the events app's ``entered_into_workday`` on each event the bill covers, so
  the client's worktag form stays locked once the ISD exists, as it always
  has. The lock is about the latest bill: a correction made after the first
  bill's ISD opens the form again (:func:`~finance.billing.isd_made`). An event
  added to a multi-bill that has an ISD is ticked, and one taken off is unticked.
  *Remove the ISD* clears the record and unticks the box, for an ISD
  entered by mistake or canceled in Workday. The worktag stays. Deleting a
  bill that has an ISD unticks it too, and warns, before and after, that the
  ISD is still in Workday. Either way, an event still on another bill with an
  ISD stays locked. The Billing
  page records an ISD from its row by posting the same form, with the row's
  worktag, fund and amount as hidden fields; *Change* opens the whole form.
* **The old action is gone.** The events app's "entered into Workday" button
  ticked the box without a number, and matching a payment to its bill by ISD
  number needs the number. So the action, its route and the button on the
  event lists were removed; recording the ISD does the same and keeps it. The box
  itself is still on the event's edit form, for whoever can bill. A bill
  ticked there, or before this, waits on approval with *not recorded* in place
  of a number, and offers *Record ISD*.
* **A bill that changes after its ISD.** The ISD charges ``isd_amount``. When
  the bill's total moves away from it (an event added to a multi-bill, a
  charge, a corrected amount) :attr:`~finance.models.ISDRecord.isd_differs`
  says so, the bill's pages and the Billing page show both figures, and the
  edit and charge pages warn before the change is made.

**No bill needed** (:class:`~finance.models.NoBillNeeded`) is one row per
event: the reason (SGA-funded, Billing not applicable, LNL's own event, or
Other), a note, who decided and when. A database constraint requires a note
when the reason is Other. Undoing it deletes the row. It is only for an event
with no bill, and while it stands the event cannot be billed (``BillingCreate``
refuses) or put on a multi-bill (:func:`~finance.billing.billable_events`
leaves it out). ``BillingCreate`` refuses an event on a multi-bill too, as
``billable_events`` leaves out an event with a bill of its own: finance would
take the event's own bill as its bill while still crediting it with its share
of the multi-bill's payment, so it would look billed twice. The event page
hides *Add bill* for it. The event's figures read *No bill needed* instead of *Not
billed*. It is suggested for an event marked SGA-funded whose price is $0
(which, by how ``Event2019.cost_total`` prices an SGA-funded show, means it has
no rentals or one-off charges) by tagging its row, making its button the
main one, and opening the form with *SGA-funded* chosen and a note saying why.

**A review can record it by itself.** When an event that comes to $0 is reviewed,
:func:`~finance.billing.record_free_event` records *No bill needed* with the
reason it is free: *SGA-funded* when the SGA rule is what took its price off,
otherwise *Billing not applicable* with the reviewer's note. The Treasurer
asked for this: the review is the check on the price, and a second look at
every $0 event isn't needed. Such a row has ``automatic`` set and names the
reviewer, and undoing the review deletes it. A row the Treasurer made is never
touched, and neither is one whose reason or note the Treasurer changed, which
takes ``automatic`` off. A scheduled job then closes the event, once it is over
(``events.jobs.close_unbilled``), which lets go of any costs linked to it.

**LNL's own events.** Ticking *LNL's own event* on an event records *No bill
needed* with that reason (:func:`~finance.billing.sync_lnl_own`), also
``automatic``, and unticking takes it back unless the Treasurer made it. The
Treasurer said confirming each one isn't needed. The figures file such an
event under its own client type, *LNL's own* (``ClientType.INTERNAL``), before
looking at whatever client it is on, so one of LNL's films on a student
organization's client doesn't count as a $0 student organization show. Every
event of a client in the *LNL itself* category counts as LNL's own too, though
that alone doesn't record *No bill needed*. Both are left out of the department
and external share in analytics (:doc:`analytics`).

**Groups.** Events in a group (``events.EventGroup``) have one payer and are
billed together on one multi-bill, which the group's page starts with its
events ticked. None of them is at *Ready to bill*, or offered to a multi-bill
(:func:`~finance.billing.billable_events`), until the whole group has been
reviewed, and ``BillingCreate`` refuses one on its own. Their payments and costs
are followed event by event, as for any multi-bill.

**Kinds that are never billed.** An event whose kind has *billable* off (a
training, a placeholder, a test) has no stage, never appears on the Billing
page, can't go on a multi-bill, and reads *Not billable* instead of *Not
billed* in the figures. It closes by itself once it is reviewed and over.

**Canceled, with costs still owed.** An event can be canceled and still owe
something, such as a rental that was already paid for. *Bill cancellation
costs* on its page reviews it for billing, with ``costs_billed`` set. It is
then billed like any other event, and counts in *Billed, not paid* and the
Owed to LNL report. Everywhere else it is still a canceled event, so it isn't
in the figures for shows that ran.

**How long it has been there.** *Days* counts from the day the stage began:
the review, the bill, the decision, the last email, the worktag recorded on
the bill, the ISD's creation, or the paid date. A worktag sent through the
client's form has no date of its own, and neither has a bill marked entered
into Workday before ISD numbers were kept, so those are read from the event's
history (django-reversion): the latest change saved with the comment ``Entered
Workday billing info`` (the client's worktag form) or ``Marked entered into
Workday`` (the old action). Both comments are constants in
:mod:`finance.billing`. The events app's ``WorkdayEntry`` writes the first, so
rewording it there would stop the date being found, with no error. An event with no
such history counts from the last step that left a date instead: the worktag
recorded on the bill, the day the bill was last sent, or the day it was billed. A correction never
counts from before it was billed. *Days* never goes below zero, and the ISD form stops on a creation date after today (a check).

**Marking a bill paid** is always the Treasurer's, and there are two ways (the
*Payments* section of :mod:`finance.billing`):

* **As the payment is settled.** When a queue row fills in an event (by the ISD
  number or the memo) and settling the line would cover that event's own bill,
  the row carries a ticked *Mark bill paid on* box, dated the day the last of
  the money arrived (:func:`~finance.billing.payment_offer`). Filing with it
  ticked marks the bill paid on that day
  (:func:`~finance.billing.mark_paid_from_payments`). The box names its bill,
  and the bill is marked only if the payment was filed against that bill's
  event and what is filed now covers it. Unticked, nothing changes. When the
  Treasurer picked the event by hand and the payment covers its bill, the
  queue says so instead. A payment linked to a multi-bill gets the same box
  for the multi-bill (``mark_multibill_paid``), and so does a multi-bill's
  split page. Both are offered only to whoever holds ``events.bill_event``.
* **The *Mark paid* form** (:class:`~finance.billing_forms.BillPaidForm`), for
  either kind of bill, is the only other way. Its date starts as the day the
  last payment arrived when the payments received cover the bill, and as today
  when they don't. Then it also requires how the bill was paid
  (``paid_note``), so a bill marked paid with nothing in the ledger behind it
  says why. It stops on a day after today (a check). *Mark unpaid* clears both,
  and the override with them. A paid bill can't be changed or deleted: the
  pages say to mark it unpaid first.

The form replaced two buttons. The events app's one-click *Mark Paid* stamped
today's date, whenever the money had actually arrived. It also accepted the
``bill_event`` that the events app grants on an event to its client's own
members, so a client could mark their own bill paid; the form needs the
permission site-wide. Finance's *Mark bill paid* on the event P&L copied the
payment's date across in one click; its button now opens the form with that
date filled in. The bill's edit form no longer has a paid date. Outside
finance, the *Mark Paid* buttons on the event lists (``site_tmpl/events.html``)
and on the event's bills (``site_tmpl/partials/_event_tab_billing.html``) became
links to the form. Those templates, and *Add bill*, *Edit* and *Delete* beside them,
check ``bill_event`` site-wide, as the bill pages do, so a client's own
members see the event's bills but none of the links; the multi-bill's *See
invoice* link checks ``view_event_billing`` site-wide, as its view does.

**History.** ``Billing``, ``MultiBilling`` (following its charges, and without
its events, which reversion would serialize through the polymorphic event
manager and fail; the multi-bill's edit page names them in its comment
instead), ``MultiBillingCharge`` and ``FiscalYearClose`` are registered with
django-reversion, so every change to a bill (marked paid or unpaid, marked
sent, its worktag or ISD, a charge, a recalculated total) is a version with
who made it, through the revision middleware, and the bill pages name each
change in its comment. A deleted bill or a reopened year's close keeps the
versions it had (``Version.objects.get_deleted``), snapshot and all; the
admin's bill and close pages show the history. A bill's versions saved while
bills were part of the events app can't be opened there, and the admin says so
(``helpers.admin.VersionAdmin``).

Putting back an old version in the admin (``VersionAdmin.go_back``) changes that
record, not the others saved with it at the time. A funding request takes its
categories and lines back with it, and those added since go. A multi-bill does the
same with its charges, and a spend category brings back its suggestion rules. An entry whose
amount, status, Workday line, encumbrance, PO line, refunded purchase or funding
request (or line of one) has changed since goes back with a warning, before and
after the save: the rest of its line or its encumbrance stays as it is now, and has
to be put right by hand. The rules every entry has to meet still hold. Going back
is refused for a funding request with money charged to it
when its type or side has changed, or the side of a charged line, or when money
is charged to a line added since.

**Canceled, with costs.** *Ready to bill* ends with the canceled events that
have money spent or encumbered on them, no bill and no *No bill needed* (:func:`~finance.billing.canceled_with_costs`;
LNL's own events are left out, having nobody to bill),
whatever the year, since nothing else would bring them up. *Bill costs* opens
the page that moves the event to the top of the tab as one to bill. They aren't in the tab's count.

**A bill of its own beside a paid multi-bill.** An event on a paid multi-bill
that also has a bill not sent says so on its row and in its *Next step* box, with
a link to the multi-bill (``BillItem.paid_multibill``).

**What is owed.** On *Waiting on client*, *Create ISD* and *Waiting on approval*, each bill shows what has been received
against it, what is still owed and for how many days
(:func:`~finance.billing.attach_payments`). These are worked out as the Owed to
LNL report works them out, and aged by the same
:func:`~finance.calculators.days_owed`, so the page and the report agree. Like
the report, a bill for events from before the books start shows none.

**Closing from the page.** The *Paid* and *No bill needed* tabs close events,
one row by its *Close* button or every ticked row at once (the view
``billing_close``, and :func:`~finance.billing.close_item`). Each event is
closed through ``events.workflow.move``, as every status change is, so the
change is in its status log, and it is named ``Closed`` in its django-reversion
history. It needs
``events.close_event`` besides ``bill_event``; without it
the tabs show no close controls. A multi-bill's row closes each of its events
still open. The rows are worked out again when the form arrives, so a row that
has left both stages since the page was drawn is left alone. The event page's
own *Close* warns about the same things and asks for a reason
(:func:`~finance.billing.money_left`).

Both tabs hold years of events, so they are a hundred rows to a page, and
*Tick every* is the page's. The tabs' counts are of every row.

**Money still owed is a check** (``closed-money-owed``,
:func:`~finance.billing.money_refusal`). A row trips it when the payments
received for its bill come to less than the
bill, even if it is marked paid: the figures are
:func:`~finance.billing.attach_payments` with ``paid=True``, the same as the
Owed to LNL report's, and closing such an event would leave that report the
only place the debt still showed. The *Paid* tab tags the row *$... not received*
and gives it no tick, only a *Close…* of its own. That opens a page saying how
much is owed, with *Save anyway* and *Why*
(``finance/close_owed.html``); the reason is kept on the bill for the amount
shown, and marking the bill unpaid clears it. Any other rows sent with it are
closed. A bill for events from before the books start has no
figures, and is closed as marked. ``close_finished_events`` has nobody to ask,
so it leaves such an event open.

**An event that isn't over is not closed from here**, with a reason or without
(:func:`~finance.billing.close_refusal`), such as Sunday's showing in a group reviewed on Saturday, because nobody can
check in to a closed event. It counts as over five hours (*Event rules*) after its
last end, when check-in closes (``events.checkin.not_over``). Its own page
closes it sooner, with a reason.

**The weekly digest.** ``manage.py billing_digest`` emails the Treasurer
(*Club details*, or ``--to``) what :func:`~finance.billing.digest`
lists: everything at *Ready to bill* however long it has been there, bills
waiting on the client at least
``FinanceSettings.digest_client_days`` (14) days since they were last sent,
ISDs waiting on approval at least ``digest_approval_days`` (21) days since
they were created, and events at *Paid* or *No bill needed*, saying which
the page will not close, or will ask why. That last list names the ten newest
(``DIGEST_TO_CLOSE``) and counts the rest. The two limits are in *Finance configuration*.
Every fiscal year counts, test
events are left out, and hidden ones are kept: the Treasurer bills them, and
every bill email is already copied to that address. Nothing is sent when
every list is empty, and ``--dry-run`` prints the email instead of sending
it. It only reminds: emailing a client again stays a button, because the
Treasurer confirms every worktag personally. The email is
``site_tmpl/finance/emails/billing_digest.txt`` and ``.html``, sent through
``emails.generators.DefaultLNLEmailGenerator``. With no request to read the
address from, its links use the first of ``ALLOWED_HOSTS``. The server runs it
weekly; see *Looking after the app*.

**Filters.** The fiscal year is the one the bill's first event started in. A
bill does not stop needing work when the year turns, so each tab also says how
many more are waiting in other years, with a link to them. The partition puts
the films (``events.models.HAS_PROJECTION``, whatever services they book) on
Projection's side and everything else on Event Production's
(:func:`~events.models.events_with_projection`); a multi-bill is Projection's
when every event on it is. The multi-bill list goes by the same two rules
(:func:`~finance.billing.filter_multibills`). The old lists had two overlapping projection
filters, *hide* and *only*, and a show with a screen and lighting passed both.

**The page's cost.** Nearly every event ever billed is paid, so
:func:`~finance.billing.billing_items` picks each event's bill out of the bills'
rows and loads whole events only for the unpaid ones. What a tab shows of its
rows (client, contact, charges, today's price) is loaded once for all of them,
by :func:`~finance.billing.load_shown`. An event's current price
(``cost_total``) is worked out only for the tab on screen: for *Ready to bill*,
and for the *Event now* warning on a bill whose event has since changed price.

**The old lists and their calendars were removed**, not kept beside the page.
Kept, they would have been a second answer to "what is waiting", by older
rules, and the ISD list showed the event's current price rather than what was
billed. Their addresses in ``events/urls/events.py`` redirect to the matching
tab, with dates or ``calendar/`` on the end, so bookmarks still work. The
calendars' data feeds in ``events/cal.py`` went with them.

**The Next step box** is the ``billing_next_step`` template tag, drawn on the
event page for whoever holds ``events.bill_event`` site-wide. It asks for the
site-wide permission rather than the event's, because the events app grants
``bill_event`` on an event to its billing client's own members
(``BillingOrgPermLogic``), and the box is the Treasurer's.

Dashboard metrics
-----------------

:mod:`finance.calculators` backs the dashboard widgets. The functions behind the
widgets about a year take the same ``(fiscal_year, is_projection)`` pair the global filter bar produces, so
each widget answers the same question about the same slice of the ledger.

The page reads from the top: the year's headline figures (revenue, expenses,
the net and what is still in the queue); money in against money out by month;
spending by category; revenue by source; event billing kept; project spending;
what each fund holds today; what is owed to LNL; the events that cost more than
they brought in; and the funding request burndown. Two of those
are about now, whatever year is chosen: what each fund holds
(:mod:`finance.balances`), and what is owed.

**Finance or Analytics goes by who it is for.** Finance has what the Treasurer
needs to do the books, and statements made from them. Analytics has what exec
uses to decide, money trends included, so what clients paid, by client type, by
service and by client, is on its *Money* tab, year by year, for people who can
see the books (:doc:`analytics`). Those three were panels here until December
2026. *Revenue by source* links there.

A few deliberate choices are worth knowing when reading the numbers:

**Money in vs money out** sums revenue and expenses separately per month rather
than netting them, so a month with heavy activity in both directions doesn't
flatten to nothing. Months with no activity still appear, as gaps are
themselves informative.

**Client type** is never entered on a line of the ledger: it is inherited from
each event (:func:`finance.models.client_type_answer`), mostly from its client's
category (:doc:`events`, "Client categories"). An outside client counts with the
departments here; analytics shows the two apart. The ledger's *Client type*
column and its download, an entry's page and the Events tab name the four groups
as the dashboard and the reports do (``finance.activity.CLIENT_GROUPS``: *Student
organizations*, *Departments and outside clients*, *LNL's own events*, *Not
classified*); the stored values and ``ClientType``'s own labels are unchanged.
Non-event revenue (SGA's
payments, donations) has no client and is excluded rather than lumped in as
"Unknown".

**Expenses and spending** count what has left the account
(``ParsedTransaction.objects.spending()``), so an open encumbrance is on neither
until its charge is matched, as on the *Income and Spending* report. The ledger
still lists it (``expenses()``), and the dashboard's banner counts them.
Money SGA took back (``taken_back_by_sga()``) undoes income, so it comes off
both the Revenue and the Expenses tile, and off both bars of the month it left
in, which keeps the tiles equal to that report's Money in and Money out. The
net is the same either way.

**Revenue by source** is event billing against each kind of non-event income.
Money that went back to SGA is netted off the income it undoes, with a note
saying how much, because it isn't spending: the reimbursement source for a
funding request, the source whose fund draws on budgets for a budget
(``models.source_given_back``).

**Event billing, kept** sets every cost in the pass-through category
against event billing. A $20,000 video wall billed to a client goes straight
back out to the rental house, and counting it as income makes LNL look like a
much bigger business than it is. Pass-through costs with no event linked still
count, since a missing link should not make a cost vanish from the figure. A
hire SGA paid for, on a funding request or a budget, does not: no billing paid for it.

**Owed to LNL** is today's figure whatever year is selected: what SGA owes on
funding requests, and what clients owe on bills for events since the books
started, sent or not. Both figures follow the side chosen in the filter bar, and
both link to the *Owed to LNL* report, which follows it too.

.. warning::

   ``810-FD`` appears in two unrelated places, and conflating them is a
   mistake this module has already made once.

   Here it is read off the event, or else **the client** it is billed to, when
   the client's category doesn't say what it counts as: a client that bills
   through fund 810 is a student organization rather than a university
   department. That holds for nearly every client, and a category puts right
   the ones it doesn't. Which funds say so is a
   tick on the :class:`~finance.models.WorkdayFund` rows rather than a constant,
   so it can be changed when Workday renumbers.

   It says **nothing whatever about where LNL's own money came from.**
   810-FD is the agency fund the entire 226-AG account sits in, so every
   line LNL has ever spent carries it, whoever actually paid. Reading it as
   "this was funded by SGA" is wrong, and is precisely what the mapping
   described in *Fund codes are admin data* was removed for doing.

**What clients paid for events** is drawn by Analytics and worked out here, so it
can't disagree with the rest of the books.
:func:`~finance.calculators.service_mix` splits a show's revenue across its
service categories in proportion to what each cost, so a lighting-and-sound show contributes to
both instead of being filed under whichever service happens to sort first.
The costs are the event's own (:func:`finance.activity.service_prices`): the price
frozen on it, else its price list's. A service's base price is $0 for many of those
on a price list, so it can't be used. Shows with no
recorded services are grouped as "Unspecified" rather than dropped, so the
parts sum to total linked revenue, give or take a cent or two of rounding.

**Revenue rows** are resolved once per page and shared by the client,
client-type and service figures. The re-fetch through the polymorphic manager
in :func:`finance.calculators.revenue_rows` is deliberate: ``select_related``
across a polymorphic foreign key yields base ``BaseEvent`` instances, which
would hide ``Event2019.workday_fund`` and misclassify every client.

**Bar widths** on the source and project panels scale to the largest value so
the leader fills its track; the true figure is beside its name.

Reports to print and hand over
------------------------------

The *Reports* tab lays the figures out to print and to hand over. Each report is
a pure function in :mod:`finance.reports` that returns a
:class:`~finance.reports.Report`: headline figures, one or more tables, and the
notes a reader needs before trusting them. One template draws every report and
:func:`~finance.reports.as_csv` writes any of them out, so the page, the
printout and the download cannot disagree about a figure. A printed report
carries a header saying what it is, what it covers and when it was printed;
saving it as a PDF is the browser's own *Print*, for which the page is laid
out.

======================  ======================  ==========================================
Report                  Covers                  What it answers
======================  ======================  ==========================================
Income and spending     a fiscal year, or any   What came in, by client type and source,
                        dates                   and what went out, by spend category,
                                                beside the same dates a year earlier
Profit and loss         a fiscal year           What the club made or lost, with a bill in
                                                the year of the bill and SGA's money in
                                                the year it was spent
Balance sheet           the end of a fiscal     Cash and what LNL is owed, less what goes
                        year, or today          back to SGA
Fund balances           a fiscal year           Each fund's opening, movements, closing
                                                and encumbrances, account by account,
                                                totaled to Workday's cash
Events                  a fiscal year, or any   Every event's billing, payments, costs
                        dates                   and margin, grouped by who the client was
Owed to LNL             today                   What SGA owes on each request and each
                                                client on each bill, and for how long
Funding Request Report  one funding request,    Every purchase charged to the request,
Form                    whenever it was spent   line by line, with its receipt; also the
                                                PDF SGA asks for
Budget Report Form      one budget              A payment request for each budget line,
                                                with SGA money, group funds and receipts;
                                                a PDF a line or a zip of them all
Overrides               everything so far       Every check saved past, with its reason,
                                                who and when; see *Checks, fixed rules
                                                and overrides*
======================  ======================  ==========================================

**A kept copy.** `Keep a copy` on a report saves its CSV as it stands
(:class:`finance.models.KeptReport`), with who and when, and *Reports* lists the
copies. Its page is drawn from that CSV (:func:`finance.kept.tables`), so it
has the tables and a report's notice (below), not the headline figures or the
warnings, its figures carry no dollar sign, and it doesn't mark what is Projection's, which the CSV doesn't
say. The address kept with it has the year and side in it even when the page
took them from the session. Whoever may read the reports may open any copy, and
sees its figures in the admin (``KeptReport.SHAPED_BY``): the
tables are the same for every reader, and only the warnings name receipts'
files. Its keeper deletes it, or anybody with ``delete_keptreport``, which
Officers have. Nothing reads a copy to work a figure out, and it isn't in the
books file. Analytics keeps its own the same way, on the same base
(:class:`finance.kept.KeptCopy`) and templates (``partials/_kept_copies.html``,
``_kept_copy.html``).

**How a figure is written.** One rule holds across the finance pages, the
reports, flash messages, form labels and the dashboard's charts, set by the
Treasurer: below zero is in parentheses and above zero has none, zero is
``$0``, a figure not known yet is ``?``, and a figure that does not apply to its
row is a gray dash. :func:`finance.models.dollars` writes a figure that way, and
the ``money`` template filter, the reports' ``_dollars`` and every message call
it; ``charts.js``, ``split.js`` and ``encumbrance.js`` follow the same rule in the
browser. A message never writes ``"$%s" % amount``, which prints ``$-50.00`` and
``$0.00``. Where figures sit together and add up (Revenue, Expenses and Net on
the dashboard and the ledger, Billed and received, Passed through and LNL kept,
Awarded, Spent and Remaining on a funding request, and the Fund balances,
Income and spending and Events reports) money going out is turned over (the ``negate`` filter, or ``ZERO - spent`` in
a report, which keeps a zero from becoming ``-0.00`` in the CSV) so it shows in
parentheses. Bills, invoices and the Funding Request Report Form go to clients
and SGA, so they keep ``invoice_money`` and ``frrf``'s own ``-$25.00``.

In a report, a cell left out of a row's ``cells`` (or ``None``) is a figure
that does not apply, drawn as the dash, and the total row draws one too in a
column of figures. A figure not known yet is :data:`finance.reports.UNKNOWN`
(wrap a value with ``known()``), drawn as ``?``. Both are empty cells in the CSV,
so a column still sums. *Fund balances* uses ``UNKNOWN`` for an account's cash,
opening, closing and available with no Workday balance; *Owed to LNL* for a debt
whose start, and so whose age, is not known.

**The period.** The filter bar's fiscal year, cut off at today while it is still
running, which the report calls "FY27 to date". The two reports that can cover
any dates (*Income and spending* and *Events*) take ``?from=`` and ``?to=`` (``YYYY-MM-DD``); dates given wrongly
fall back to the year and say so. The Event Production / Projection switch
narrows *Income and spending*, *Events* and *Owed to LNL*. The other reports
show both sides, and their printed header says nothing about a side.

**Year over year.** *Income and spending* sets each line beside the same dates a
year earlier, and the change. While a year is still running it adds the whole
of the year before, which is the column a first budget request starts from.
LNL has no SGA budget yet, and one could come in FY28: SGA makes a club eligible
only after it has submitted funding requests in two consecutive fiscal years. When it has one,
the budget is in effect an annual funding request paid in advance (lines by
spend category, approved once a year) and tracking spending against it
belongs with the funding requests rather than in a report of its own. A
comparison that ends before the books start is left out, not drawn as a column
of zeros and a "change" equal to this year; one that starts before them says
so. Whatever part of a line has no entry yet is not counted, and the report says
how many such lines there are.

**A closed year** is reported as it stands today, the way the balance page shows
it, with every figure that has changed since the year was closed listed above
the tables.

**The CSV** is one header row and one line per table row, with a first
*Section* column when a report has more than one table or its one table has a
title (a request with one line), so a whole report filters and pivots as one sheet. A report whose tables have columns of their own
(the Budget Report Form, when a line has nothing spent on it) is written as a
block for each table instead, and so is a report with a notice, which is the
file's first line. Money is a plain number with a minus sign and
dates are ISO, so a column sums. The file starts with a byte-order mark, without
which Excel reads it as Windows-1252 and an en dash arrives as three
characters.

**The ledger** downloads as well. ``?format=csv`` on the ledger gives every row
its filters select (not only the page on screen) with every column but Services
and the receipt, whether it is showing or not. The Reports tab links to it, below the reports.

Profit and loss, and the balance sheet
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Two statements for the whole club (:func:`finance.reports.profit_and_loss` and
:func:`finance.reports.balance_sheet`), both worked out by ``_WholeClub`` from
one read of the books (:class:`finance.balances.Books`). An account's cash can't
be told apart by side, so neither is narrowed by one.

**Without depreciation.** Gear is a cost in the year it was bought, all of it,
and what LNL's gear is worth isn't on the balance sheet. Both say so in a notice
(``Report.notice``), which is at the top of the page, on the first line of the CSV and so
in a kept copy (:func:`finance.kept.notice`). Unlike a note or a warning, a
notice goes wherever the figures go. Depreciation waits for the inventory; see
``docs/plans/pricing.md``.

**What LNL has on a day** (``_WholeClub.has``) is

* the cash in each account (``Books.cash_on``), ``?`` with no Workday balance;
* what clients owe on bills (``Books.billed_unpaid``), from a bill's date until
  its event is marked paid, *No bill needed* or closed;
* what SGA owes: how far below zero the funds it pays back are
  (``FundBehaviour.REIMBURSED``). Above zero, SGA paid back more than was spent,
  and LNL owes it the difference;
* less the budget money not spent (``FundBehaviour.RETURNS``), which goes back.
  An overspent budget is LNL's own cost, so it is owed by nobody.

A fund is added up over every account first: a purchase on a request can be paid
from one account and paid back into another. *Owed to LNL* also lists bills
marked paid for less than they asked, so it can show a little more.

**Income** is *Income and spending*'s money in, plus the change in what clients
and SGA owe, less the change in budget money not spent. **Costs** are its money
out. What is still in the queue is a row of its own. That makes the profit the
same figure as the change in what LNL has, by arithmetic, and each statement
works out both and compares them. They differ only when a line is on no account
LNLDB knows, which counts as money moved and not as cash, and then both warn
with the two figures. With an account's cash not known there is nothing to
compare, and the profit still stands: it needs no cash. A Workday balance the
ledger disagrees with is a warning on both.

A write-off or a budget overspend covered at year end is a
:class:`~finance.models.FundTransfer`. The first makes SGA owe less, so it is a
loss that year. The second changes nothing, as the overspend was a cost already.

The Funding Request Report Form
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

SGA pays a funding request back only for what was actually spent, and only
once it has seen a breakdown of every purchase and a copy of the receipt,
invoice or ISD behind each one; an item without proof of purchase is not
funded. The form is put together from the ledger by :mod:`finance.frrf`.

**What is on it.** Every entry charged to one of the request's lines that has
reached Workday, settled or not, line by line in the request's own order and by
date within a line, with refunds as negative amounts. Encumbrances are left
out, and so are SGA's own payments, which name the request rather than a line.
Every line of the request is listed, including lines nothing was spent on.

**Which receipt.** The entry's own; failing that, one attached to another entry
on the same Workday line, because an order split across two lines of a request
is one purchase with one receipt; failing that, the encumbrance's, which is
flagged because an encumbrance takes "a receipt or a quote". Receipts are
numbered in the order the breakdown first reaches them, and a file backing
several entries is numbered, and printed, once.

**The page** is an ordinary report: ``?request=<pk>`` picks the request, and
the picker offers the filter bar's year's requests plus the one asked for.
With none asked for it opens the first that SGA still owes on. The year and
side do not narrow the form itself. It warns, and never leaves anything out,
about: purchases with no receipt (shown in red), a request with no reference
number or approval date, a request SGA never numbered, lines still pending SGA
approval, receipts whose file type the PDF cannot take,
receipts taken from an encumbrance, unsettled Workday lines in the queue whose
memo quotes the request's number, money still encumbered, and lines spent past
their award. Each funding request's page links to it.

**The PDF** (``?format=pdf``) needs ``view_subledger_receipts``, since the
receipts are in it. It is a breakdown page drawn by WeasyPrint from
``finance/frrf_pdf.html`` (its style rules and receipts list are the two
``finance/partials/_report_form_*_pdf.html`` partials, which the budget form
shares), then each receipt in number order on letter pages
captioned "Receipt 3 of 7" with the payee, date, amount and request lines.
A PDF receipt's pages are shrunk to fit below the caption, never enlarged; a
photo is turned the way its EXIF says, flattened onto white and kept at 2,000
pixels on its longest side. A file is recognized by its bytes rather than its
name, and one that cannot be read (gone from storage, password-protected, a
HEIC photo) becomes a page saying so, so the numbering stays whole.

The Budget Report Form
~~~~~~~~~~~~~~~~~~~~~~

SGA's proof of spending for a budget is a *payment request* for every line item, asking for what the line was used for,
"Expense", SGA money and group funds spent, matching receipts, the date spent (the last day, if several) and the
undergraduates who benefited (``FRLineItem.undergraduates``). A line with none is cut from next year's budget. SGA's
form also asks how each was paid; the Treasurer doesn't need that from the app, so it isn't recorded. Whether SGA wants
one request a line or one a purchase is not known, so :mod:`finance.brf` gives both: ``BudgetLineReport`` totals for
each line and a ``BudgetPurchase`` for each entry under it.

**What is on it.** Every entry charged to a budget line that has reached
Workday, settled or not, line by line in the budget's order (category by
category, the lines in no category last). *Group funds* are the other slices
of the same Workday line with no line of their own, charged to a fund that
carries forward (``FundBehaviour.CARRIES``: Legacy, the mandatory transfer),
counted beside the first of the Workday line's budget entries only, so a line
split across two budget lines does not count them twice. A purchase's
``charged_elsewhere`` is what its Workday line, and so its receipt, covers
beyond its SGA money and group funds. Approved lines nothing was bought on are
``unspent`` and listed first.

**Receipts** follow the FR Report Form's rules (``frrf.Receipt``,
``frrf.receipt_pages``), numbered per line, as each line's PDF stands alone; a
receipt shared by two lines goes into both.

**The page** is the report ``budget-report-form`` (``takes='budget'``): ``?budget=<pk>``, else the filter bar's year's
budget, else the latest. ``finance/partials/_budget_report.html`` draws it in place of the plain tables, with an
*Undergraduates* box per line, saved by ``views.reports.budget_report_save`` through ``brf.save_answers``; it needs
``manage_fundingrequest``, and only this budget's lines are touched. The CSV comes from ``reports.budget_report_form``
as usual. It warns about unspent lines, purchases with no receipt, lines with no Request ID or count of undergraduates,
receipts covering money charged elsewhere or that the PDF can't take, overspending, queue lines quoting a Request ID or
tracked to the budget, and encumbrances.

**The PDFs** need ``view_subledger_receipts``: ``?format=pdf&line=<pk>`` is
one line (``brf.line_pdf``, drawn from ``finance/brf_pdf.html`` with its
receipts after it, named ``lnl-budget-fy27-4521.pdf``), and ``?format=zip``
every line with spending (``brf.all_pdfs``).

What the work was worth
~~~~~~~~~~~~~~~~~~~~~~~

Finance's reports say what money moved or is owed, read from the books. What LNL *did*, whoever paid, is in analytics'
reports (:doc:`analytics`), read from events: *Student organizations and departments* and *Event activity* moved there, and
their old addresses go on to them (``views.reports.MOVED``). Whoever may read finance's reports may still read those two.
The prices behind them stay here, in :mod:`finance.activity`, checked against the events models by
``finance.tests.test_activity``.

What is editable without a deploy
---------------------------------

Vocabularies are rows, not ``TextChoices``, and all of them are maintained from
the Django admin:

===================  ==========================================================
Table                Holds
===================  ==========================================================
``SpendCategory``    LNL's own expense categories, each with the color it is
                     drawn in on the dashboard
``SpendingTarget``   What exec means to spend on one category in one fiscal
                     year. Only analytics' *Money* tab reads it, to set
                     spending beside it. It forecasts nothing, encumbers
                     nothing and no check looks at it
``FundSource``       SGA Funding Request, SGA Budget, Legacy, SGA Mandatory
                     Transfer (whose lines its spending is charged to: a
                     funding request's, a budget's or none; which account
                     holds it, how it behaves at year end, and the Workday
                     Fund codes and Tracking values that mean it)
``RevenueSource``    Non-event revenue types (SGA's three kinds of payment,
                     gifts, sales) and the fund each one goes into, if it
                     decides one
``PartitionCode``    The org codes, which side each one starts on, whether
                     leaving that side needs a written reason, and the worktag
                     the code is read from
``SuggestionRule``   "Spend Category is exactly *Printing* → Club Operations",
                     "ledger account starts 74100 → Maintenance and Repair";
                     what fills the
                     queue's form in. Exact and starts-with matches are
                     treated as lookups and answer the box; *contains* is
                     treated as a guess and is only offered
``WorkdayFund``      The Workday funds a client can pay from: number, name,
                     order, and whether it means "student organization" for
                     a client whose category doesn't say
``FinanceSettings``  One row: the month the fiscal year starts, how many years
                     the filter bar offers, how near an encumbrance must be
                     to warn and how far one stretches, and the billing
                     digest's two limits
``ServiceColor``     Unused since December 2026, when the service-mix chart it
                     colored left the dashboard. Analytics has colors of its own
``ColumnAlias``      Extra spellings of Workday CSV columns, for when Workday
                     relabels one
===================  ==========================================================

Each spend category, fund source and revenue source has a ``slug`` alongside its
name. URL filters use the slug
(``?category=repairs``), so links and bookmarks survive a rename or a reorder;
changing a *slug* is the breaking edit, and the admin says so on the field.

Retiring is not deleting. Clearing ``is_active`` removes a row from new
dropdowns while existing records keep it; deletion is blocked by ``PROTECT``
and the admin hides the button entirely once money is recorded against the row, so
a category can never take transactions with it. A project tag in use is kept the
same way (tick *Archived*). Bills and fund transfers are for superusers to repair
there, and only shown to anyone else who may view them.

Events, clients and bills store a Workday fund's **number**, not a link to its
row: it is what Workday, the books file and older records have. The label is
looked up when it is shown (``get_workday_fund_display``), retired rows
included, and a number that is no row's reads as ``777-FD``. The forms take their
choices from ``workday_fund_choices``, which adds the number the record already
has. A number in use can't be changed or deleted in the admin.

**What the admin refuses, and what it says.** ``Billing``, ``MultiBilling`` and
``FundTransfer`` are read-only but to a superuser, with *View on site* to the
finance page that changes one; a multi-bill's charges are read-only to everyone,
because changing one works the total out again. A closed year is only read there,
and a superuser deleting it reopens it. Workday lines, overrides and books
transfers are logs. Everything else saves, and a warning says when it moved a
closed year's figures (``BooksAdmin.day_field``), every year's
(``SaysWhatMoves.moves``) or a bill already sent. The fiscal year's first month is
a superuser's. An entry deleted there does not go back on its encumbrance, as
removing it on its finance page does, and the page says so first.

One table has a default in code, so a fresh install works before anyone
configures anything: :data:`finance.importers.COLUMN_ALIASES` holds the column
spellings already seen. A row always wins over it, so the code is a starting
point rather than a constraint. The colors of the familiar three service lines
are rows, from ``fixtures/services.json``.

Reads that sit on hot paths (the partition lock runs on every save, the fiscal
year on every row of every page) are cached in module state and dropped by a
``post_save`` or ``post_delete`` signal (:mod:`finance.apps`). An admin edit that appeared to do
nothing until the copy expired would be a far worse bug than the query it
saves, so any new cached table must be registered there too. The signal only
reaches the worker that saved the row. Each of the others keeps its copy for
up to ``CACHE_SECONDS``, a minute, so an admin edit can take that long to reach
every page.

What stays in code, and why:

``TransactionStatus``
    A state machine, not a vocabulary. ``settle()``, ``clean()`` and a database
    ``CheckConstraint`` all branch on ``pending``/``settled``; a third value
    added from the admin would do nothing without code to go with it.
``ClientType`` and ``entry_type``
    Derived: the first from the event (its *LNL's own event* tick, its
    category, its client's category, then the funds;
    :func:`~finance.models.client_type_answer`), the second from the refund
    link, the bank line and the sign of the amount. Never stored,
    never chosen: there is nothing to configure.
``FundingKind`` and ``DrawsOn``
    A funding request or a budget, and which of the two a fund's spending is
    charged to lines of. The forms, the SGA Funding pages and
    ``line_charge_problem()`` branch on them, so a third would need code.
``FundBehaviour``
    Carries forward, returns to SGA, or reimbursed after spending. The funds are
    rows; what SGA does with money at June 30 is one of three things, and the
    balance page and the year-end close branch on which.
:data:`finance.models.FINGERPRINT_WORKTAGS`
    Deliberately *not* editable. It defines what makes a bank line that line,
    so changing it would orphan every fingerprint on file and make the next
    import look like a ledger full of new transactions. This is the clearest
    case of something that looks like data but is not.
``LEDGER_HIDDEN_AT_FIRST``, ``SORTABLE``, the partition filter tokens
    Each entry is bound to template markup, an ORM path or a URL. A row here
    without the code beside it would render nothing.
``MEMO_SEPARATOR``, the date formats, the structural column lists
    Parser internals rather than organizational policy.

Permissions
-----------

``view_subledger``
    Read-only access to every page and report but SGA Funding
    (``view_fundingrequest``), Billing (``events.bill_event``), and receipts and
    the PDFs that hold them (``view_subledger_receipts``). The pages that
    change the books ask for it as well as their own permission
    (``views.shared.EDIT_BOOKS`` and ``SETTLE_BOOKS``), so none of the
    permissions below opens anything without it: not importing, closing a year,
    projects, funding requests or the books file. The billing pages are the
    exception, and go by the events app's ``bill_event``.
``view_fundingrequest``
    Read-only access to the funding request list and detail pages, with
    ``view_subledger``. Django creates this one automatically.
``view_subledger_receipts``
    With ``view_subledger``, see the receipt attached to an entry, on its
    page or in the ledger's *Receipt* column (not offered without it), and download the Funding
    Request Report Form's PDF, which has the receipts in it. Separate from
    ``view_subledger`` because a receipt is a scan of somebody's purchase,
    which is a narrower thing to hand out than a ledger row. Exporting the
    books file needs it to put the receipts in. The admin's page of an entry
    has the receipt's box only with it, and the list of entries can't be
    narrowed by a receipt without it.

    The check is on the file, not only on the link. Every link to a receipt,
    the one above the upload box included, goes to the receipt page
    (``finance:receipt``, ``/db/finance/receipts/<entry|encumbrance>/<pk>/``),
    which checks both permissions and then sends the file: the receipt fields
    are ``models.ReceiptFileField``, whose ``url`` is that page. PDFs and
    pictures open in the browser; any other file type downloads. Nothing
    finance sends as a file (a receipt, a report's PDF, zip or CSV) may be kept
    by the browser. Without the permission the file is not named either: an
    entry's history says "a file", and the upload box does not name the file kept
    (a new upload still replaces the file; taking it off needs the permission).

    An upload may be any document or picture up to 25 MB, but not a web page
    or script (``models.check_receipt_upload``, which every form that takes a
    receipt runs). It goes by the name the file will be kept under, which the
    file store tidies first, and not by the name as uploaded. A file kept from
    before is left alone. The files
    themselves stay in ``finance/receipts/`` under the media folder, so the web
    server must not serve that folder itself (see *Private folders* in
    ``docs/develop/deploy.rst``).
``edit_subledger``
    Create and edit entries, run bulk actions and log encumbrances. Marking a bill
    paid as its payment is settled also needs the events app's ``bill_event``,
    which Officers hold.
``settle_subledger``
    Settle Workday lines: mark their entries Settled. Shown as *Settle
    Workday lines*. Taking a line back out of Settled needs it too: undoing a
    settled line, removing a settled entry (on its own page or with the
    X on the split's row) and the ledger bar's *Set status*, which is not offered
    without it. Without it, saving the split leaves an entry that was settled
    Settled, as editing it on its own page does, and only new entries are left
    Pending. Settling is in each entry's history like any other change, with
    who settled it: ``WorkdayTransaction.settle()`` settles with a bulk
    ``update()``, which django-reversion never sees, so it adds each entry to
    the revision itself. Without that the history said Pending, and whoever
    changed the entry next was shown settling it.
``import_workdaytransaction``
    Upload Workday journal exports and purchase order reports, and remove a line
    imported by mistake.
``manage_projecttag`` / ``manage_fundingrequest``
    Maintain the project tree and funding requests.
``close_fiscalyear``
    Close a finished fiscal year, which records its balances and makes its
    year-end transfers, and reopen one. Recording Workday balances and
    transfers between funds needs only ``edit_subledger``.
``transfer_books``
    Export the books file from the admin (*Books exports and imports*), and see the log
    of exports and imports. The file has the receipts in it only for someone
    who also holds ``view_subledger_receipts``. Importing one also needs a
    superuser. See *The books file*.

Who holds them
~~~~~~~~~~~~~~

Declaring a permission on a model creates the row; it does not put it in
anybody's hands. The grants live in ``fixtures/groups.json``, which is what
``manage.py loaddata fixtures/*.json`` applies when a database is built. A
database that already exists gets them from migration
``0006_officer_finance_permissions``, because ``loaddata`` replaces each
group's permissions wholesale and is not something to run on a live site
(``0017_officers_transfer_books`` does the same for ``transfer_books``):

===================  =========================================================
Group                Finance permissions
===================  =========================================================
Officer              All ten, with the admin's own permissions on
                     ``WorkdayFund`` and ``FinanceSettings`` (``0027``),
                     ``KeptReport`` (``0030``) and ``SpendingTarget``
                     (``0032``), and on the other lists. The Treasurer is an
                     Officer, and this is the Treasurer's tool.
Every other group    None. Active members cannot see the finance pages.
===================  =========================================================

Active members held ``view_subledger`` and ``view_fundingrequest`` in
``fixtures/groups.json`` until commit ``6ea0cbe``. Only the Treasurer's
development database loaded that version, and a migration took them back from
it before the migrations were collapsed.

Adding a permission to a model is therefore only half of adding it: until a
group holds it, the only account that can exercise it is a superuser. That is
worth stating because it fails silently and no view test can catch it: view
tests grant themselves whatever they need. ``finance/tests/test_rollups.py``
loads the fixture and asserts the Officer grant, and that no other group holds
any finance permission. It is the check that does catch it.

Looking after the app
---------------------

For the webmaster: setting the app up, changing it safely, and what is known to
be unfinished.

Setting up a new install
~~~~~~~~~~~~~~~~~~~~~~~~

1. ``python manage.py migrate`` creates the tables and seeds the reference data:
   spend categories, funds, revenue sources, the two account codes and the
   suggestion rules. All of it can be edited in the admin afterwards.
2. Load ``fixtures/groups.json`` with the other fixtures. It is what gives
   Officers the finance permissions; see *Who holds them*.
3. In the admin, open *Finance lists and settings* > *Finance configuration* and check
   the month the fiscal year starts, and in *Workday funds* that 810 is
   marked as student organizations'.
4. **Import as far back as you mean to settle.** The books start on the first
   day of the fiscal year of the earliest line on file, and every imported line
   joins the queue, so importing FY19 puts every year since in it.
5. On the *Balances* tab, record a Workday balance for each account (today's
   is enough) and, if an account held SGA money when the books started, its
   opening split.

Working on a copy
~~~~~~~~~~~~~~~~~

The database is the Treasurer's real work, and an import or a migration is
awkward to take back. Try anything new against a copy. ``DATABASE_URL`` points
the app at another database, and on a development machine the default is
``runtime/lnldb.db``::

    cp runtime/lnldb.db /tmp/lnldb-copy.db
    DATABASE_URL=sqlite:////tmp/lnldb-copy.db python manage.py migrate
    DATABASE_URL=sqlite:////tmp/lnldb-copy.db python manage.py runserver

Back the real database up before migrating it.

The books file
~~~~~~~~~~~~~~

The books can leave lnldb as a *books file*: a zip of CSV files, one per kind of
record, that any spreadsheet can open and another lnldb can import. It is how
the books move off the Treasurer's laptop into production, and a copy that does
not depend on lnldb. The plan is ``docs/plans/finance-books-transfer.md``. It is
built for one move and is removed after the deploy.

**Taking one.** In the admin, *Finance records* > *Books exports and imports* > *Export the books*, with ``transfer_books``
(and ``view_subledger_receipts`` to put the receipts in); or ``python manage.py finance_books export`` (``--output``,
``--without-files``, ``--without-history``, ``--as <username>`` to log it under someone; ``--settings`` goes before
``export``). Each export is a row in that log, with who, when, the file's SHA-256 and its row counts. The file itself is
not kept on the server. Exporting changes nothing else. A copy of another database is exported the same way: migrate the
copy to this release, then run the command against it.

**What is in it.**

* One CSV per finance table, named in the glossary's words (``entries.csv``,
  ``workday_lines.csv``, ``funding_request_lines.csv``), plus one per list of
  links (``multibill_events.csv``, who each bill's email went to).
* ``event_billing.csv``: what billing reads and writes on each event the books
  mention (status, when and by whom it was closed, worktag, fund, the Workday
  form, *entered into Workday*, *LNL's own event*, SGA-funded, when its prices
  froze). ``event_frozen_prices.csv`` has each such event's frozen prices, with
  the categories frozen beside them.
* ``events.csv``, ``clients.csv`` and ``people.csv``: every event, client and
  username the books mention (and whoever saved each version in the history),
  with names, so an import can
  check a link points at the same event. Nothing else about a person is in the
  file but their number in the lnldb that exported it, which only the history
  uses; reference data carries its old number for the same reason.
* ``revisions.csv`` and ``history.csv``: every stored version of a finance
  record (django-reversion's), with when, who and the comment of the change it
  was part of, and the row exactly as stored. Left out with the option.
* ``files/``: receipts and kept invoices, unless left out. A file named but not
  found is listed in the README and the manifest, and does not stop the export.
* ``totals.csv``: rows and sums per file, entries by fund, by funding request
  line and by fiscal year, and this year's Balances figures, for the import to
  check itself against.
* ``manifest.json`` (format version, the lnldb release, who and when, each
  file's columns, rows and SHA-256) and ``README.txt``, written from the format
  itself, that says what every column holds.

Cells are text as lnldb has them: dates ``YYYY-MM-DD``, times in UTC, money as a
plain decimal with money going out below zero, ``true`` and ``false``, JSON as
compact JSON, and an empty cell for no value. Rows link to other rows by their
``id``, reference data by its slug or code, events and clients by their id, and
people by username. Rows come out in a fixed order and the zip's dates are
fixed, so the same books make the same CSVs.

**The format is kept apart from the models** (``finance/books/format.py``): each
file's name, its columns, and the field each comes from. A renamed field
changes one line there and nothing in the file. A new field must become a column
or go in ``LEFT_OUT`` with its reason, and ``tests/test_books_export.py`` fails
until it does; a change of meaning raises ``VERSION``, with a step in
``finance/books/upgrades.py`` that turns the older rows into the new ones.

**Importing one.** *Books exports and imports* > *Import a books file*, for a superuser
with ``transfer_books``; or ``python manage.py finance_books check <file>``, then
``import <file>``, for a file too big for the web server to take. The upload
waits in private storage (``finance/books_staged/``) and is deleted once
imported. One left there for more than a day (``STAGING_HOURS``) can't be
imported any more, and is deleted when the next file is uploaded.

1. **The file is read and checked**: it must be a books file of a format this
   lnldb reads (an older one is upgraded first, a newer one refused), and a CSV
   whose SHA-256 differs from the manifest's is named, as a warning, since
   editing one by hand is a fair way to fix an odd case. A column the code does
   not know is reported and left out; a missing one leaves the field's default.
   A CSV that isn't UTF-8, a number, date or true/false that can't be read (a
   spreadsheet can write them another way when it saves), or an id that isn't
   above zero stops the import, naming the file, the column and the first such
   value. So does a file whose sheets unpack to more than 200 MB
   (``MAX_SHEETS_BYTES``), or one stored file larger than that
   (``MAX_STORED_BYTES``): the books are a small part of it. Anything else the
   import or the database can't use stops it too, with the error in the report.
   Each file in the zip is read no further than the size it gives for itself.
2. **The check** runs the whole import inside a transaction and rolls it back,
   so it changes nothing. It lists what stops the import first: books here that
   are not empty, and every event, client, person or multi-bill it cannot find.
3. **The import** runs the same code for real, only when the check finds nothing
   that stops it, in one transaction: it all lands or none of it does. It is a
   row in the *Books exports and imports* log, with the report and the choices made.

*Empty books* means no Workday lines, entries, funding requests, encumbrances,
purchase orders, transfers, Workday balances or year closes. *Replace the books
that are here* (with the words typed, on the page; ``--replace`` on the command
line) deletes those first, with the overrides on them, inside the same
transaction.

Nothing is guessed:

* **An event** is the target's event with the same id and the same name and
  start; else the one ``import_real_events`` marked with that id; else exactly
  one event with that name and start. Anything else is listed. The way through
  is the ``target_id`` column of ``events.csv``: write the right event's number
  there and upload the file again. **A client** is the target's client with
  the same id and name, else exactly one client of that name, and
  ``clients.csv`` has a ``target_id`` column too.
* **A person** is found by username. One the target does not have stops the
  import, unless the check page says to leave those rows with no one, or to
  credit them to one named account.
* **An event, a client or a person** a row names that the file's own list of them
  has lost (a line deleted by hand) stops the import, whatever the check page says.
* **A multi-bill** an entry is linked to must already be the target's, with the
  same id, name, date and amount, unless the import takes the file's billing
  (below).
* **Reference data** is matched by its slug or code (a service color by its
  category's name, a suggestion rule by what it matches and suggests). A matched
  row takes the file's values, a missing one is made, and the target's other
  rows are left. Projects are matched by name under the same parent.
* **Every other row keeps its id** where that is free here, and takes the next
  free one where it is not; the check says how many. Rows are written without
  the forms' checks or ``save()``, so a row saved past a check loads, with its
  override, and ``created_on`` and the like keep their values. An override on a
  row the import doesn't write is left out with a warning. One on a row the file
  doesn't have, as a removed Workday line leaves behind, is quoted with its
  reason. One on a bill, when the file's billing isn't taken, is only named. A refund is
  written after what it refunds, since MySQL checks each row's links as it goes.
  The project tree is rebuilt afterwards.
* **Receipts** come from ``files/`` in the zip, checked against the manifest, and
  are saved into private storage. A receipt the file left out leaves its row with
  none, and the report lists them, unless the books aren't being replaced and the
  store here already has a file of that name. A row can only name a file in finance's own
  folder of the store (``finance/``): any other name stops the import. A receipt that is a web page or a script, by its
  name as for an upload (``models.is_web_page``), is kept with a warning that names it.
* **History** comes with each record: its past versions are attached to its id
  here, in revisions of their own with their dates, people and comments. The row
  numbers inside a stored row (its own, and its links to Workday lines, funds,
  events, people and the rest) are pointed at the rows here, using the old
  numbers the file carries; a field that no longer exists is left as it is, and a
  version with a link that can't be found here keeps that link's old number and
  is counted in the report. History pages already cope with versions that no longer fit
  (``RevertError``). A record's history holds only that record: a past version
  that is anything but a row of the record it is filed under is left out, with
  a warning that counts them, and so is one whose change ``revisions.csv`` has
  lost. Bills' history comes only with their billing (below).
* **The import is a revision of its own**: everything it wrote is saved in one
  revision, "Imported from <file>", by whoever ran it, so each record's history
  shows the day it arrived. *Replace the books* deletes the history of the rows
  it deletes, since the imported rows take the same ids.

**The figures are checked** before anything is kept: the rows and sums of each
file loaded, and the entries by fund, by funding request line and by fiscal year,
counted over the rows the import wrote, must equal ``totals.csv``, or the import
rolls back. A ``totals.csv`` that is missing or empty, or has no count of rows
for a sheet the import loads, can't be checked against, and the report warns
of it. Balances are compared and listed but never stop it: they depend on
which events are paid, and without the file's billing the bills are the
target's own. Workday
lines whose fingerprint differs under this lnldb's rules are counted in a
warning, because uploading a Workday export with them again would not skip them.

**Taking the file's billing** (*Take the file's billing* on the check page,
``--take-billing`` on the command line) is the cut-over of the move off the
Treasurer's laptop. That database is a copy of production, so a bill or a
multi-bill has the same id on both, and billing is stopped in production for the
day, so the file is right. ``Loader.take_billing`` writes, before the ledger
(entries link to multi-bills):

* bills, multi-bills, their charges and the emails that sent them, with who and
  which clients each went to and the kept invoices, over the rows with the same
  id here, and made where there are none. A charge on one of those multi-bills
  that the file does not have is removed. A bill here for another event than the
  file's stops the import, since then this is not a copy. Bills and multi-bills
  only here (made since the copy) are kept, and counted in a warning;
* *No bill needed*, matched by event;
* what billing wrote on each event (worktag, fund, Workday form, who filled it
  in, *entered into Workday*, *LNL's own event*, SGA-funded, when its prices
  froze), and its status: an event closed in the file and reviewed here is
  closed, and one reopened in the file is reopened, through
  ``events.workflow.move`` with nobody told, the close dated as in the file.
  Any other difference of status is the events app's, and only listed;
* each frozen price and its categories, on the same line of the same event. A
  file from before categories were frozen leaves those as they are;
* the history of those records, replacing what this database has of them, since
  the laptop's history started as production's.

Rows go in by ``update`` and ``bulk_create``, so no signal freezes prices again
or sends anything. Their counts and sums are checked against ``totals.csv`` with
the rest.

``finance/tests/books/v1/`` is a books file kept from format version 1, made of
invented data. ``test_books_import.py`` imports it on every run: that test is the
promise that old files keep loading. Never edit a kept file; add one for each new
version.

The bills moved here from the events app
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``Billing``, ``MultiBilling`` and their two email records used to be events
models. Two migrations move them, ``events 0019_move_bills_to_finance`` and
``finance 0003_bills_from_events``, and neither touches a bill table.
``sqlmigrate`` prints no SQL for either.

* **The tables stay as they are.** Each model names the ``events_*`` table it
  always had, linking tables included, so no row is copied.
* **The events app reads bills the same way.** It still reaches them as
  ``event.billings`` and ``event.multibillings``.
* **The one write is to ``django_content_type``.** The four models' rows are
  relabeled from ``events`` to ``finance`` and keep their ids, so the admin's
  history and the models' permissions follow them.

**Before deploying this, rehearse it on a MySQL copy of production.** It has
been run on SQLite, forwards and backwards, with the table definitions and rows
compared before and after, and it passed on a MariaDB copy of production on
2026-12-03. Rehearse it again on the copy made for the deploy. On the copy:

1. For ``events_billing``, ``events_multibilling``,
   ``events_multibilling_events``, ``events_billingemail`` and
   ``events_multibillingemail``, note the row counts and save the output of
   ``SHOW CREATE TABLE``.
2. Run ``python manage.py migrate``.
3. Check that:

   * the counts and table definitions are unchanged;
   * the four rows in ``django_content_type`` now read ``finance``;
   * an event with a bill still shows it on its *Billing* tab, and the
     multi-bill list still opens.

To undo it, run ``python manage.py migrate events
0017_is_sga_funded_squashed_0018_pricelist_extras``, before anything later is
migrated. That unapplies both migrations and puts the content types back. It
also takes back every migration that came after them, in every app that builds
on them, which drops most of the site's newer tables: on a database that has
moved on, restore the backup instead.

The weekly billing digest
~~~~~~~~~~~~~~~~~~~~~~~~~

``billing_digest`` emails the Treasurer the events ready to bill, the billing
that has waited too long, and the events ready to close (see *Billing stages*). It is one of the site's
scheduled jobs (``finance/jobs.py``), sent every Monday at 8 AM; the server's
side of that is under "Scheduled jobs" in ``docs/develop/deploy.rst``. To try
it by hand, run it with ``--dry-run``, which prints the email and sends
nothing, then once with ``--to`` and your own address. It
sends nothing when there is nothing to report, so a quiet week is not a
fault. Its links use the first host in ``ALLOWED_HOSTS``, so that should be
the site's own address.

How many days a bill waits before it is listed is the Treasurer's, in
*Finance configuration*: 14 days waiting on the client and 21 waiting on
approval to start.

Changing reference data
~~~~~~~~~~~~~~~~~~~~~~~

A Treasurer changes the vocabularies in the admin; see *What is editable without
a deploy*. Changing what an install starts with is a developer's job, and it is
two jobs, because ``0002_seed_reference_data`` has already run on every existing
install and Django never runs a migration twice:

1. Edit the seed, so a new database starts right.
2. Write a new data migration that brings an existing database to the same
   place. Rename what survives; create what is new; move entries and funding
   request lines off a retired row before deleting it, since the foreign keys
   are ``PROTECT``; and repoint any suggestion rule the change contradicts.

**A green test run says nothing about whether such a change reached a real
install**, because the suite builds a fresh database from the seed every time.
A catching-up migration should change only what still matches what was seeded,
so a Treasurer's own edits survive. Four migrations did exactly this before
the history was collapsed, and are worth copying from git.
``0006_revenue_sources`` and ``0007_sga_budget_source_name`` (in commit
``9634c6b``) show the pattern, and so does
``0016_revenue_sources_and_category_names`` (in commit ``8ae61ca``).
``0004_current_spend_categories`` (in ``9634c6b``) overwrites on purpose,
because the Treasurer asked for a new list, and its docstring explains how it
keeps that safe.

Adding to the app
~~~~~~~~~~~~~~~~~

**A setting read on a hot path** is cached in module state. Register its model
in :meth:`finance.apps.FinanceConfig.ready` or an admin edit will appear to do
nothing for up to a minute, even in the worker that saved it.

**A filter on when an event ran** uses :func:`finance.models.started_between`,
never a ``__date`` lookup. That lookup makes the database convert the time
zone of every row, and MySQL matches nothing, with no error, unless its
time-zone tables are loaded. Show the day with
:func:`finance.models.local_day`, because a stored time is in UTC and a 9pm
show is already the next day there.

**A CSV download** puts anything that isn't a figure or a date through
:func:`finance.reports.csv_cell`, so an event name typed by a client can't run
as a formula when the file is opened in Excel.

**A permission** does nothing until a group holds it. Add it to the Officer
group in ``fixtures/groups.json``, to the assertion in
``finance/tests/test_rollups.py``, and to a data migration for databases that
already exist; see *Who holds them*.

**A report** is a function in :mod:`finance.reports` that returns a
:class:`~finance.reports.Report`. Add it to :data:`~finance.reports.REPORTS`
(its slug, title, summary, and what period it takes) and to
``finance.views.reports._build``, or to ``BY_YEAR`` there if a year is all it takes. The page, the printout and the CSV come
with it.

**A field the queue fills in** goes through :mod:`finance.suggestions`, and has
to decide whether it is a lookup or a guess; see *Lookups and guesses*.

**A column in a Workday export** that Workday renames needs a *CSV column alias*
in the admin, not code. A column nobody has seen before is kept on the line as a
worktag, and the import says so.

Management commands
~~~~~~~~~~~~~~~~~~~

Three commands in ``finance/management/commands/``. Each one's docstring has
the details. The server runs the first weekly; the others are for moving the
books and for development.

``billing_digest``
    Emails the Treasurer the events ready to bill, the bills that have waited
    too long and the events ready to close. ``--to`` sends it somewhere else; ``--dry-run`` prints it.
    See *The weekly billing digest*.

``finance_books export``, ``check``, ``import``
    Writes the books file, and checks or imports one; see *The books file*. The
    file it writes can be read only by the account that ran it.

``import_real_events``
    Imports real event names from the production site's public API, to measure
    how often a billing memo names an event that exists. It refuses to run with
    ``DEBUG`` off. From a ``dumpdata`` file (``--file``) it takes only the events
    anyone may see: Public ones that are not tests.

Known limits and open questions
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* **LNL has no SGA budget yet.** One could come in FY28. Budgets can be entered, charged to and
  reported to SGA (see *SGA budgets* and *The Budget Report Form*).
* **SGA's payment requests.** It is not known whether SGA wants one payment
  request a budget line or one a purchase, so the Budget Report Form gives
  both. Once that is known, the other can go.
* **Workday's Tracking worktag is not always right.** It names the fund from
  FY27 on and the queue reads it as a lookup, but at least one FY27 line is
  tracked "SGA Budget" although LNL has no budget. Such a row is tagged *No
  FY27 budget*: SGA Budget money normally names a budget line, so the fund has to
  be changed by hand, or the row saved past the check. A person still checks every row.

Building these docs
~~~~~~~~~~~~~~~~~~~

The reference sections below are generated from the code's docstrings, so a
docstring is documentation and is worth keeping accurate. To build the site
locally::

    python -m sphinx -b html docs docs/_build/html


Tests
-----

``python manage.py test finance`` runs about 2,800 tests across just over 60 modules (December 2026). The
module map, and what each one is responsible for, is the docstring of
:mod:`finance.tests`; the notes here are the things that are not obvious from
reading it.

**Everything that touches money asserts on exact Decimals.** A test that
accepts ``almost equal`` would pass against the very defect *Cents, and only
cents* describes, so balances are compared to ``Decimal('0.00')`` and not to
zero-ish.

**The importer is tested against real exports, not tidied ones.** The fixtures
carry the things Workday actually emits: a UTF-8 BOM, parenthesized
negatives, thousands separators, newlines inside quoted memos, non-breaking
spaces in headers, a report title above the table, and an ``.xlsx``
``<dimension>`` element that understates the sheet. Each of those is a bug that
reached the Treasurer once.

**Guards are tested from the direction that bypasses them.** The immutability
of :class:`~finance.models.WorkdayTransaction` is asserted through
``objects.filter(...).update()`` and queryset ``delete()`` as well as through
the model, because those are the paths that do not call ``save()``. The
accounting rules are asserted against the database constraints as well as
against ``clean()``, for the same reason.

Code reference
--------------

Generated from the docstrings. The sections above say why; these say what each
function and class does.

Models
~~~~~~
.. automodule:: finance.models
    :members:
    :undoc-members:

-----

Importer
~~~~~~~~
.. automodule:: finance.importers
    :members:
    :undoc-members:

-----

Purchase orders
~~~~~~~~~~~~~~~
.. automodule:: finance.purchase_orders
    :members:
    :undoc-members:

-----

Auto-suggest
~~~~~~~~~~~~
.. automodule:: finance.suggestions
    :members:
    :undoc-members:

-----

Calculators
~~~~~~~~~~~
.. automodule:: finance.calculators
    :members:
    :undoc-members:

-----

Settling against encumbrances
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.encumbrances
    :members:
    :undoc-members:

-----

Checks and overrides
~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.checks
    :members:
    :undoc-members:

-----

Corrections
~~~~~~~~~~~
.. automodule:: finance.corrections
    :members:
    :undoc-members:

-----

Billing stages
~~~~~~~~~~~~~~
.. automodule:: finance.billing
    :members:
    :undoc-members:

-----

Balances
~~~~~~~~
.. automodule:: finance.balances
    :members:
    :undoc-members:

-----

Reports
~~~~~~~
.. automodule:: finance.reports
    :members:
    :undoc-members:

-----

Kept copies of reports
~~~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.kept
    :members:
    :undoc-members:

-----

Funding Request Report Form
~~~~~~~~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.frrf
    :members:
    :undoc-members:

-----

Budget Report Form
~~~~~~~~~~~~~~~~~~
.. automodule:: finance.brf
    :members:
    :undoc-members:

-----

Downloads
~~~~~~~~~
.. automodule:: finance.downloads
    :members:
    :undoc-members:

-----

Multi-bill invoice
~~~~~~~~~~~~~~~~~~
.. automodule:: finance.multibill_invoice
    :members:
    :undoc-members:

-----

Activity
~~~~~~~~
.. automodule:: finance.activity
    :members:
    :undoc-members:

-----

Filters
~~~~~~~
.. automodule:: finance.filters
    :members:
    :undoc-members:

-----

Locks
~~~~~
.. automodule:: finance.locks
    :members:
    :undoc-members:

-----

Views
~~~~~
.. automodule:: finance.views.dashboard
    :members:
    :undoc-members:

.. automodule:: finance.views.ledger
    :members:
    :undoc-members:

.. automodule:: finance.views.ingest
    :members:
    :undoc-members:

.. automodule:: finance.views.detail
    :members:
    :undoc-members:

.. automodule:: finance.views.projects
    :members:
    :undoc-members:

.. automodule:: finance.views.events
    :members:
    :undoc-members:

.. automodule:: finance.views.balances
    :members:
    :undoc-members:

.. automodule:: finance.views.billing
    :members:
    :undoc-members:

.. automodule:: finance.views.corrections
    :members:
    :undoc-members:

.. automodule:: finance.views.reports
    :members:
    :undoc-members:

.. automodule:: finance.views.shared
    :members:
    :undoc-members:

-----

Forms
~~~~~
.. automodule:: finance.forms
    :members:
    :undoc-members:

.. automodule:: finance.billing_forms
    :members:
    :undoc-members:

-----

Autocomplete channels
~~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.lookups
    :members:
    :undoc-members:

-----

Template tags and filters
~~~~~~~~~~~~~~~~~~~~~~~~~
.. automodule:: finance.templatetags.finance_extras
    :members:
    :undoc-members:

-----

Books file
~~~~~~~~~~
.. automodule:: finance.books.format
    :members:

.. automodule:: finance.books.export
    :members:

.. automodule:: finance.books.load
    :members:

.. automodule:: finance.books.upgrades
    :members:

-----

Admin
~~~~~
.. automodule:: finance.admin
    :members:
    :undoc-members:

-----

App configuration
~~~~~~~~~~~~~~~~~
.. automodule:: finance.apps
    :members:
    :undoc-members:

-----

Test suite
~~~~~~~~~~
.. automodule:: finance.tests
    :members:
