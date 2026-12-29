# Plan: export and import the finance books

Asked 2026-12-11. Status: **Phases 1 (format and export), 2 (import the ledger) and 3 (history) built 2026-12-16; Phase 4 (the cut-over) built 2026-12-16. Production keeps its own bills (decided 2026-12-17), so the move imports without `--take-billing`, and the cut-over was deleted on 2026-12-28. Still needs to happen: Phase 5 and the move, after the deploy.**

**Decided 2026-12-17 (maintainer, with the Treasurer and Dillan): production's billing is right, the laptop's books are.** Production has every bill sent and paid; the laptop has the ledger and the Workday exports. The move imports the file without `--take-billing`, which takes the ledger, funding requests, purchase orders and encumbrances with their history and leaves production's bills as they are. It is one move after the deploy, and nothing of it is kept for later.

**Decided 2026-12-28 (maintainer): the cut-over is deleted.** `--take-billing`, *Take the file's billing* and the code and tests behind them are gone, since the move never uses them. An import reads a file's billing sheets and leaves them out, as it did without the option.

## What was asked

A way to take the financial data out of the finance module and bring it back in, in a standard format (CSV), that keeps working as the finance code changes. Two uses:

1. **The move.** The Treasurer's books live in a SQLite file on a laptop. When finance is merged to `master` they have to land in production (MariaDB), which will have no books of its own.
2. **Portability.** A copy of the books that does not depend on the database or on lnldb, in case the data ever has to leave, or come back.

## What's there today

- `tools/devdata/move_finance_work.py` and `clear_finance.py` moved the books once, between two SQLite files. They use `dumpdata` JSON, which names every model and field as the code has them that day, so a file from last month may not load today. They work on SQLite only, delete the target's finance rows without asking, skip bills, and point every user link at one account. They are developer tools and were never meant for production.
- Finance has 24 tables. Three kinds of link leave the app: events and clients (`events.BaseEvent`, `Organization`, `Category`), users, and files (receipts, and the invoice kept with a sent multi-bill).
- Bills and multi-bills belong to finance but production already has years of real ones, in tables that keep their `events_*` names.
- Billing work also writes to the events app: closing, the worktag and fund, "entered into Workday", and the frozen prices.
- History is django-reversion. Each stored version holds the row as JSON, with the row numbers of the day it was saved.

## Decisions

Asked of the maintainer on 2026-12-11:

| Question | Answer |
|---|---|
| Does billing work done in the local copy have to reach production? | **Yes.** Bills, multi-bills, payments, ISDs, No bill needed and closes all move, with the event fields that billing writes. |
| What if the target already has books? | **Import only into empty books.** No merge. |
| Where is it run? | **Both from the Django admin.** |
| Does the change history move? | **Yes**, and the export and the import show in the history themselves. |
| Is the Treasurer's database a copy of production? | **Yes.** Its events have production's own numbers. The id with name and date check is the path that will be used. The `import_real_events` marker and the unique name and date stay as fallbacks. |
| What about a file too big to upload? | **The admin takes what fits, the command takes the rest.** The page says plainly when a file is over the server's limit, and the webmaster runs the same import with the command. No server setting changes. |
| Who may export? | **Officers and superusers** (changed 2026-12-16 from the Treasurer alone, see Open for review). Import still needs a superuser as well. |
| Cells a spreadsheet could run as a formula (starting `=`, `+`, `-` or `@`)? | **Written as they are.** The data comes back unchanged and the round trip stays byte for byte. The README warns about it. |

Made while designing, for review:

