# What finance needs from the events app

First written 2026-12-08 against the `finance` branch, which has since merged; trimmed and re-checked against `claudes-plan` on 2026-12-10 for the events overhaul (`events-overhaul.md`). The earlier half of this document, a list of what that branch changed outside finance, was dropped as history. Line counts here are approximate; re-check the relations and field lists against the code before relying on them.

Rewriting the events model is workable if event IDs and a handful of field and relation names survive. Finance holds real money records (bills, ledger entries) that point at events by ID, and it reads nearly 30 event fields and relations.

- **Inside finance**, eight relations point at `BaseEvent`, `Organization` and `Category`. Finance also keeps its own copy of the events pricing rules to split multi-bills fast.
- **Biggest risks for a rewrite**: new event IDs (five tables to remap, one PROTECT relation), and moving the Workday fields, which would give wrong figures without any error.

## What finance depends on in the events app

Finance depends on events in four ways: database relations that point at events tables, event fields it reads, a copy of the events pricing rules, and a few fields it writes back. The relations and the pricing copy are the parts a rewrite would hit hardest.

### Database relations to events

Eight relations in `finance/models/` (`bills.py`, `ledger.py` and `vocabularies.py`) point into the events app. Five of them sit on existing `events_*` tables holding real billing history since before finance existed.

| Finance model | Field | Points at | On delete | Notes |
| --- | --- | --- | --- | --- |
| `Billing` (table `events_billing`) | `event` | `events.BaseEvent` | CASCADE | `related_name="billings"`. Every single-event bill ever sent. |
| `MultiBilling` (table `events_multibilling`) | `events` (M2M, table `events_multibilling_events`) | `events.BaseEvent` | — | `related_name="multibillings"`. Excluded from reversion history because the polymorphic manager cannot read an event back by key alone. |
| `MultiBilling` | `org` | `events.Organization` | PROTECT | "Bill to". |
| `BillingEmail`, `MultiBillingEmail` | `email_to_orgs` (M2M) | `events.Organization` | — | Record of every bill email. |
| `ParsedTransaction` (ledger entry) | `linked_event` | `events.BaseEvent` | **PROTECT** | `related_name="subledger_entries"`. Ties Workday money to a show. An event with a ledger entry cannot be deleted. |
| `NoBillNeeded` | `event` (one-to-one) | `events.BaseEvent` | CASCADE | `related_name="no_bill_needed"`. |
| `ServiceColor` | `category` (one-to-one) | `events.Category` | CASCADE | Chart color per service category. |

Finance migrations also depend on events migrations: `finance 0001` and `finance 0002` on `events 0017`, and `finance 0003` and the squashed `0004` on `events 0019`. Finance `0003` relabels the bill models' content types from `events` to `finance`.

### Reverse names finance relies on

Finance code (and the event page template) reads these from an event, so a new event model must still provide them or every caller changes: `event.billings`, `event.multibillings`, `event.subledger_entries`, `event.no_bill_needed`, `organization.multibillings`. They are used in about 70 places, including prefetches such as `prefetch_related('billings', 'multibillings__events', 'no_bill_needed')`.

### Event fields and behavior finance reads

| What finance reads | Where it is defined today | What finance uses it for |
| --- | --- | --- |
| `state`, and the status log for the day it was reviewed or closed (`reviewed_change`, `closed_change`) | `BaseEvent` | Which events appear on the Billing page (reviewed and not closed); "ready since" dates. |
| `state` and `costs_billed`, through `states.WENT_AHEAD` and `NOT_OFF` | `BaseEvent` | Which events "ran": `finance/activity.py` counts those LNL did, `balances.py`, `calculators.py` and `suggestions.py` leave out the called-off ones. |
| `visibility`, `kind` | `BaseEvent` | Hiding events through `events.visibility`, and leaving tests out through `kind__counts_in_stats`. |
| `datetime_start`, `datetime_end`, `event_name`, `contact` | `BaseEvent` | Sorting, fiscal year, display, bill emails. |
| `billing_org`, `org` (M2M) | `BaseEvent` | `client_of()`: who an event is billed to (billing org, else first client). |
| `workday_fund`, `worktag`, `workday_form_comments`, `entered_into_workday` | `Event2019` only | Billing stage (a worktag means the client has replied), Workday matching, client type (student org vs department). |
| `organization.workday_fund`, `organization.worktag` | `Organization` | Client type when the event has no fund; pre-filling the client's worktag form. |
| `billed_in_bulk` | `BaseEvent` | Which events are offered for a multi-bill. |
| `is_sga_funded` | `Event2019` | Billing rules and SGA-funded revenue split. |
| `pricelist`, `uses_new_discounts`, `serviceinstance_set`, `extrainstance_set`, `applied_discounts` and `applied_fees` (read through `discount_rows` and `fee_rows`, which hold the frozen percentages), `frozen_unit_price` on the lines, `rental_fee_percent`, `rentals`, `arbitraryfees` | `Event2019` | Pricing each event in memory (next section). |
| `lighting`, `sound`, `projection`, `otherservices` | legacy `Event` | Pricing 2012-era events; Projection vs Event Production split. |
| `ServicePrice`, `ExtraPrice`, `DiscountPrice`, `FeePrice`, `Pricelist.rental_fee_percentage` | events price tables | Loaded once into `PriceBook`. |
| `Category.purpose` (lighting, sound, projection, rigging, power, misc), since events migration 0105 | `events.Category` | The old 15% discount, the extras a 2012 event counts, and what a 2012 event's services are called on charts. |
| Polymorphic subclasses `Event` / `Event2019` | `django-polymorphic` | Finance re-fetches events through `BaseEvent.objects` so Event2019-only fields are visible, and uses `isinstance` checks and `Event___projection` lookups. |
| Reversion history comments `"Entered Workday billing info"` and `"Marked entered into Workday"` | event history (`django-reversion`) | Dating when an old bill reached Create ISD or Waiting on approval. |

