# Finance

The Treasurer's books: Workday exports are imported into a queue, and every line is settled by hand into entries charged to funds, SGA funding requests or budget lines, and linked to events. The app also holds billing and multi-bills, encumbrances, purchase orders, balances, and reports for the board and for SGA.

**`docs/reference/finance.rst` is the source of truth.** It has the glossary ("Words used throughout"), where the code is, the ledger, settling, fund balances and the page layout rules. Read the parts that bear on your change first. `docs/help/finance/` is the Treasurer's guide. Any change to how finance works updates both.

## Product rules (from the Treasurer; don't relitigate)

- **Pre-fill aggressively, never decide.** Suggestions (`finance/suggestions/`) may fill a box. They never save, and rendering a page never writes. Each pre-filled box shows a caption saying where its value came from. No code path may classify money without an entry a person confirmed: there is no automatic "history", and every imported line is settled by hand.
- **The memo beats Workday.** The Treasurer types memos as `{what}, {FR line}, {FR code}`, for example `Velcro restock, consumables, (A.27.16)`. A request number in the memo always fills the request, if exactly one open request has it (a closed one is a warning), and Workday's spend category never overrides what the memo implies. A near-miss code (for example `A.27.16` in the memo, `F.27.16` on file) is a "check it" suggestion, never a fill.
- **Picking an FR line** looks the same everywhere: a request box, and beside it the lines indented under their request.
- **Nearly every rule can be overridden.** A new refusal is an overridable check (`finance/checks.py`): "Save anyway" plus a required reason, recorded as a `RuleOverride`. A rule may only be fixed if breaking it would make lnldb's own figures contradict each other, and then the UI must offer another way to record the odd case. Fixed today: an event in a group, on a multi-bill or marked No bill needed gets no bill of its own, and a paid bill is marked unpaid before it is edited. When you widen what a rule accepts, check every reader of that data: odd data must never crash a page (`tests/test_odd_data.py`).
- **Charges over an encumbrance always warn**, even when the encumbrance stretches to cover them. Undoing a match puts the money back on the encumbrance, read from `ParsedTransaction.held_before_match`. It may merge an entry back into its line, never lose the money. How far one stretches over a charge (`suggestions.encumbrance_stretch()`, 10% to start) and how near one must be for a queue row to warn about it (`encumbrance_close_enough()`, 25%) are two settings on purpose, on *Finance configuration* in the admin.
- **No bill needed is the Treasurer's decision, with two exceptions**, both asked for by the Treasurer and both marked `automatic=True`: an event that comes to $0 when it is reviewed (`billing.record_free_event`), and one ticked "LNL's own event" (`billing.sync_lnl_own`). Nothing else on the site may create one or delete one the Treasurer made (loading a books file brings its own). For an event in a group the whole group's price is judged, and undoing the review takes the automatic one back.
- **Closing goes through `events.workflow.move`**, never by setting `closed`. An event that needs no bill closes itself; a paid one waits for a person. Kinds with `billable` off never reach the Billing page.
- **Costs linked to an event wait** in "Event costs awaiting payment", outside Legacy, until the event is paid, marked No bill needed, or closed. A declined event's costs never wait. This goes for every fund that carries forward, Legacy and the Mandatory Transfer, for encumbrances, and for a cost with no fund yet. Costs on SGA-paid funds don't wait. New balance figures must follow the same rule.
- **Revenue can link to a multi-bill; expenses can't.** Any per-event revenue figure must include the `calculators.multibill_income` shares.
- **Billing an event freezes its prices** (`events/pricing.py`, connected in `finance/apps.py`), as making a quote does and an estimate doesn't, and `finance/activity.py` reads the frozen price first. A correction bill freezes what changed since.
- **A second bill for an event is always a correction.** Payments are measured against `latest_bill`, which is what makes an event paid. A group usually has one multi-bill, but it can have several, for different clients.
- `Event2019.is_sga_funded` decides what a show is charged: rentals and one-offs only if it is SGA-funded, otherwise the full price. The client's type never decides it: a student organization can hold an event SGA says LNL has to charge for, and the bylaw that stops LNL charging could change. What an event *counts* as is `models.client_type_answer`: LNL's own box, the event's own category, the client's category, then the funds. An event ticked "LNL's own event" is `ClientType.INTERNAL` whatever client it is on.

## More rules that are easy to break

- **`finance/models/` is a package split by subject** (its `__init__.py` lists the modules). Import from `finance.models`, which brings every name back. A new public name goes in `__init__.py` and its `__all__` too, or other code can't import it from there and the docs leave it out. A `mock.patch` names the module that looks the name up (`finance.models.basics.CACHE_SECONDS`): patching the package's copy changes nothing. No module is named after a name the package exports, so `finance.models.money` stays the function. `finance/forms/`, `finance/suggestions/` and `finance/purchase_orders/` are split the same way, with the same rules.