- **The file is a zip of CSV files**, one per kind of record, with a manifest and a README. Called a *books file* below, named like `lnl-books-2026-12-11.zip`. CSV is UTF-8 with a header row, dates as `YYYY-MM-DD`, times in UTC, money as plain decimals (`-25.00`), `true` and `false`, and an empty cell for "no value". Any spreadsheet or script can read it without lnldb.
- **The format is written down in code, apart from the models** (`finance/books/format.py`): each file's name, its columns, and which model field each column comes from. File and column names use the glossary's words (`entries.csv`, `workday_lines.csv`, `funding_request_lines.csv`), not class or table names. Renaming a model or a field changes one line in the format and nothing in the file.
- **"Empty books" means no ledger rows**: no Workday lines, entries, funding requests, encumbrances, purchase orders, transfers, checkpoints or year closes. Reference data and bills may be there, because a new install seeds the first and production has the second. Following "hard to get wrong, never impossible", a superuser can tick *Replace the books* and type the confirmation shown, which clears the ledger rows first inside the same transaction.
- **Rows keep their numbers when the number is free in the target**, and get a new one when it is taken. With empty books that means ledger rows keep theirs (links and bookmarks still work) and only bills and reference data are ever renumbered.
- **Nothing is guessed.** A link the import cannot follow stops it, with a list, before anything is written.
- **The whole import is one database transaction.** It all lands or none of it does.
- **A management command runs the same code** (`manage.py finance_books export|check|import`). The admin page is the front door, as asked. The command is there for tests, rehearsals on a copy, and a file too big for the web server's upload limit.

## The books file

```
lnl-books-2026-12-11.zip
  README.txt              what each file is, in plain words, and how the links work
  manifest.json           format version, lnldb commit, who exported and when, and per file: columns, row count, SHA-256
  totals.csv              control figures taken at export (see "Checking the result")
  settings.csv            finance settings
  workday_funds.csv
  spend_categories.csv    reference data ...
  funds.csv
  revenue_sources.csv
  accounts.csv            partition codes
  column_aliases.csv
  suggestion_rules.csv
  spending_targets.csv    added 2026-12-27; an older file without it still loads
  service_colours.csv
  projects.csv
  funding_requests.csv    funding requests and budgets
  budget_categories.csv
  funding_request_lines.csv
  workday_lines.csv       the ledger ...
  entries.csv
  encumbrances.csv
  purchase_orders.csv
  purchase_order_lines.csv
  transfers.csv
  checkpoints.csv
  year_closes.csv
  overrides.csv
  bills.csv               billing ...
  multibills.csv
  multibill_events.csv
  multibill_charges.csv
  bill_emails.csv
  multibill_emails.csv
  no_bill_needed.csv
  event_billing.csv       what billing wrote on each event
  event_frozen_prices.csv
  events.csv              every event the books mention: id, name, start, client
  clients.csv             every client the books mention
  people.csv              every username the books mention
  history.csv             past versions
  files/                  receipts and kept invoices, at the paths the CSVs name
```

How links are written:

| Link to | Written as | Found again by |
|---|---|---|
| Another row in the file | That row's `id` column | The import's own map from old number to new |
| Reference data (category, fund, revenue source, account) | Its slug or code | Slug or code in the target. Matched rows take the file's values, missing ones are made, extra ones in the target are left. |
| An event | `event_id`, with the name and start date in `events.csv` | The same id, **and** the same name and date. See below. |
| A client | `client_id`, with the name in `clients.csv` | Same id and same name |
| A user | Username | Username. See below. |
| A file | Path under `files/` | Copied into the private storage, checked against its SHA-256 |
| The record an override or a version is about | File name plus row `id` | The map |

**Events.** A wrong event link is the worst quiet mistake this feature could make, because the figures would still add up. So an id alone is never trusted. The target's event with that id must have the same name and start date. If it does not, the import looks for the production id in an `import_real_events` marker, then for exactly one event with that name and date. Anything still unmatched stops the import and is listed. `events.csv` has an empty `target_id` column: a person fills it in for the listed rows and runs it again. That is the deliberate way through.

**Users.** Matched by username. A username the target does not have stops the import, with two ways through on the page: credit those rows to one named account, or leave them with no user (every user link in finance may be empty). Nothing but the username is exported.

**Files.** Receipts are private. The books file is as private as the books, and the README says so in its first line. The export can leave files out (`manifest.json` then says so, and the import warns that receipts will be missing).

## Staying readable as the code changes

A `dumpdata` file stops loading once the models change. The books format keeps loading:

