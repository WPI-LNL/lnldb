# Finance branch: what it changes outside finance, and what it needs from events

Written 2026-12-08 against the `finance` branch, for the events-model rewrite planned on `events-overhaul`. Since then the Bootstrap 5 port and the UI overhaul landed on top: menus now come from `data/navigation.py` (not `admin.nav.html`), and the event lists became one list at `/db/events/`. File counts and line numbers here are from that date; re-check the relations and field lists against the code before relying on them.

Rewriting the events model is workable if event IDs and a handful of field and relation names survive. Finance holds real money records (bills, ledger entries) that point at events by ID, and it reads nearly 30 event fields and relations.

- **Outside finance**, the branch touches 44 files. Most of it moves billing out of the events app into finance, without moving any table. The rest is wiring, help docs and three small fixes (calendar time zone, escaped flash messages, welcome email).
- **Inside finance**, eight relations point at `BaseEvent`, `Organization` and `Category`. Finance also keeps its own copy of the events pricing rules to split multi-bills fast.
- **Biggest risks for a rewrite**: new event IDs (five tables to remap, one PROTECT relation), and moving the Workday fields, which would give wrong figures without any error.

## Changes outside the finance app

The finance branch changes 44 files outside `finance/` compared with `master` (74 commits). The biggest change is that billing moved out of the events app: the four bill models, their forms, views, URLs, lists and calendars left `events/` and now live in `finance/`. Their database tables did not move or change. Everything else outside finance is wiring (settings, URLs, menu, permissions), help docs, or small fixes.

### Events app