- **Billing:** the worktag is confirmed with the client for every event, even when one is on file. The Treasurer may skip that with a reason (the `worktag-unconfirmed` check), and the pages then say *Not confirmed*. The client form keeps updating the client's worktag and fund, except when the new fund would switch the client between Student Org and Department (`models.changes_client_type`). Finance takes over an event once it is approved for billing; the events app's VP review stays as it is.
- **Encumbrances from POs:** when a funding request or budget line runs short, the encumbrance stays on the memo's line with a warning. It is never moved to Legacy. The queue picks a PO line in advance only on an exact match of invoice number and memo. Every bill on a PO draws from the same encumbrance. A credit gives back to it while the PO is open, up to what the bill drew.
- **No supplier-specific logic in code** ("if Barbizon, then this category"). Suggestions come from the memo, Workday's own columns, ISD numbers, the PO report, earlier purchases, and the admin-editable suggestion rules.
- **Workday's funds are `WorkdayFund` rows,** edited in the admin; records store the number. Ask `models.is_student_org_fund(number)`, never compare with 810.
- **Projection (315-AG) is a starting position, not a lock.** Projection purchases on a funding request are often paid from 226-AG and paid back there. Counting 315-AG money on the Event Production side needs a reason (the `partition-crossed` check), never a refusal; 226-AG money on the Projection side only shows a warning.
- **Changes to the books take turns:** a view that changes money is decorated with `@locks_books` (`finance/locks.py`), under its permission checks, so every figure is read after the wait. A view that has to do something first calls `lock_books()` inside instead. It is one lock on purpose; don't add row locks of your own beside it. `tests/test_locks.py` fails for a new page that neither takes it nor says why not.
- **A form that changes the ledger** uses `KeepsOthers` or `RowSinceOpened` (`finance/forms/entries.py`), so a save is held back only when two people changed the same box.
- **Import identity:** Workday's Operational Transaction names a document, not a line, and identical lines can be real. The ledger holds as many copies of a line as the fullest export ever showed (`importers._resolve_duplicates`). Imports read CSV and .xlsx alike.
- **Receipts go through `finance:receipt`**, which checks `view_subledger` and `view_subledger_receipts`. `ReceiptFileField` makes every `.url` point there, so templates and forms need nothing special. Never link a receipt's media path. A new upload is judged by the name it will be kept under (`models.check_receipt_upload`). Importing a books file keeps a receipt that is a web page, and warns about it. A receipt's name shows in the admin and on the report forms only to someone with `view_subledger_receipts`. The server must also refuse `/media/finance/` itself (`docs/develop/deploy.rst`).
- **Pre-fill sources that mislead:** Workday tags almost everything LNL buys "Audio Visual Equipment" (rentals, film rights, parts and real gear alike), so its spend category is a weak hint. The FY27 *Tracking* worktag is sometimes wrong too. Neither ever outranks the memo.
- **A long list's events carry their clients, hired gear and bills as plain lists** (`models.as_lists`), so read those with `finance.models.held(event, 'billings')`, never `event.billings.all()`, which would ask for each event. `held` works on an event loaded any other way too.
- **Finance has what the Treasurer needs to do the books, and statements made from them.** What exec uses to decide is analytics': what LNL did, who for and what it was worth, and what clients paid from year to year. *Service mix*, *Clients by type* and *Revenue by client* left the dashboard for analytics' *Money* tab on 2026-12-27. The functions behind them stay here (`calculators.revenue_rows` and the three after it), and analytics calls them.

## Decided against (don't build these unless the maintainer asks)

Each of these was built or proposed, then rejected by the Treasurer. The reasons are in git history and `docs/plans/`.