1. **Columns are found by header name.** Order does not matter.
2. **A new field needs no format change to stay compatible.** It gets a column. An older file without that column loads with the field's default.
3. **A removed field** stays in the format as a retired column, so an old file that has it is read without complaint and the value dropped.
4. **A renamed field or model** changes the mapping in `format.py`. The file does not change.
5. **A change of meaning** (a field split in two, a code reworded, amounts changing sign) raises the format version and adds one upgrade function in `finance/books/upgrades.py`, which turns version N rows into version N+1 rows before anything is loaded. An old file runs through every step in turn, the way a database runs migrations.
6. **A file from newer code is refused**, saying which version it needs.
7. **A column the code does not know** is reported and ignored.

Tests that hold this in place:

- **Nothing forgotten:** every field of every finance model is either a column or on a short list of fields left out on purpose, each with its reason. Adding a field without deciding fails the suite.
- **Round trip:** export, import into an empty database, export again. The two files must be the same, byte for byte, and every report's figures must be the same.
- **Old files load forever:** a small books file of invented data is kept in `finance/tests/books/v1/`, and a new one is added whenever the version goes up. Each must import on current code. This test is the promise.
- **Odd data:** the round trip also runs on `test_odd_data.py`'s rows, since overridden data is real data.
- **MySQL:** the import runs against MariaDB through the existing check tooling, not only SQLite.

`finance/CLAUDE.md` gets one rule: a change to a finance model updates the books format in the same change, and a change of meaning adds an upgrade step and a kept test file.

## Import

Three steps on the admin page, and the first two write nothing.

1. **Upload.** The file is checked: it is a books file, the version is one this code reads, every CSV matches its checksum. A CSV that was changed after export (opened and saved in Excel, or edited on purpose) is named. That is a warning, not a refusal, because editing a CSV by hand is a fair way to fix an odd case.
2. **Check.** A full dry run inside a transaction that is rolled back. The page shows what would happen: rows per file, rows renumbered, every unmatched event, client or user, every bill difference, every figure in `totals.csv` against what the import would produce. Problems that stop the import are first.
3. **Import.** Offered only when the check has nothing that stops it. Runs the same code, for real.

Rows are written without running the forms' checks. A row that was saved past a check on the laptop must load, and its override comes with it. The fixed rules are checked afterwards and reported: entries add up to their Workday line, and no refund is bigger than what it refunds.

Other details the build has to get right:

- `created_on`, `imported_on` and the like keep their original values (`auto_now_add` would replace them, so they are set after the insert).
- Workday line fingerprints are worked out again by current code and compared with the file's. A difference is reported, because it means re-uploading a Workday export would no longer skip those lines.
- The project tree (`ProjectTag`, MPTT) is rebuilt after loading.
- Check in Phase 1 whether `FiscalYearClose.snapshot` or any other JSON column holds row numbers. If one does, it needs the same renumbering.

### Checking the result

`totals.csv` is written at export and compared at import:

- Count and sum per file (entries, Workday lines, bills, encumbrances and so on).
- The sum of entries per fund, per funding request line, and per fiscal year.
- Each figure on the Balances page, as lnldb showed it at export.

The counts and sums must match exactly, or the import rolls back. The Balances figures are compared and any difference listed with its cause where one can be named (for example an event paid in production but not on the laptop). They are computed figures and depend on events, so they are a report and not a gate.

## Bills and billing work

Superseded on 2026-12-16 by the one-time cut-over (see "Decided 2026-12-16" below); kept as the record of what was first planned.

Billing is the difficult part of the move, because of where the data is: production has real bills, the laptop has a copy of them from the day the database was copied, and both sides may have changed since.

- **Matching.** A bill in the file is the target's bill when the event, the bill date and the amount are the same. Multi-bills match on client, date, amount and the same set of events.
- **Matched, and the same:** nothing to do.
- **Matched, and the file knows more** (a payment date, an ISD, a sent date where the target has none): the file's value is taken, and listed.
- **Matched, and both sides have a value that differs:** a decision. The check page lists each one with a choice: keep the target's, or take the file's. Nothing is picked for you, and the import waits.
- **Only in the file:** created.
- **Only in the target:** left alone, and listed.
- **An event that would end up with two bills it did not have before** (one made on each side): a decision, because a second bill means a correction in finance. Keep one or both.
- **No bill needed** follows the same rules, one per event.
- **Event fields.** `event_billing.csv` holds, for each event billing touched: closed (with who and when), worktag, fund, the Workday form comments, "entered into Workday" and "LNL's own event". Differences are listed. Closing goes through `events.workflow.move`, as everywhere. An event that production has moved further than the file is left alone and listed.
- **Frozen prices.** `event_frozen_prices.csv` holds each billed event's frozen figures by line (service, extra, fee, discount). They are put on the matching lines in the target. If the event's lines changed in production after the copy, the event is listed, and its bill stands as the record of what was charged.