### A copy of the events pricing rules

`finance/activity.py` (`event_price`, `_lines_2019`, `_lines_legacy`) reproduces `Event2019.cost_total` and `Event.cost_total` in memory, quirks included: the old Lighting+Sound discount, the new per-pricelist discounts and fees, rentals and the rental fee, one-off charges, and the SGA-funded rule. It exists for speed: pricing through the model costs a query per service, and a page that shares out multi-bills prices hundreds of events. `finance/tests/test_activity.py` checks the copy against the model.

Finance needs these prices to split every multi-bill, and each payment for one, between its events by price. That split feeds event P&L, revenue by client, Balances and "encumbrance for revenue". If the events pricing changes and the copy does not, those figures drift silently; the test is the only guard.

### Fields finance writes to events

- **Close**: the Billing page's Close moves each event to Closed through `events.workflow.move`, which writes the status log (`finance/billing.py`, `close_item`). The old `closed`, `closed_by` and `closed_on` fields are gone.
- **ISD recorded**: sets `entered_into_workday` on the event (`finance/billing_forms.py`).
- **Client worktag form** (`events/views/flow.py`, `WorkdayEntry`): now calls `finance.models.changes_client_type` before copying the fund and worktag onto the client.
- **Event page**: `viewevent` calls `finance.calculators.event_financials` and `event_entries`, and `uglydetail.html` loads `finance_extras` for the next-step line. Events also imports finance in `events/home.py`, `events/progress.py` and `events/admin.py`; imports inside functions avoid a circular import.

### Tests

21 of finance's 43 test files build events (`Event2019`, `BaseEvent`, organizations, services, price lists). A changed events model means updating those fixtures too.

## What a rewrite of the events model would mean

A rewrite that keeps event primary keys and the reverse names above costs finance little. A rewrite that gives events new IDs, new tables, or drops the Event/Event2019 split needs a data migration across five finance tables and changes in about a dozen finance modules.

### What breaks, by kind of change

| Change to events | Effect on finance | How loud |
| --- | --- | --- |
| New table or new primary keys for events | `events_billing.event_id`, `events_multibilling_events`, `ParsedTransaction.linked_event`, `NoBillNeeded.event` all point at old IDs and must be remapped in the same migration. `linked_event` is PROTECT, so deleting old event rows fails while any ledger entry points at them. | Loud: migration errors |
| Renaming or removing `billings`, `multibillings`, `subledger_entries`, `no_bill_needed` | Every prefetch and attribute read using them fails. | Loud: errors on Billing, Balances, P&L, event page |
| Moving `workday_fund` / `worktag` / `entered_into_workday` off the event, or renaming them | Finance reads them with `getattr(..., None)`. Events would count as "not classified" clients and sit at the wrong billing stage. | **Silent**: wrong figures, no error |
| Changing pricing (`cost_total`, discounts, fees, rentals, SGA rule) | Multi-bill splits and every per-event revenue figure drift from the events app's own price. `test_activity` fails if run. | Silent in production; caught only by tests |
| Dropping `django-polymorphic` or merging `Event` into `Event2019` | Finance's re-fetch through `BaseEvent.objects`, `isinstance` checks, `Event___projection` lookups and the legacy pricing path need rewriting. Could simplify finance. | Loud |
| Renaming `state`, `billing_org` or `billed_in_bulk` | Billing page filters and client lookup fail. | Loud |
| Renaming the event models | Old events' reversion history is keyed by content type; finance dates some old bills from that history and falls back to the bill date. | Quiet, minor |
| Squashing or removing events migrations 0017 or 0019 | Finance migrations 0001, 0003 and 0004 depend on them by name. | Loud: migration graph errors |
| Changing a service category's `purpose` | The old discount and 2012 pricing go by it, so an old event can come to a different total. Renaming a category changes nothing. | The admin warns |

### What is already easier

The bill models no longer live in `events/models.py`, so an events rewrite does not have to carry them. Their tables keep their `events_*` names but belong to finance: a rewrite should leave those four tables (and `events_multibilling_events`) alone.

### Checklist for doing it safely

- [ ] Keep `BaseEvent` primary keys, or write one migration that remaps all five finance relations before old rows go.
- [ ] Keep the reverse names `billings`, `multibillings`, `subledger_entries`, `no_bill_needed`, or rename them in finance in the same change.
- [ ] Keep the Workday fields (`workday_fund`, `worktag`, `workday_form_comments`, `entered_into_workday`) reachable from the event under the same names, or update finance's `client_type_for`, `event_item` and the bill forms.
- [ ] Port any pricing change to `finance/activity.py` and run `finance/tests/test_activity.py`.
- [ ] Add new events migrations after the latest; do not squash past 0019 without updating finance's dependencies.
- [ ] Run the finance suite (about 97 seconds with `--parallel 16`); 21 test files build events.
- [ ] Rehearse on a copy of production data: ledger entries and bills are real money records and cannot be recreated.

