"""
The finance test package.

The tests live in the ``test_*`` modules, grouped here by what they cover
rather than alphabetically.

**The data model**

``test_models``
    Fiscal years, the money helper, entry types, the immutability guarantee,
    line identity, and every accounting rule enforced in ``Model.clean()``.
``test_model_details``
    The narrower model surface the pages lean on: the money helper, fiscal
    years from the settings row, the settings cache and its fallbacks, how each
    row reads in a picker, project rollups, client type and partition crossing.
``test_config``
    The settings that moved into the admin: the singleton settings row and
    what follows it, service colors, column aliases, and cache invalidation.

**Getting data in**

``test_importers``
    Reading Workday's CSV and ``.xlsx`` exports, and deciding what is a
    duplicate.
``test_importer_parsing``
    The parsing layer on its own: encodings and the BOM, delimiter sniffing,
    the header hunt, amount and date dialects, column aliases, and the staging
    helpers behind the two-step import.
``test_ingest``
    What the queue says, and the paths around its main flows: what an import
    reports, the staged upload, logging an encumbrance, settling, the
    suggestion JSON endpoint, filing a credit as a refund, and matching and
    drawing down encumbrances. The main flows themselves (upload and
    confirm, reconcile, undo, bulk reconcile) are in ``test_views``.

**Deciding what a line means**

``test_suggestions``
    What the export tells us outright versus what we only infer, and the
    rule ordering that keeps those apart.
``test_calculators``
    The dashboard's numbers.
``test_sums_and_dates``
    Figures that have to add up (the dashboard against the Income and Spending
    report, a payment shared across a multi-bill, a figure spread across a PO
    line), and that today is the site's day.
``test_event_costs``
    Costs that belong to one event: suggesting the event on an expense, each
    event's billed / received / cost / margin figures, and the pages that show
    them; the event P&L, the ledger's event filter, the dashboard panel, the
    queue row and the event's own Billing tab.
``test_balances``
    What each fund holds: revenue naming a fund, SGA's A/F/S reference rules
    and the near-miss when a memo's letter disagrees with lnldb's, each
    account's cash from a Workday balance split between its funds, and the
    balance page, its inputs, and closing and reopening a year.
``test_revenue_sources``
    Where income comes from and what LNL is owed: the source deciding the
    fund, SGA's payments naming their request (reimbursements in, money taken
    back out), what SGA still owes per request and how old it is, the queue's
    reading of SGA's journal entries and of multi-bills, and the dashboard's
    revenue figures.
``test_reports``
    The Reports tab: an event's costs that SGA pays for, the period a report
    covers and what it is compared with, the income and spending, fund
    balances, events and owed-to-LNL reports against figures small enough to
    add up by hand, the CSV, and the ledger's download.
``test_report_wording``
    What each report says around its figures, word for word: its notes, its
    warnings, the line under each headline and each table's total line.
``test_frrf``
    The Funding Request Report Form: which purchases are on it, which receipt
    backs each and how they are numbered, the report's warnings, the PDF with
    each receipt on its own labeled pages, and the page and its permission.
``test_budgets``
    SGA budgets: one a year, named for it, with Request IDs, categories and
    requested and approved amounts; charging budget lines, the pickers, the
    queue reading a memo's Request ID and Tracking, deposits and returns, and
    the dashboard and ledger.
``test_brf``
    The Budget Report Form: SGA money and group funds per line, the last
    day spent, receipts numbered line by line, the lines nothing was spent on,
    a line's PDF and the zip, and the answers typed on the page.
``test_activity``
    What LNL's work was worth, from the events app: pricing every show in bulk
    exactly as the events app does, which shows count, and which terms a
    fiscal year holds. The reports made of it are tested in
    ``analytics.tests.test_reports``.
``test_statements``
    Profit and loss and the Balance sheet: work counts in its own year, the
    two agree, and a figure not known is never a zero.
``test_kept_reports``
    A report kept as it stood, and its CSV read back into tables.
``test_books_start``
    Every line imported is in the books: the queue, the balances and the
    reports count old lines like any other, and an older export moves the
    books' start back and says so on the import's confirmation.
``test_purchase_orders``
    Workday's Purchase Order Status report, on an invented report in its
    shape: reading it, what an upload proposes to encumber, and the review
    page that applies it.
``test_po_queue``
    Charges arriving on a purchase order: the queue's exact match and its
    pre-chosen encumbrance, Match & settle all, proportional draws, the
    double-count guard, and credits going back on the encumbrance.
``test_po_keep_in_step``
    Later uploads of the report: a line Workday changed or the ledger left
    short, the leftover on a closed or fully charged line, a hand-made
    encumbrance already charged, an order missing from the report, the check
    against Workday's figure, and the order on its encumbrance page.
``test_multibill_payments``
    A payment linked to a multi-bill: the rules, each event's share of it, what
    the queue suggests, and the pages that show it.
``test_books_export``
    The books file's export: nothing in finance is left out by accident, the
    same books make the same CSVs, and who may take a copy.
``test_books_import``
    Loading a books file: it comes back the same, into empty books only, and
    the file kept from each format version in ``tests/books/`` still loads.
``test_books_totals``
    What the export and import say and write that no other test read: every
    control figure in ``totals.csv``, the hash each logs, and the import's
    words for a file it can only partly take.

``test_workday_funds``
    Workday's funds as rows: what the forms offer, a retired one, and what
    marks a student organization.
``test_files_in``
    What finance takes from a file someone hands it, and what it leaves out.

**Edge cases, by area**

``test_books_import_edges``
    Damaged books files, history a second import must not double, and a time
    written without its zone.
``test_figures_agree``
    Figures and names that have to agree from one finance page to the next.
``test_importer_edges``
    Workday exports at their edges: amounts, minus signs, the fiscal year's
    last and first day, and who may take a line out again.
``test_po_edges``
    Purchase orders and encumbrances at their edges.
``test_suggestion_edges``
    The suggesters, the checks, the filter bar and the multi-bill invoice,
    each in a case nothing else reached.
``test_billing_edges``, ``test_form_edges``, ``test_queue_edges``
    The billing pages, the forms and the queue given what nobody sends on
    purpose.

**Checks and ways through**

``test_checks``
    Checks saved past on the SGA Funding pages and on entries: the first save
    stops, *Save anyway* needs a reason, and the override is recorded and cleared.
``test_checks_billing``
    The same on the billing, balance and encumbrance pages.
``test_corrections``
    Removing a line imported by mistake, and moving a funding request or a
    budget line to the other side with its money.
``test_odd_data``
    One example of every kind of odd data an override lets in, with every
    finance page, form, report, CSV and PDF opened over it. A new check adds
    its odd data here.
``test_merge_review``
    Problems that only show after something else has happened: client text in a
    message, a retired value, a bulk draw undone, a show late in the evening.

**Forms and pages**

``test_forms``
    Field-level rules, the direction split, and what each form offers.
``test_form_rules``
    The rules that only show up in combination: cross-year funding requests,
    the fund/FR-line pairing, split formset arithmetic, and the fields each
    form deletes rather than validates.
``test_views``
    The pages, their permissions, and the flows that span several requests:
    among them the queue's upload, reconcile, undo and bulk reconcile.
``test_ledger``
    The spreadsheet page specifically: sorting, filtering, column visibility
    and the bulk action bar.
``test_detail``
    One bank line and one entry: splitting, deletion, and the audit trail
    reconstructed from django-reversion snapshots.
``test_page_words``
    What the pages that change the books say afterwards, word for word, and
    what the queue's script is answered with.
``test_billing``
    Bills and multi-bills. The bill pages and the multi-bill invoice came from
    the events app with the bills, tests and all. The rest is the multi-bill's
    own: its total and how each charge is priced and rounded, which events it
    may cover and what happens when their clients differ, its pages and when
    they refuse a change, marking it paid, its invoice and the events'
    invoices that can follow it, and how the rental check and revenue by
    client read it.
``test_billing_page``
    The Billing page and the stages it lists bills by: which stage a bill is
    at and since when, the fiscal-year and partition filters, each tab and what
    it offers, recording a worktag and an ISD, deciding an event needs no bill,
    starting a multi-bill from ticked events, the event page's Next step box,
    and the menu entries that replaced the events app's billing lists.
``test_bill_payments``
    Payments for bills: the queue finding the bill a payment settles by the
    ISD number recorded on it, before the memo's event name; marking the bill
    paid when its payment is filed, from the queue or a multi-bill's split;
    the Mark paid form for either kind of bill, which asks how it was paid
    when nothing filed covers it, and replaced the one-click buttons; and what
    an unpaid bill has received and owes, the same on the Billing page as on
    the Owed to LNL report.
``test_billing_closing``
    The end of billing: closing events from the Billing page's Paid and No
    bill needed tabs, one row or ticked together, as the event page's Close
    button does, and asking why while money is still owed; and the weekly
    digest the ``billing_digest`` command emails the Treasurer, with the
    limits it reads from Finance configuration.

``test_ui_rules``
    Rules of the finance pages' look, checked against the templates.

**Everything else**

``test_two_at_once``
    Two people with one page open: an entry, a split or an encumbrance is held
    back only when both changed the same box.
``test_locks``
    Two people changing the books at once: that every page that changes money
    waits its turn, and reads the figures after the wait.

``test_page_speed``
    That the pages ask the database as many questions with five of everything
    as with two, and that the totals worked out without loading every event
    are the ones the slower code gives.

``test_rollups``
    The batch figures behind the listing pages (that each equals the
    per-row property it stands in for, and that its query count stays flat as
    rows are added) together with the group fixture that decides whether a
    fresh install can open the app at all.

``test_admin``
    That every registered admin page loads, and that the guards on the
    read-only and singleton models hold.
``test_import_events``
    The ``import_real_events`` management command: that it never imports an
    event twice, deletes one a transaction is linked to, or copies private
    fields off the production record.
``test_lookups``
    The autocomplete channels, including their permission gate and escaping.
``test_templatetags``
    The filters and tags, and in particular that each one survives being
    handed ``None`` or a non-numeric value.

``util``
    Shared fixtures and builders, among them ``FinanceViewTestCase``,
    ``CacheResetMixin`` and the billing page's ``show``, ``bill`` and
    ``multibill``. Not a test module.
"""