The exact list of event fields comes from `events-overhaul-dependencies.md` ("Fields finance writes to events") and is checked against the code when that phase is built.

**The move is far safer with a clean cut-over**, and this matters more than any matching rule: on the day, billing stops in production, the Treasurer stops working on the laptop, the file is exported, checked and imported, and work carries on in production only. The shorter the time both sides were changing, the fewer decisions the check page asks for.

## History

- `history.csv` has one row per stored version: when, who (username), the revision's comment, which record (file name and row `id`), how it read, and the stored JSON as it is.
- On import each version is attached to its record's new number. Row numbers inside the stored JSON are renumbered where the field still exists on the model. A version that cannot be rewritten is kept as it is. History pages already cope with versions that no longer fit (`RevertError`).
- Only finance's own records carry history. An event's history stays with its database, and the import's changes to an event are a new revision on it.
- **The import is a revision.** Everything it writes is saved in one revision with the comment "Imported from lnl-books-2026-12-11.zip", by whoever ran it, so every row's history page shows the day it arrived.
- **Every export and import is logged** in a new model, `BooksTransfer`: direction, who, when, the file's name and SHA-256, the format version, row counts, and for an import the check report and the decisions made. Read-only in the admin. The file itself is not kept on the server. An export changes no row, so it shows in this log, and not on each row's history page.

## The admin page

- The log's list page in the Django admin (Finance, "Books transfers") has two buttons, **Export the books** and **Import a books file**, added with `get_urls` on its `ModelAdmin`. The pages extend the admin's own base template. No Django admin template is copied.
- New permission `finance.transfer_books`. Export needs it. Import needs it and superuser, since an import can rewrite event billing fields.
- The Officer group holds the permission (decided 2026-12-16, below), so the Treasurer can take their own copy at any time. A first draft made a `Treasurer` group for it alone; the site has no role-specific groups, so it was dropped.
- The upload page states the server's size limit. A file over it is refused before upload with the command to run in its place.
- Export options: with or without files, with or without history.
- An uploaded file waits in private storage between the check and the import, and is deleted after the import or after a day.

## Decided 2026-12-16 (maintainer): a one-time move, then removed

Only the one move off the laptop is needed, not a lasting way in and out, so the rest of the plan is cut down:

- **Phases 1 to 3 stay as built** and do the move: they already carry the ledger, funding requests, purchase orders, encumbrances and history, rehearsed on the real books.
- **Phase 4 shrinks to a cut-over**: an option on `finance_books import` (`--take-billing`, say) that writes the laptop's bills, multi-bills and their charges, emails and kept invoices, No bill needed, what billing wrote on events (status through `events.workflow.move`, worktag, fund, Workday form, *entered into Workday*) and frozen prices over production's, with the bills' history. The ids match, since the laptop is a copy of production. No matching engine and no decisions page: billing is frozen in production on the day (nobody uses it over break), so the laptop is right.
- **Phase 5 stays**: rehearse on a MariaDB copy of production, then the move as written below.
- **After the deploy, all of it is removed**: `finance/books/`, the admin pages, the command, the tests and kept file, the `.gitattributes` line, the doc sections and the `finance/CLAUDE.md` rule, and `BooksTransfer` with its permission by a new migration (0016 and 0017 are pushed, so they stay). Listed in `deploy.md`, After the deploy.
- What this replaces elsewhere in this plan ("Bills and billing work" above, the decisions page in Phase 4 and step 4 of the move below, portability, kept files forever) no longer applies.

## Phases

One at a time, each stopping for review.