| File | What changed |
| --- | --- |
| `events/models.py` | Removed `Billing`, `MultiBilling`, `BillingEmail` and `MultiBillingEmail` (72 lines). They are now in `finance/models.py`, with the same `events_*` table names. |
| `events/migrations/0019_move_bills_to_finance.py` | New. State-only (`SeparateDatabaseAndState`): tells Django the four models now belong to finance. No table is created, dropped or renamed. Finance's `0003_bills_from_events` picks them up. |
| `events/forms.py` | Removed the bill, multi-bill and bill email forms (about 290 lines). They were rewritten in `finance/billing_forms.py`. |
| `events/views/flow.py` | Removed the bill and multi-bill create, update, delete, pay and email views, and `mark_entered_into_workday`. `viewevent` now adds finance figures to the context for users with `finance.view_subledger`. `WorkdayEntry` (the client's worktag form) now keeps the client's fund and worktag on file current, and emails the Treasurer a "Worktag Received" message, or an exact old→new list when the client edits. |
| `events/views/list.py` | Removed the Unbilled, Unbilled (bulk), Paid, Unpaid, Awaiting Workday, Entered into Workday and Multi-bills lists and their calendars. |
| `events/urls/events.py` | Old billing list URLs now redirect to the matching tab of the finance Billing page. `/db/events/multibills/` redirects to finance. Bill create/edit/pay/email/delete URLs removed. The event invoice PDF (`events:bills:pdf`) stays here. |
| `events/cal.py`, `events/urls/cal.py` | Removed the four billing calendar JSON feeds. Calendar times are now sent as naive local ISO strings instead of timestamps with a hard-coded −5 hour shift (fixes the daylight-saving offset). |
| `events/admin.py` | The billing inline points at `finance.models.Billing`. |
| `events/tests/test_event_view.py` | Removed the tests for the views that moved (about 700 lines); finance has its own. |

### Templates

| File | What changed |
| --- | --- |
| `site_tmpl/uglydetail.html` (event detail page) | Bill buttons point at finance URLs. "Mark Paid" opens a form instead of posting at once. A "next step" line from the Billing page sits at the top of the Billing tab. No Create Bill on an event already on a multi-bill. New **Finance** panel (billed, received, direct costs, margin, rentals, linked entries) for subledger readers. |
| `site_tmpl/events.html` (event lists) | Billing filters link to finance Billing tabs. Removed the "Mark entered into Workday" action and the workday, fund, memo and bill-PDF columns. |
| `site_tmpl/events_cal.html` | Removed the Unbilled, Billed/Unpaid and Paid calendar buttons. |
| `site_tmpl/admin.nav.html` | Billing items left the Events menu; a new **Finance** menu holds Dashboard, Ledger, Queue, Events, Billing, Balances, Projects, SGA Funding, Reports and two shortcuts. |
| `site_tmpl/base.html` | Flash messages are now escaped (`{{ message }}` instead of `{{ message\|safe }}`). Any message that relies on HTML must use `format_html`. |
| `site_tmpl/multibillings.html`, `pdf_templates/bill-multi.html` | Deleted; finance has its own pages and invoice. |
| `pdf_templates/bill-itemized-2025.html`, new `invoice-2025-style.html` | The 2025 invoice's styles were pulled into a shared include so the multi-bill invoice matches it. |
| `emails/email_welcome.*` | Unrelated: GBM room AK 233 → AK 219, Exec 5pm → 5:30pm, new contact line. |

### Other apps and project files

| File | What changed |
| --- | --- |
| `pdfs/views.py`, `pdfs/tests/test_views.py` | Removed the multi-bill PDF views. The WeasyPrint call was pulled into `write_weasyprint_pdf()` so finance can reuse it. |
| `spotify/views.py` | The "account in use" warning uses `format_html`, because of the escaping change in `base.html`. |
| `lnldb/settings.py` | `finance` added to `INSTALLED_APPS`. `DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000` (large budget forms). Two new autocomplete channels: `Events` and `ProjectTags`. |
| `lnldb/urls.py` | `/db/finance/` mounted. |
| `fixtures/groups.json` | Nine finance permissions added to the group fixture. |
| `requirements.txt` | `openpyxl` 3.1.5 and `et-xmlfile` 2.0.0 (reading Workday .xlsx exports). |
| `docs/` | Eleven new Treasurer help pages under `docs/help/finance/`, a developer reference (`docs/reference/finance.rst`), and updates to the client "pay a bill" and "create a bill" pages. |

The `static/` changes (`finance.css` and ten JS files) are all new files used only by finance pages.

## What finance depends on in the events app

Finance depends on events in four ways: database relations that point at events tables, event fields it reads, a copy of the events pricing rules, and a few fields it writes back. The relations and the pricing copy are the parts a rewrite would hit hardest.

### Database relations to events

Eight relations in `finance/models.py` point into the events app. Five of them sit on existing `events_*` tables holding real billing history since before finance existed.

| Finance model | Field | Points at | On delete | Notes |
| --- | --- | --- | --- | --- |
| `Billing` (table `events_billing`) | `event` | `events.BaseEvent` | CASCADE | `related_name="billings"`. Every single-event bill ever sent. |
| `MultiBilling` (table `events_multibilling`) | `events` (M2M, table `events_multibilling_events`) | `events.BaseEvent` | — | `related_name="multibillings"`. Excluded from reversion history because the polymorphic manager cannot read an event back by key alone. |
| `MultiBilling` | `org` | `events.Organization` | PROTECT | "Bill to". |
| `BillingEmail`, `MultiBillingEmail` | `email_to_orgs` (M2M) | `events.Organization` | — | Record of every bill email. |
| `ParsedTransaction` (ledger entry) | `linked_event` | `events.BaseEvent` | **PROTECT** | `related_name="subledger_entries"`. Ties Workday money to a show. An event with a ledger entry cannot be deleted. |
| `NoBillNeeded` | `event` (one-to-one) | `events.BaseEvent` | CASCADE | `related_name="no_bill_needed"`. |
| `ServiceColor` | `category` (one-to-one) | `events.Category` | CASCADE | Chart colour per service category. |

Finance migrations also depend on events migrations: `finance 0001` on `events 0017`, and `finance 0003` and the squashed `0004` on `events 0019`. Finance `0003` relabels the bill models' content types from `events` to `finance`.

### Reverse names finance relies on

Finance code (and the event page template) reads these from an event, so a new event model must still provide them or every caller changes: `event.billings`, `event.multibillings`, `event.subledger_entries`, `event.no_bill_needed`, `organization.multibillings`. They are used in about 70 places, including prefetches such as `prefetch_related('billings', 'multibillings__events', 'no_bill_needed')`.

### Event fields and behaviour finance reads

| What finance reads | Where it is defined today | What finance uses it for |
| --- | --- | --- |
| `reviewed`, `reviewed_on`, `closed` | `BaseEvent` | Which events appear on the Billing page (reviewed and not closed); "ready since" dates. |
| `sensitive`, `test_event` | `BaseEvent` | Hiding events from users without `view_hidden_event` / `view_test_event`. |
| `datetime_start`, `datetime_end`, `event_name`, `contact` | `BaseEvent` | Sorting, fiscal year, display, bill emails. |
| `billing_org`, `org` (M2M) | `BaseEvent` | `client_of()`: who an event is billed to (billing org, else first client). |
| `workday_fund`, `worktag`, `workday_form_comments`, `entered_into_workday` | `Event2019` only | Billing stage (a worktag means the client has replied), Workday matching, client type (student org vs department). |
| `organization.workday_fund`, `organization.worktag` | `Organization` | Client type when the event has no fund; pre-filling the client's worktag form. |
| `billed_in_bulk` | `BaseEvent` | Which events are offered for a multi-bill. |
| `is_sga_funded` | `Event2019` | Billing rules and SGA-funded revenue split. |
| `pricelist`, `uses_new_discounts`, `serviceinstance_set`, `extrainstance_set`, `applied_discounts`, `applied_fees`, `rentals`, `arbitraryfees` | `Event2019` | Pricing each event in memory (next section). |
| `lighting`, `sound`, `projection`, `otherservices` | legacy `Event` | Pricing 2012-era events; Projection vs Event Production split. |
| `ServicePrice`, `ExtraPrice`, `DiscountPrice`, `FeePrice`, `Pricelist.rental_fee_percentage` | events price tables | Loaded once into `PriceBook`. |
| `Category` names (`Projection`, `Lighting`, `Sound`, `Misc`) | `events.Category` | Splitting money between Projection and Event Production; dashboard charts. |
| Polymorphic subclasses `Event` / `Event2019` | `django-polymorphic` | Finance re-fetches events through `BaseEvent.objects` so Event2019-only fields are visible, and uses `isinstance` checks and `Event___projection` lookups. |
| Reversion history comments `"Entered Workday billing info"` and `"Marked entered into Workday"` | event history (`django-reversion`) | Dating when an old bill reached Create ISD or Waiting on approval. |

### A copy of the events pricing rules

`finance/activity.py` (`event_price`, `_lines_2019`, `_lines_legacy`) reproduces `Event2019.cost_total` and `Event.cost_total` in memory, quirks included: the old Lighting+Sound discount, the new per-pricelist discounts and fees, rentals and the rental fee, one-off charges, and the SGA-funded rule. It exists for speed: pricing through the model costs a query per service, and a page that shares out multi-bills prices hundreds of events. `finance/tests/test_activity.py` checks the copy against the model.

Finance needs these prices to split every multi-bill, and each payment for one, between its events by price. That split feeds event P&L, revenue by client, Balances and "encumbrance for revenue". If the events pricing changes and the copy does not, those figures drift silently; the test is the only guard.

### Fields finance writes to events

- **Close**: the Billing page's Close sets `closed`, `closed_by`, `closed_on` and saves each event through the polymorphic manager (`finance/billing.py`, `close_item`).
- **ISD recorded**: sets `entered_into_workday` on the event (`finance/billing_forms.py`).
- **Client worktag form** (`events/views/flow.py`, `WorkdayEntry`): now calls `finance.models.changes_client_type` before copying the fund and worktag onto the client.
- **Event page**: `viewevent` calls `finance.calculators.event_financials` and `event_entries`, and `uglydetail.html` loads `finance_extras` for the next-step line. This is the only place events imports finance; it does so inside the function to avoid a circular import.

### Tests

21 of finance's 43 test files build events (`Event2019`, `BaseEvent`, organizations, services, price lists). A changed events model means updating those fixtures too.

## What a rewrite of the events model would mean

A rewrite that keeps event primary keys and the reverse names above costs finance little. A rewrite that gives events new IDs, new tables, or drops the Event/Event2019 split needs a data migration across five finance tables and changes in about a dozen finance modules.

### What breaks, by kind of change

| Change to events | Effect on finance | How loud |
| --- | --- | --- |
| New table or new primary keys for events | `events_billing.event_id`, `events_multibilling_events`, `ParsedTransaction.linked_event`, `NoBillNeeded.event` all point at old IDs and must be remapped in the same migration. `linked_event` is PROTECT, so deleting old event rows fails while any ledger entry points at them. | Loud: migration errors |
| Renaming or removing `billings`, `multibillings`, `subledger_entries`, `no_bill_needed` | Every prefetch and attribute read using them fails. | Loud: errors on Billing, Balances, P&L, event page |
| Moving `workday_fund` / `worktag` / `entered_into_workday` off the event, or renaming them | Finance reads them with `getattr(..., None)`. Events would quietly count as "not classified" clients and sit at the wrong billing stage. | **Silent**: wrong figures, no error |
| Changing pricing (`cost_total`, discounts, fees, rentals, SGA rule) | Multi-bill splits and every per-event revenue figure drift from the events app's own price. `test_activity` fails if run. | Silent in production; caught only by tests |
| Dropping `django-polymorphic` or merging `Event` into `Event2019` | Finance's re-fetch through `BaseEvent.objects`, `isinstance` checks, `Event___projection` lookups and the legacy pricing path need rewriting. Could simplify finance. | Loud |
| Renaming `reviewed`, `closed`, `billing_org`, `billed_in_bulk`, `sensitive`, `test_event` | Billing page filters and client lookup fail. | Loud |
| Renaming the event models | Old events' reversion history is keyed by content type; finance dates some old bills from that history and falls back to the bill date. | Quiet, minor |
| Squashing or removing events migrations 0017 or 0019 | Finance migrations 0001, 0003 and 0004 depend on them by name. | Loud: migration graph errors |
| Changing service category names (`Projection`, `Lighting`, `Sound`, `Misc`) | Projection vs Event Production split and the legacy pricing path match on these names. | Silent |

### What is already easier

The bill models no longer live in `events/models.py`, so an events rewrite does not have to carry them. Their tables keep their `events_*` names but belong to finance: a rewrite should leave those four tables (and `events_multibilling_events`) alone.

### Checklist for doing it safely

- [ ] Keep `BaseEvent` primary keys, or write one migration that remaps all five finance relations before old rows go.
- [ ] Keep the reverse names `billings`, `multibillings`, `subledger_entries`, `no_bill_needed`, or rename them in finance in the same change.
- [ ] Keep the Workday fields (`workday_fund`, `worktag`, `workday_form_comments`, `entered_into_workday`) reachable from the event under the same names, or update finance's `client_type_for`, `event_item` and the bill forms.
- [ ] Port any pricing change to `finance/activity.py` and run `finance/tests/test_activity.py`.
- [ ] Add new events migrations after 0019; do not squash past it without updating finance's dependencies.
- [ ] Run the finance suite (about 97 seconds with `--parallel 16`); 21 test files build events.
- [ ] Rehearse on a copy of production data: ledger entries and bills are real money records and cannot be recreated.

Open question: whether the events rewrite lands before or after the finance branch merges. After is simpler, because the rewrite can then update finance in the same pull request.