- Forecasting of any kind: the forecast, "Can we afford it?", planned purchases, the draft budget and a minimum reserve. All were removed. It may come back one day, so ask, don't assume.
- A "history" that classifies old lines automatically, or a pinned books-start date. Every imported line is settled by hand, and the books start at the oldest line.
- A separate Workday revenue section on Balances. Revenue lines go into the normal ledger through the normal queue.
- Linking expenses to multi-bills. Only revenue links to one. The Treasurer allows it if someone comes to need it.
- Hand-logged expected income. "Billed, not paid" comes only from bills, and nothing counts before a bill exists. Don't flag events whose costs are waiting but which have no bill yet.
- A second, extra bill for added charges. A second bill is always a correction.
- Descriptions of what a page is for under its title, and green or amber buttons. (Hint words in an empty box were on this list until 2026-12-17. They are allowed now, as on the rest of the site, and a picker's are worded the same everywhere: "Type to search", "Type to add one or more", "Add another".)

## The books file

- **A new field or model in finance updates `finance/books/format.py` in the same change**: a column, or a line in `LEFT_OUT` with why. `tests/test_books_export.py` fails until it does. Never rename a file or column there to match a renamed field: change the field the column comes from. A change of meaning (a field split, a code reworded, a sign flipped) raises `VERSION`, adds a step in `finance/books/upgrades.py`, and keeps a file of the new version in `finance/tests/books/v<n>/`. Never edit a kept file.

## Words (fixed; also in the glossary)

- **Settle** a Workday line, never file, allocate or reconcile it. What is written is an **entry**. An entry is **charged to** a fund or FR, **linked to** an event, and payments are **received** against a bill. Internal names (`reconcile`, `unfiled_*`) stay as they are.
- **Encumbrance / encumbered**, never "reserved".
- SGA states: "Pending SGA Approval" (approved amount blank) and "Denied" ($0).

## Figures

- Format money with `finance.models.dollars` in Python, or the `money` and `figure` template filters; never `"$%s" % amount`.
- Below zero is shown in parentheses, `$0` means zero, `?` means not known yet, and a gray dash means it doesn't apply. Where figures add up, money going out is shown below zero. In reports, `None` means doesn't apply and `reports.UNKNOWN` means not known.
- Documents for clients and SGA keep their own convention: invoices show `-$25.00`, and the FR and Budget Report Forms show positive figures, as SGA's PDFs do.

## UI

Follow "Page layout" in the reference doc: every page extends `finance/base_finance.html` and fills in the site's header blocks (`page_title`, `page_actions` and the rest, then `page`), panels, tiles, tables and tags are the site's shared ones (`card`, `lnl-stat`, `lnl-table`, `lnl-tag`; finance's own copies were removed because they drifted), a button's size comes from where it sits (no `btn-sm`), there is one gold primary action per group, rows are removed with an `lnl-x` X (the site's shared one, `static/js/formset_rows.js`), there is one icon per meaning, and colors come from the site's tokens (`--lnl-*` in `lnl-theme.css`) in both light and dark mode. A Projection row has the site's thin purple bar (`lnl-row-projection`), not a tinted background; `DESIGN.md` has the color rules. `DESIGN.md` decides how finance looks, as it does everywhere: finance has no look of its own. An *Edit* button is the soft blue `btn-outline-primary`. Never put a bare number inside an empty input box, where it reads as the answer already given; hint words that say what to type are fine, and the site's pickers get theirs from `site_tmpl/ajax_select/`. The line under a title gives facts about the period or record, never what the page is for. The year and side picker (`area_bar`) shows only on lists and reports it narrows: a form or a record's page empties the block. `tests/test_ui_rules.py` enforces part of this.

## Migrations

- The finance migrations were squashed twice while the app had not been deployed: `0004` keeps its `replaces` list, and `0001` has none on purpose (its docstring says why). Don't squash again without asking the maintainer, and keep that list.
- Reference data (spend categories, fund and revenue sources, partition codes, suggestion rules, Workday funds) is in `finance/reference.json`, and until the collapse also seeded in `0002_seed_reference_data` (the root CLAUDE.md's rule on the club's lists). A change to rows production already has is a rows migration, which has to rename what survives, create what is new, move transactions and FR lines off retired rows before deleting them (those foreign keys are `PROTECT`), and re-point suggestion rules first: theirs is `CASCADE`, so deleting a spend category deletes its rules without a word.

## Workday and SGA facts that explain the code

- Workday lines post weeks late and are dated back to the invoice date, and P-card lines appear only when an expense report is approved. Import the whole fiscal year each time; re-uploads skip duplicates. A balance can disagree with the ledger for its own day.
- Workday has no freight line: a PO's freight is spread across its item lines in proportion to their size. A journal line matches its PO line exactly on invoice number plus memo.
- Checks and cash sale forms are in Workday's separate YTD Revenue export. They go through the normal importer into the normal ledger.
- SGA codes are `[A|F|S|E|?].[FY two digits].[sequence]`, where `?` or `X` stands for a part SGA left out. Budget lines have a four-digit Request ID instead. Funding requests are paid back after the spending; a budget is deposited at the start of the year, and whatever is unspent goes back to SGA. Legacy (226-AG) and the Mandatory Transfer (315-AG) carry forward.

## PDFs

Everything finance draws uses WeasyPrint (`pdfs.views.write_weasyprint_pdf`): invoices, multi-bills, and the FR and Budget Report Forms, whose receipt pages are drawn with ReportLab and joined with pypdf. The site has no other HTML engine (xhtml2pdf is gone). If WeasyPrint won't run on your machine, the tests swap it for `finance.tests.util.blank_page`, and the few that read what it drew skip without pango (`WEASYPRINT_DRAWS`). The two forms share `site_tmpl/finance/partials/_report_form_style_pdf.html`, which turns off ligatures so the text copies as typed. pypdf 7 only lets a page be changed (rotated, or drawn onto another page) when it belongs to a `PdfWriter`, so `finance/frrf.py` copies receipts into one with `PdfWriter(clone_from=...)`; a page taken straight from a `PdfReader` fails, and `receipt_pages` turns the failure into a quiet "could not be included" page.