1. **Format and export.** `finance/books/` (`format.py`, `export.py`), every CSV, files, `totals.csv`, manifest and README. `BooksTransfer` and the permission (one migration). The admin Export page and the command. The nothing-forgotten test. Reference and help docs.
2. **Import the ledger.** Upload, check and import for reference data, funding requests and budgets, the ledger, overrides and files, into empty books. Events, clients and users matched as above. Totals check, Replace the books, round-trip tests, the first kept test file, MySQL.
3. **History.** `history.csv` out and in, the import revision, and the log on the admin page.
4. **Bills and billing work.** Cut down on 2026-12-16 to the cut-over (`--take-billing`): the file's bills, multi-bills, No bill needed, emails and kept invoices, event billing fields and frozen prices written over production's, with no matching or decisions page. Read `events-overhaul-dependencies.md` first. Not used in the move (2026-12-17: production's bills are kept); deleted on 2026-12-28.
5. **Rehearse, then move.** Import the Treasurer's real file into a copy of production on MariaDB. Fix what it finds. Write the cut-over steps into `docs/develop/deploy.rst`. Remove `tools/devdata/move_finance_work.py` and `clear_finance.py`, which this replaces.

### The move, as it will be written up in Phase 5

1. Deploy to production and migrate.
2. The Treasurer stops work on the laptop and sends its database file.
3. ~~Migrate a copy of it and export from the copy.~~ Done 2026-12-28: the Treasurer stopped work until the deploy, so a copy of the final laptop database was migrated and exported at `bac0bb32`, before the migrations were collapsed (`dev-data.md`), whose migration names the laptop's database would no longer match. The file is with the maintainer. Its format version tells the import how to read it, and a finance model changed since is met by an upgrade.
4. In production, `manage.py finance_books check FILE`, which changes nothing, then `manage.py finance_books import FILE --as <username>`. The import leaves the file's billing out, so production's bills stay.
5. Compare Balances with the Treasurer. A bill the laptop has as paid and production doesn't is marked in production if it really was paid (the 2026-12-16 rehearsal found one).
6. Keep the books file and the laptop's database somewhere safe. From here the books live in production.

## Not in this plan

- Merging into books that already exist.
- Exporting part of the books (one fiscal year, one fund). The reports' CSV downloads already cover reading the figures.
- The events app's own data. Events are named in the file so links can be checked, and that is all.
- A schedule that exports by itself. Worth having later as a backup, and easy once Phase 1 exists.

## Open for review

- **Decided 2026-12-16 (maintainer): `transfer_books` goes on Officer, with no `Treasurer` group.** The site has no role-specific groups. Import still needs superuser too. Built that way in Phase 1.
- **This is how the books come off the Treasurer's laptop** before the deploy (`deploy.md`). The laptop runs an old commit of `claudes-plan`; the export is run on a migrated copy of its database, so the laptop needs no new code ("What the Treasurer's database showed").

## What the Treasurer's database showed (2026-12-16)

A copy of the laptop's database, at commit `079f7100` (2026-12-10), was looked at; the file itself stays out of the repository (`runtime/` is ignored).

- **It migrates to the current branch cleanly**, in under a minute: everything up to finance 0011 was applied (the eighteen finance migrations from before the squash are counted as the squash), and the rest ran without a problem.
- **It is a copy of production, as decided.** Every event on it has the same id, name and start as in the development copy of production, which only has a few newer events. Bills line up by id, all but one with the same figures.
- **No files.** No receipt on any line or encumbrance, and no kept invoices, so the first move needs no `files/` folder (the format still has it).
- **No year closes**, so `FiscalYearClose.snapshot` holds no row numbers to renumber yet. The purchase order lines' JSON holds Workday's own invoice numbers and worktags, not lnldb row numbers.
- A few thousand finance rows in all, most of them Workday lines and entries.

What this changes:

- **The laptop never needs new code.** The export can be run here, on a copy of the laptop's database migrated to the release, which is step 1 of the move anyway. On the day, the Treasurer stops work and sends the database file, as they did now; the webmaster migrates a copy, exports, and imports in production. "The laptop moves to a commit that has the export first" (above, and `deploy.md`) is no longer needed.
- The rehearsal in Phase 5 can start from this copy.

## Progress

- 2026-12-11: plan written. Nothing built.
- 2026-12-11: the four open questions answered by the maintainer and moved into Decisions.
- 2026-12-16: the Treasurer's database looked at, on a copy ("What the Treasurer's database showed"). Phase 1 is next.
- 2026-12-16: **Phase 1 built.** `finance/books/format.py` (every sheet, its columns and their fields, `LEFT_OUT`, `encode` and `decode`), `finance/books/export.py`, the `BooksTransfer` log with `transfer_books` (`finance.0016`, and `0017` giving it to Officer, split so MySQL can undo the table on its own; checked forward and back on SQLite, a copy and MariaDB 10.5), the admin's *Books transfers* list with *Export the books*, `manage.py finance_books export`, tests (`test_books_export.py`: nothing forgotten, links, totals, receipts, same books same CSVs, the permission), and the docs (reference "The books file", the Treasurer's settings help, `finance/CLAUDE.md`). On a migrated copy of the Treasurer's database it takes about a second. Decided while building, for review:
  - **Lists of links are files of their own** (`multibill_events.csv`, `bill_email_people.csv`, `bill_email_clients.csv` and the multi-bill emails' two), not lists inside a cell, so each is a plain table.
  - **Reference data has no `id` column**: it is linked to and matched by its slug or code (a service color by its category's name, a column alias by the alias), as the link table says.
  - **`event_billing.csv` has every event the books mention**, not only those billing changed, with its status and the last close's when and who from the status log, which replaced the old `closed` fields. **`event_frozen_prices.csv`** has one row per frozen line: kind, line id, name, quantity for an extra, and the frozen price or percentage.
  - **`totals.csv` takes this fiscal year's Balances**, as `balances.snapshot` reduces them (cash, unfiled and each fund, per account). If Balances cannot be worked out the export still runs, and the file says so.
  - **History is left for Phase 3**, as planned; the export option for it comes then.
  - The README and the manifest list any stored file that was named but not found, and the export goes on.
- 2026-12-16: **Phase 2 built.** `finance/books/load.py` (read and check the file, match, load, check the figures, all in one transaction; `check` rolls back), `finance/books/upgrades.py` (no steps yet), the admin's *Import a books file* (upload, check page with the choices, import; superuser with `transfer_books`), `manage.py finance_books check` and `import`, the kept file `finance/tests/books/v1/` (invented data; `.gitattributes` keeps its bytes), tests (`test_books_import.py`: round trip byte for byte, empty books and replacing, every way of matching and its way through, a newer or broken file, changed and unknown columns, figures that roll back, renumbering, refund order, the admin and the command, the kept file), also run on MariaDB 10.5. Rehearsed on the real books: the Treasurer's export, checked and imported into a copy of the development database (replacing its books) in under a second, and exported again: every ledger file came back byte for byte the same; only bills, what billing wrote on events and the Balances totals differed, from the one bill the laptop marked paid that the copy has not (Phase 4). Decided while building, for review:
  - **A multi-bill an entry links to must already be the target's** (same id, name, date and amount) until Phase 4 imports bills. One entry on the real books links to one, and it matched.
  - **The figures are counted over the rows the import wrote**, not whole tables, since the target may keep rows of its own (overrides on its bills).
  - **Projects are matched by name under the same parent**, like reference data, since they are not part of "empty books".
  - **Suggestion rules are matched on what they match and suggest**; they have no slug.
  - **A check honors *Replace the books* without the typed words**, since it writes nothing; only the import asks for them.
  - **The upload page cannot state the web server's size limit**: Django sets none and the server's own is not recorded in the repository. It says what to do when an upload is refused (the command). Record the limit in `docs/develop/deploy.rst` when the development server is set up (`deploy.md`, Stage 2).
  - **A receipt the file left out** leaves its row with none, listed, unless the target already has that file and is not being replaced.
  - **Replacing deletes refunds before what they refund**: blanking `refund_of` first breaks the database's own check that a positive entry with a spend category is a refund.
- 2026-12-16: **Phase 3 built.** The export writes `revisions.csv` and `history.csv` (every stored version of a finance record and the revisions they belong to, the stored row as it is), unless left out (*Put in each record's history* on the page, `--without-history`); the import attaches each loaded record's versions to its id here, points the row numbers inside each stored row at the rows here, and saves everything it wrote as one revision, "Imported from <file>", by whoever ran it. Rehearsed on the real books into a copy of the development database: every past version of the entries, purchase orders and encumbrances came across readable, with the import's revision on top, as the entry page's audit trail shows; the 2,835 versions of bills wait for Phase 4. Tests: history out and in, left out, the import's revision, and a stored row's links pointed here when the numbers differ. Decided while building, for review:
  - **Two files, not one**: `revisions.csv` holds each revision once (when, who, comment) and `history.csv` a row per version pointing at it, so a change that touched several records stays one change.
  - **Old numbers travel for the history's sake**: reference data and `people.csv` gain an `id` column, their number in the lnldb that exported them, since a stored row links by number and links in the file go by slug and username. A file without them loads; its history keeps those links as they were.
  - **The export log records whether the history was in** (in its report), rather than a new field and a migration.
  - **Replacing the books deletes their history** along with them: the imported rows take the same ids and would otherwise show the old rows' history as their own.
  - **History is counted, not checked against totals**: a version kept as it was is a note, not a stop, as the plan says.
  - With the admin's request-wide revision (`RevisionMiddleware`), the import's revision merges into the request's, with the import's comment; from the command line it is its own. Either way it is one revision.
- 2026-12-16: **Phase 4 built: the cut-over.** `Options.take_billing`, *Take the file's billing* on the check page and `--take-billing` on `finance_books import` write the file's bills, multi-bills, their charges and emails (with their people, clients and kept invoices), No bill needed, what billing wrote on events, status by `events.workflow.move` (quiet) and frozen prices over the target's, with their history, before the ledger. Tests (`TakeBillingTests`): billing written over (a bill paid, an event closed with the file's date and person, Workday fields, a frozen fee, No bill needed, a dropped charge removed), production's own bill kept and warned of, history not doubled, a bill for another event stopping it, nothing taken without the option, the command; also run on MariaDB 10.5. Rehearsed on the real books: the Treasurer's export imported into a copy of the development database with `--replace --take-billing` in about four seconds; the one bill the laptop paid came across, and no Balances difference was left. Exported again, every file came back the same except two columns filled by migrations rather than by people: `closed_on` (the status record a migration gave events closed before status records existed) and `prices_frozen_on` (frozen by a migration), each dated when that copy was migrated. Decided while building, for review:
  - **A row only in production is kept** and listed (a bill or multi-bill made since the copy), not deleted: with billing stopped there should be none, and a bill is never deleted without saying so. A charge on a multi-bill the file has is the exception: the file's set of charges is the multi-bill's.
  - **Status moves only between reviewed and closed**, the two moves billing makes; any other difference is listed, since the events app owns it.
  - **History of a taken record is the file's**: what production had of it is deleted first, since the laptop's history began as a copy of production's and would otherwise show twice. 2,778 old versions of bills were saved when bills were the events app's; they are kept as they were, as the history page reads them now.
  - Not tested by a test: reopening (the same code path as closing, one line of the map), and a kept multi-bill invoice (the same file code as receipts).
- 2026-12-17: settled with the Treasurer and Dillan: production keeps its bills and the laptop brings only its books, so the move imports without `--take-billing` ("The move" rewritten for that). One move after the deploy, then all of it removed.
- 2026-12-28: **The cut-over deleted**, as the maintainer decided in the readability review: `Options.take_billing`, the check page's *Take the file's billing*, `--take-billing` on `finance_books`, and `Loader.take_billing` with what only it used (`TAKEN`, `TAKEN_LINKS`, `upsert`, `take_no_bill_needed`, `take_event_billing`, `set_billing_fields`, `close_or_reopen`, `take_frozen_prices`). An import without it is unchanged: billing sheets are read and left out, entries' multi-bills must already be here, and the report says billing was left out. `TakeBillingTests` became `BillingLeftAloneTests` with only its test of that; the other take-billing tests went.
