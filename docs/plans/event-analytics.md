# Event analytics

Status: **all seven phases built on `event-analytics`, a commit a phase, waiting for the maintainer's review.** Progress says what differs from the plan, and Open questions what is still the maintainer's to decide. First written 2026-12-08 against the code production runs. Rewritten 2026-12-11 for `events-overhaul` (kinds, statuses, frozen prices, vendors, programs and groups, the new crew) and for finance now being part of the same branch. "What changed since the first draft" lists every difference.

The real figures this has to reproduce, the real events and clients it names, and where the prototype is on the maintainer's machine are in a private addendum, `docs/plans/event-analytics-private.md`, kept out of git through `.git/info/exclude`. The repository is public. Nothing from the addendum goes into this file, a migration, a fixture, a test, a commit message or a pull request. A worktree doesn't contain it: read the main clone's copy.

## Goal

The Treasurer gets a yearly analysis of events from a one-off script that builds a spreadsheet: how many events, who for, which services, what was charged, what gear was hired in and whether buying it would pay for itself. lnldb should produce the same analysis on its own, for any range of fiscal years, kept up to date, with the choices that need a person (what type a client is, what a charge was for, how a mixed rental package divides) recorded once in the database instead of retyped every year.

It reads events, their prices and their bills. It reads nothing from the Workday ledger.

## What changed since the first draft

The first draft was written for production's code, before finance and the events overhaul. Each row is something that draft said and what is true on this branch.

| The first draft said | Now |
|---|---|
| Branch from `origin/master`. Never import finance. | Branch from `events-overhaul` (or `dev` once the overhaul is there). Finance is part of the base, and analytics builds on it. See A1 and A2. |
| Rebuild the price of an event from prefetched data in `analytics/pricing.py`, with a parity test. | Finance already does this in `finance/activity.py` (`PriceBook`, `event_price`), held to the model by `finance.tests.test_activity`. A third copy of the price would be a third place to get it wrong. Analytics uses finance's. See A3. |
| Client types are analytics' own table, worked out from the fund, with a manual override analytics alone reads. | One answer for the whole site (A4). The type is on the client, finance's `client_type_for` reads it, and analytics asks finance. |
| Client types and charge kinds are choices in code. | They are lists edited in the admin, with boxes the code reads (A6), under the root rule "No hardcoded vocabularies". |
| Leave out `test_event=True`. Seed three real events as exclusions in a migration. | `test_event` is gone. An event's kind says whether it counts (`EventKind.counts_in_stats`). A test, a joke or a placeholder is given the right kind, which takes it out of finance's figures too. The analytics exclusion stays for a real event whose price can't be trusted, and is never seeded by name (A5, A7). |
| "Not cancelled" means `cancelled=False`. | An event has one status (`events/states.py`). Called off is Cancelled or Declined. A cancelled event whose costs were billed (`costs_billed`) is still cancelled here. See "Which events count". |
| Vendor is free text on the classification. | `events.Vendor` is a list edited in the admin and `Rental.vendor` points at it. The classification's vendor is the same list (A9). |
| An equipment type links to `inventory.EquipmentClass` for what LNL owns. | The old equipment inventory was removed and stays removed. The link is dropped. The purchase price is typed in. |
| Two sources of charge lines: `Rental` and `EventArbitrary`. | Three. A multi-bill can carry charges of its own (`finance.MultiBillingCharge`): gear hired in for a whole run, a one-off, or a percentage. See "Charge lines". |
| The fiscal year starts in July, kept in one constant. The student org fund is 810. | Both are settings the Treasurer edits (`finance.models.fiscal_year_start_month`, `student_org_workday_fund`). Use finance's helpers (`fiscal_year_for`, `fiscal_year_bounds`, `started_between`). No constant. |
| Write a `figure()` helper for money. | It exists: `finance.models.dollars` and the `money` and `figure` template filters. Use them. |
| Bootstrap 3 templates and `django-jchart` charts. | Bootstrap 5.3.9, every page on `base_admin.html` and the shared pieces, charts drawn the way the finance dashboard draws them (`static/js/charts.js`, Chart.js already loaded by `base.html`, coloured by `lnlThemeCharts()`). Don't add to `events/charts.py`. |
| "Add a link in the admin menu." | Menus come only from `data/navigation.py`. Analytics is an area of its own there, each tab with the permission its page checks. |
| CSV download built for every table. | Finance's report pieces already write a CSV from the same rows as the page. Analytics builds its tables from them (A3). |
| Add `openpyxl` to `requirements.txt`. | It is already in `requirements/base.in`. The requirements files are generated and never edited by hand. |
| Golden-number check as a management command pointed at a database file. | A script in `tools/checks/`, which works on a copy and refuses anything else, as the other checks do. The figures to match are in a private file. |
| Services priced per category before discounts. | Finance's service value: each line after its share of the discounts and fees, so categories add up to the event to the cent. One definition for the whole site (A8). |
| An event's payer: the multi-bill's org, else `billing_org`, else the first client. | `finance.calculators.payer_of` answers who paid, and `finance.models.client_of` who is billed. Use them, don't write another. Since the overhaul an event in a group takes the group's payer. |

Not affected: the new crew (`docs/plans/crew.md`). Analytics reads nothing from positions, sign-ups, check-in or hours.

## Decisions

Decided by the maintainer on 2026-12-11 unless marked. "Proposed" means this plan chose it and the maintainer hasn't yet said yes.

- **A1. A new app, `analytics`,** with its own pages under `/db/analytics/` and its own area in the top bar. It is not part of finance, so someone can be given the analysis without being given the books.
- **A2. Finance's two reports that are about events move into it:** *Student organizations and departments* (the work split, with the external wear percentage) and *Event activity*. Neither reads the ledger. Finance keeps the reports that do. The old addresses redirect, and finance's Reports tab links across. Finance's *Events* report stays in finance: it shows payments, costs and margin, which are the ledger's.
- **A3. Analytics builds on finance, it doesn't copy it.** Prices come from `finance/activity.py`, fiscal years and money from finance's helpers, and tables from the report pieces (`Column`, `Row`, `Section`, `Stat`, `Report`, `as_csv` and the table partial). The report pieces move to `data/`, which holds what the whole site shares, with no change in what they draw (proposed). Analytics may import finance and events. Nothing in events or finance imports analytics.
- **A4. A client's type has one answer everywhere.** A person can set it by hand on the client, and finance's figures read the same answer as analytics. Finance's rule that a client's type is "never entered by hand" ends here. Finance's other rule stands: the type never decides what a show is charged, `is_sga_funded` does.
- **A5. Real names never go in a migration.** Migrations seed only the generic lists. The real choices from the prototype (client types, events to leave out, the rules that name an event or a client) are loaded by a command from a private file, on the maintainer's machine and once on production.
- **A6. The lists are data** (proposed): client types, charge kinds, equipment types and classification rules are rows edited in the admin and on analytics' pages. Code reads a row's boxes (`pass_through`, `takes_equipment_type`, `group`) and never its name. Where code has to pick a row itself it asks for the one with the right `purpose`, as `EventKind.for_purpose` does.
- **A7. Leaving an event out is first a question of its kind** (proposed). A test, a joke or something LNL isn't doing gets a kind with `counts_in_stats` off, by hand, on the event. That is right for finance and the club's stats as well. The analytics exclusion is for what a kind can't say: a real event that happened, with a charge that makes its price meaningless.
- **A8. One definition of each figure** (proposed). Where the prototype and finance measure the same thing differently, finance's definition wins and the phase report says what moved. Known cases: revenue by service category (the prototype's is before discounts), and the full price of an event on the old discount system that has rentals (see "Per-event figures").
- **A9. The vendor of a line is one list** (proposed): `events.Vendor`. A rental's vendor is `Rental.vendor`. The classification can name one for a line that has none, or whose event is closed and can't be edited.
- **A10. A client type for one event** (decided 2026-12-13, built in Phase 8). The first draft let one event override its client's type; the build left it out, and the maintainer then asked for it: one way to set a client as a department or a student organization, and an override for one event. It is a field on the event that finance's rule reads (`BaseEvent.client_type_override`, with a required reason), second in the rule after the "LNL's own" tick and before everything else. A type set on the client still beats the event's own Workday fund, because the fund is copied onto events from the client and so isn't a deliberate choice; the override is. People with the site-wide `events.edit_event_fund` (who set SGA-funded and the price list) or `analytics.edit_analytics` can set it, from the event page's Billing panel.
- **A11. Drawing a page never writes.** A line with no classification row is classified in memory for display. Rows are written by the signals, the command, or a person saving a page. This is finance's rule ("pre-fill aggressively, never decide"), kept here.
- **A12. Anything a rule decides, a person can change,** and what a person chose is never overwritten by a rule. This is the Treasurer's standing rule and the root "Hard to get wrong, never impossible".

## Where it is built

- **Branch** `event-analytics`, off `events-overhaul`, or off `dev` if the overhaul has merged there by then. Never off `master`: production has none of what this reads.
- **Migrations.** Most are in the new app. Phase 1 adds two to `events` (the client type list and the field on a client). Number them after the last one on the base when you start. If the base gains an events migration before this merges, renumber before the first commit and never after. Every migration is rehearsed with `tools/checks/check_migration.py` on an empty database, a copy of real rows and MySQL, forward and back.
- **The app** is registered in `INSTALLED_APPS`, mounted at `^db/analytics/` with namespace `analytics` in `lnldb/urls.py`, and given an area in `data/navigation.py`.
- **Docs in the same change as the code:** a new `docs/reference/analytics.rst`, a help folder `docs/help/analytics/`, the app in `docs/develop/architecture.rst` (what it holds and that it depends on events and finance, never the reverse), the app list in the root `CLAUDE.md`, and an `analytics/CLAUDE.md` once it has rules of its own. Phases 1 and 2 also update `docs/reference/finance.rst`, `docs/help/finance/reports.rst`, `finance/CLAUDE.md` and `docs/reference/events.rst`.
- **Working rules.** One phase at a time, then stop for review with the uncommitted diff and a proposed commit message. Never commit or push unless asked. Tests run with `python manage.py test analytics --parallel 16`. Pages are checked with the `check-page` skill in light and dark mode at desktop and phone width, on invented data.

## What the analysis covers

### Which events count

- Both event models, through the loader finance's reports use today, so a range that reaches back before 2019 is not blank. A 2012 event has no SGA-funded rule and no rental fee.
- The event's start decides its fiscal year (`finance.models.fiscal_year_for`).
- An event **counts** when all of these hold:
  - its kind has `counts_in_stats` on;
  - it was not called off: `events.states.NOT_OFF` (not Cancelled, not Declined, and not a cancelled event with `costs_billed`);
  - it has no analytics exclusion.
- Each counted event is at one of three stages, read from its status:

  | Stage | Statuses | Meaning |
  |---|---|---|
  | Held | Happened, Reviewed, Closed | LNL did it |
  | Booked | Confirmed | Both sides are committed, and it hasn't happened yet |
  | Not confirmed | Expected, Requested, Accepted | Somebody has asked, or LNL expects them to |

  Pages count Held and Booked, with a tick for "Include events not confirmed yet". The prototype counted all three, so the check against it runs with the tick on. Finance's two moved reports count only what has already run (`WENT_AHEAD`, up to today), and keep doing so.
- A past event that is still Not confirmed is a data problem, not an event. It goes on the "to check" list.
- A cancelled event with `costs_billed` stays out of the counts and the price totals. Its bill appears under Billing status, on a line of its own.
- **Who can see what.** Totals count every counted event. A table that names events shows only the ones `events.visibility.visible_to(user, events)` returns, and says how many it left out without naming them.

### Per-event figures

| Figure | Where it comes from |
|---|---|
| Payer | `finance.calculators.payer_of` |
| Client type | `finance.models.client_type_for`, and the finer type from Phase 1 |
| Full price | `Event2019.cost_total_pre_sga`, worked out in bulk by `finance/activity.py`. Add a function there that returns it beside `event_price`, held to the model by the same test |
| Charged to client | `Event2019.cost_total` (`finance.activity.event_price`). On an SGA-funded event LNL's own services come to $0 |
| Covered by SGA | Full price less charged |
| By service category | Service value: each service and extra after its share of discounts and fees (`finance.activity.Line.net`) |
| Pass-through | Charge lines whose kind has `pass_through` on (hired in, its transport, film rights) |
| LNL work | Full price less pass-through |
| Billing status | Cancelled, Paid, Billed and unpaid, Not billed, No bill needed, Not billable (a kind with `billable` off). From `finance.calculators.latest_bill` and finance's No bill needed record |
| Stage | Held, Booked or Not confirmed |
| Half | Fall (the first six months of the fiscal year) or Spring |
| Day of the fiscal year | For comparing the same stretch of each year up to a cutoff day |
| Program and group | `BaseEvent.program`, `BaseEvent.group`. Carried on the fact for filtering. No report is built on them yet (see Later) |

Rules that go with these:

- **Read a frozen price first.** Prices freeze when a quote is sent or the event is billed (`events/pricing.py`). `finance/activity.py` already reads the frozen price and percentage before the price list. Analytics never reads a price list itself.
- **Revenue is prices, not bill amounts.** A bill typed wrong must not distort a year. A bill that disagrees with its event's price goes on the "to check" list.
- **Rentals on the old discount system.** `cost_total_pre_sga` leaves rentals out of an event that doesn't use the new discounts (a known oddity in `events/CLAUDE.md`). Finance's `Work.full_price` adds them back. The full price here follows the model, because that is what the invoice said. Those events go on the "to check" list, and their rental lines still count as rented-in spend. When the work split report moves (Phase 2) nothing changes. When it is put on the same figures (Phase 5), say in the phase report whether any figure on it moved.
- **A price with problems.** `events.pricing.problems(event)` lists what stops a price being right (no price list, a discount with no percentage). Those events go on the "to check" list.

### Client types

There are two levels, because finance's code has to reason about a fixed few and the club wants to name more.

- **Groups** are fixed in code, because finance's sums depend on exactly these: student organization, department, LNL's own, not classified. Today this is the enum `finance.models.ClientType`.
- **Types** are a list edited in the admin. Each type belongs to one group. Seeded: Student organization, Department, External (group: department, which finance already labels "Departments and external"), LNL's own, and Can't be placed (group: not classified, for a client somebody has looked at and can't put anywhere, so it stops being asked about).

One function answers for an event, in this order, and says where the answer came from:

1. The event, or its group, is ticked "LNL's own event": LNL's own.
2. The payer has a type set on it, by hand or loaded: that type.
3. The event has a Workday fund of its own: student organization if it is the student org fund, otherwise department.
4. The payer has a Workday fund on file: the same rule.
5. Otherwise not classified, and the client is on the "needs a type" list.

Step 2 comes before the funds on purpose. A client can have the student org fund on file and still be a department, and the fund is copied onto its events, so only a type set on the client can correct it.

Most clients have no fund on file, so the loaded types matter. They are marked as loaded, so the Clients page can show which ones a person has never looked at.

### Charge lines

A charge line is anything on an event or a bill that is not a service or an extra. There are four sources and they are analysed together:

1. `events.Rental` rows. Used for hired-in gear since August 2025.
2. `events.EventArbitrary` rows, the one-off charges. Before August 2025 a rental was typed here, with the fee on a line of its own.
3. `finance.MultiBillingCharge` rows: a charge on a multi-bill that belongs to none of its events.
4. The rental fee, which is worked out and not stored: `Event2019.rental_fee_total` for an event, and the fee percent on a multi-bill's rental charge. Shown as a line, never saved as one.

A multi-bill's charge counts once, in the fiscal year of the bill's earliest event. It is added to the year's totals beside the events' own prices, never into one event's price. (Finance's Events report shares it out across the bill's events instead. The year totals agree unless a bill covers events in two fiscal years.)

Each line gets:

- **Kind**, from a list. Seeded: Rented in, Rental transport, LNL rental fee, LNL gear rented out, Fee or surcharge, Discount or credit, Content (film rights and media), Other charge. A kind's boxes say whether it is pass-through and whether it takes an equipment type.
- **Equipment type**, for the kinds that take one. Seeded: Video wall, Staging, Projector and screen, Lighting, Wireless mics and IEMs, Sound and backline, Rigging, truss and drape, Video switching, Power and cable, Tents, Captioning (a service), Computer, Production package (per day), Transport, Mixed package, Other.
- **Vendor**, optional, from `events.Vendor`. For a rental row with a vendor of its own, that one is used.
- **Splits**, for a Mixed package: an equipment type and an amount on each row, adding up to the line.

Rules decide the kind and type first, and a person can change either. Rules are rows, so the Treasurer adds one without a code push. A rule can match on the item's name, the event's name, the amount, the source and the event's kind. That last one is new: the overhaul gave gear-only jobs a kind of their own (Rental), so "every charge on an event of that kind is LNL gear rented out" is a rule the admin can point at a kind, with no kind's name in code. Events from before the overhaul all became the default kind, so the rules that go by name are still needed for the old years.

Mixed packages are never split by guessing. They stay "Mixed package, needs a split" until someone types the breakdown. The addendum lists the ones the maintainer has offered breakdowns for.

Classifying a line writes analytics' own row and changes nothing on the event, so it works on a closed event.

### Reports

1. **Headline by fiscal year:** events, cancelled, SGA-funded, full price, pass-through, LNL work, charged, covered by SGA, average full price per event, and the same-period rows (events, full price and charged up to a cutoff day, which defaults to today's day of the year). Change year on year. The year in progress is labelled, and Booked is shown apart from Held.
2. **Client types by fiscal year:** events and share of events, full price and share, charged and share, average full price per event.
3. **Service mix by fiscal year:** events booking each category and share of events, service value by category and share, and events per category for student organizations and for departments.
4. **Fall and spring:** events, full price, student organization and department events.
5. **Billing status:** count and charged dollars by status.
6. **Top clients:** events and full price per year, LNL's own left out.
7. **Rentals:**
   - rented-in spend by equipment type and year, with times rented and distinct events (a split counts toward its own types);
   - transport, LNL rental fee, gear rented out and content by year;
   - top vendors by spend;
   - buy or rent: for each equipment type, average yearly rental spend over the complete years in range, beside the stored purchase price, yearly upkeep and the share of rentals a purchase would replace, giving the yearly net gain, the payback in years and the five-year return;
   - LNL gear rented out by equipment type and year;
   - extras: quantity and dollars per extra and year;
   - the 20 biggest single rented-in lines.
8. **Student organizations and departments** (moved from finance): the work split and the external wear percentage.
9. **Event activity** (moved from finance): who for, which services, which tiers and add-ons, which clients, by term or by year, counting events or adding up service value.

Reports 2, 3, 6 and the extras table ask what report 9 already answers, cut by year. Phase 5 builds them on the same functions and leaves one table for each question, not two.

## The models

In `events` (Phase 1), because they describe a client:

- `ClientGroup`: the fixed enum, moved from `finance.models.ClientType`. Finance keeps importing it under its old name, so no finance code has to change its spelling in this step.
- `ClientType`: `name` (unique), `order`, `active`, `group`, `notes`. Seeded by a data migration with the five rows above.
- `Organization.client_type`: a foreign key, empty by default, `PROTECT`. `Organization.client_type_source`: empty, `hand` or `loaded`. Who set it and when comes from the client's history, so check that `Organization` is registered with reversion and register it if it isn't.

In `analytics` (Phase 3), each registered with reversion:

- `ChargeKind`: `name`, `order`, `active`, `pass_through`, `takes_equipment_type`, `purpose` (blank, `rental-fee` for the worked-out fee line, `fallback` for a line no rule matched).
- `EquipmentType`: `name`, `order`, `active`, `purpose` (blank, `mixed` for the one that needs a split, `fallback`), `purchase_price`, `yearly_upkeep`, `replace_share` (default 1.00), `notes`.
- `ClassificationRule`: `priority`, `active`, `match_on` (item name or event name), `pattern` (a case-insensitive regular expression, checked on save), `min_value` and `max_value` (optional, for "below zero is a credit"), `applies_to` (rental, one-off, multi-bill charge, or any), `event_kind` (optional, a foreign key to `events.EventKind`), then what it decides: `kind`, `equipment_type` (optional), `notes`.
- `ChargeClassification`: one of `rental` (to `events.Rental`), `oneoff` (to `events.EventArbitrary`) or `multibill_charge` (to `finance.MultiBillingCharge`), each one-to-one and nullable, with a check constraint that exactly one is set. Then `kind`, `equipment_type`, `vendor` (to `events.Vendor`), `source` (`auto` or `hand`), `rule` (which rule decided an auto row), `reviewed` (a person accepted an auto row as it is), `updated_by`, `updated_on`.
- `ChargeSplit`: `classification`, `equipment_type`, `amount`, `notes`. The model's `clean()` and the form check that the splits add up to the line to the cent. If they don't, the page warns and offers *Save anyway* with a reason, and the "to check" list shows it. Use finance's overridable checks (`finance/checks.py`, `RuleOverride`) if they take a record from another app without change. If they don't, keep the reason on the classification. Don't build a second framework for it.
- `EventExclusion`: `event` (one-to-one to `events.BaseEvent`), `reason` (required), `added_by`, `added_on`. Deleting the row puts the event back.

`events/copying.py` needs a decision for each table that points at an event or its lines. Proposed: a copy never keeps an exclusion. A copied rental or one-off keeps its line's classification, splits included, marked as set by hand, so a weekly series is classified once.

Permissions, on a model's Meta in `analytics`: `view_analytics` ("See event analytics") and `edit_analytics` ("Classify clients, charges and rental equipment"). Both are site-wide only, with no object rule: a client's own people must never be able to set their client's type.

## Phases

One at a time. Each ends with its tests passing, its docs written, this plan's Progress updated, and a stop for review.

### Phase 1: a client's type, the same everywhere

This phase changes events and finance and builds nothing in the new app. Read `finance/CLAUDE.md`, `events/CLAUDE.md` and `docs/plans/events-overhaul-dependencies.md` first.

- The `ClientGroup` enum, the `ClientType` list and the two fields on `Organization`, as above. One schema migration and one data migration in `events`.
- `finance.models.client_type_for` gains step 2 of the order above and stays the one function everything asks. `client_type_for_multibill` reads the Bill to's type the same way. Add a sibling that also returns the finer type and where the answer came from, for the pages that show it.
- `finance.models.changes_client_type`: a client with a type set on it can't be switched by a new fund, so the guard lets its fund be updated freely. A client with none keeps today's guard.
- The client page shows the type and where it came from, and lets someone with `analytics.edit_analytics` set or clear it. Until Phase 2 adds that permission, use `events.edit_org_billing` checked site-wide (without the object, so a client's own people don't pass), and swap it in Phase 2. Saving marks it `hand`. The client's own form (which its people can use) never offers the field.
- Finance's pages and reports need no change of their own: they ask `client_type_for`. Check each reader anyway: the dashboard's split, the Events report, `ParsedTransaction.client_type`, and `finance/activity.py`'s `Work`.
- Tests: the order of the five steps, one test each; a hand-set type beating the event's own fund; clearing a type falling back to the fund; `changes_client_type` both ways; a client's own people refused; finance's suite and `events` suite whole.
- Docs: the client type section of `docs/reference/events.rst`; the rule in `docs/reference/finance.rst` and `finance/CLAUDE.md` (the type can now be set by hand; it still never decides a charge); the Treasurer's help page that explains "Not classified".
- Report to the maintainer: on a copy of real rows, how many clients are not classified before any type is loaded. Nothing is loaded in this phase, so no finance figure moves yet.

### Phase 2: the app, and finance's two reports move into it

No figure changes in this phase. It is a move.

- The `analytics` app: registered, mounted, with `view_analytics` and `edit_analytics`.
- A data migration gives both permissions to every group that holds `finance.view_subledger`, so nobody who reads the two reports today loses them. It makes the permission rows itself if they don't exist yet, as `finance/migrations/0006_officer_finance_permissions.py` does, and reversing it leaves the grants alone. Tell the maintainer which groups that is on a copy of real rows, and ask whether they are the right people to edit as well as to see.
- The area in `data/navigation.py`, each tab with the permission its page checks. `data`'s navigation tests open every link with exactly its permissions, so they will say if one is wrong.
- The report pieces move from `finance/reports.py` to `data/` with their table partial, and finance imports them from there. Finance's report tests pass untouched: that is the proof nothing changed. If `money`, `figure` and `money_class` read wrong loaded from `finance_extras` in another app's template, move them to `data/templatetags/` in the same step.
- `work_split` and `activity_trends` move from `finance/reports.py` to `analytics`, with what only they use: `Work`, `load_work`, `CLIENT_GROUPS`, `category_names`, `earliest_event_date`, the trend periods, and their tests. The price sums stay in `finance/activity.py` (`PriceBook`, `Line`, `event_price` and the functions under them), because `finance/calculators.py` shares out multi-bills with them. The term helpers (`term_for`, `terms_between`) are used by `events/home.py` too: if nothing in finance uses them after the move, they go to `data/`.
- The two reports leave `finance.reports.REPORTS`. `/db/finance/reports/work-split/` and `/db/finance/reports/activity/` redirect to the new pages, keeping the query string. Finance's Reports tab says where they went.
- The two pages extend `base_admin.html` and fill its blocks. They look as they do today.
- Tests: the moved tests pass with only their imports changed; 403 without `view_analytics`; the redirects; the navigation tests.
- Docs: `docs/reference/analytics.rst` begins; the two reports move from finance's reference and help pages to it; `docs/develop/architecture.rst` and the root `CLAUDE.md` name the app.

### Phase 3: charges, rules and the private load

- The six `analytics` models, with their migrations and admin.
- Data migrations seed the charge kinds, the equipment types, and the **generic** rules: the ones that match a word any club would use (transport, shipping, caption, rights, "rental fee", a model of console or fixture) or an amount (below zero is a credit). Port them from the prototype's `kind_of()`, `equip_type()` and `TYPES`, in the same order of precedence, and comment each with what it is for in invented terms. A rule that names an event, a client or a person is real data and is not seeded.
- `analytics/classify.py`:
  - `classify(line)` returns the kind, equipment type and rule. It runs the active rules by priority and falls back to the kind and type with `purpose` `fallback`. It writes nothing.
  - `ensure_classified(lines)` creates or updates `auto` rows and never touches a `hand` or `reviewed` row.
  - `post_save` on `Rental`, `EventArbitrary` and `MultiBillingCharge` re-runs it for that line. A deleted line takes its classification with it by cascade.
- `manage.py classify_charges [--all] [--dry-run]` backfills and reports what changed. `--all` re-runs every auto row.
- `manage.py load_analytics_choices <file> [--dry-run]` reads a private JSON file and applies it: client types by the client's exact name, exclusions by event id **and** exact name together, and the private rules. It skips and reports anything that doesn't match, marks what it sets as `loaded`, and never overwrites a `hand` choice. It is safe to run twice. The file's format is described in the command's docstring with invented rows. The real file is described in the addendum and lives in `runtime/`, which git ignores.
- `docs/develop/deploy.rst` says the command is run once on production, by the webmaster, with a file the Treasurer supplies.
- `events/copying.py` carries classifications as decided above.
- Tests: the exactly-one constraint; split sums; pattern validation; rule order, amounts and the event-kind match; hand and reviewed rows surviving `classify_charges --all`; the signals; the load command skipping a wrong name, a wrong id and a hand choice, and running twice; a copied event's lines.

### Phase 4: facts, figures, and the check against the prototype

No pages.

- `analytics/facts.py`: `EventFact`, a dataclass with every per-event figure above, and `build_facts(first_fy, last_fy)`. It is built on the loader moved in Phase 2 and `finance/activity.py`, with the fixed set of prefetches they already use plus the exclusions and classifications. **A test asserts the query count** (`assertNumQueries`) and that it doesn't grow with the number of events. Calling `event.has_projection` or a price property in the loop is a query per row.
- `charge_lines(facts)`: every rental, one-off, multi-bill charge and worked-out fee line, with its classification and splits. A line with no row is classified in memory (A11).
- `analytics/metrics.py`: one function per report, taking facts and charge lines and the options (years, cutoff day, whether Not confirmed counts, whether LNL's own counts) and returning a `Report`. No HTML and no openpyxl in it. The pages, the CSV and the spreadsheet all read these, so they can't disagree.
- A test holds `EventFact`'s full price and charged figure to `Event2019.cost_total_pre_sga` and `cost_total` to the cent, over the cases `finance.tests.test_activity` covers: old discount, new price lists with fees and discounts, frozen prices, SGA-funded, rentals with and without the fee, one-offs and credits.
- `tools/checks/check_analytics.py --expect <file> [--today YYYY-MM-DD]`: copies a database into `runtime/checks/` as the other checks do, runs the load command and `classify_charges` on the copy, builds the headline and rentals figures, and compares them with the expected figures, printing each difference. The expected figures are a private JSON file; the addendum has them and says which copy of production they were measured on. That copy is from before the overhaul, so it is first brought forward through this branch's migrations.
- **If a number differs, find out why before changing anything.** Known reasons a difference can be right are in the addendum's notes and in A8. Otherwise the port has a bug or the prototype did, and the maintainer decides which. Report every difference with its cause.

### Phase 5: the report pages

All need `analytics.view_analytics`.

- **Trends** (`/db/analytics/`): reports 1 to 6, with report 9's term and year, count and value choices where they apply.
- **Rentals** (`/rentals/`): report 7.
- **Events** (`/events/`): the per-event table, filtered by year, client type, category, billing status, stage and whether it counts.
- **Charges** (`/charges/`): every charge line with kind, type, vendor and splits.
- **Student organizations and departments**, and what is left of Event activity after its tables joined Trends.
- Controls on every page, kept in the address so a view can be bookmarked: first and last fiscal year (default: the last three, the current one included), the cutoff day, "Include events not confirmed yet" (default off), and "Include LNL's own events" (default on; the client type tables always show LNL's own on its own row).
- Every table is a `Report`, so it has a CSV download of the same rows.
- Every list of events or charges carries the purple bar on a Projection row, through the `projection_marks` tags, which ask once for the whole list. The Event Production and Projection switch does not apply to these pages, as it doesn't to the two moved reports; Projection is a service category here.
- Charts sit beside the table they are drawn from, and the table is the source of truth: events by client type per year (stacked bars), service mix share (stacked bars), rented-in spend by equipment type (bars), fall and spring (grouped bars). Colours are `--lnl-*` tokens in both modes. If a chart needs more series colours than the tokens give, add them to `static/css/lnl-theme.css` and `DESIGN.md` in the same change. Purple stays Projection's.
- Figures follow the site's rule: below zero in parentheses, `$0` for zero, `?` for not known, a grey dash for doesn't apply.
- Trends shows "N things to check", linking to the list Phase 6 builds. Until then it is left out.
- Read `PRODUCT.md`, `DESIGN.md` and `docs/develop/front-end.rst` before any template.
- Tests: 403 without the permission; each page with an empty database and with invented data; the address options changing the numbers; a hidden event counted in a total and missing from a table; the query count; the front-end tests (no written colour, no px font size, no hand-made header).

### Phase 6: the pages where people classify, and the "to check" list

All need `analytics.edit_analytics`.

- **Clients** (`/clients/`): one row per client that paid for a counted event, with its event count, the fund on file, its type and where the type came from (set by hand, loaded, the fund, or none). Views: all, not classified, loaded and never looked at, and type disagrees with fund. Several types can be changed and saved at once. Saving marks each `hand`. This writes `Organization.client_type`, the same field the client page edits.
- **Charges to review** (a view of Charges): lines classified by a rule and not yet looked at, mixed packages with no split, and lines still Other. Kind, type and vendor are edited in the row. *Split* opens rows of equipment type, amount and notes with the amount left to place shown as it is typed, rows removed with the site's `lnl-x`. Saving marks the row `hand`. *Accept* marks a rule's answer as reviewed without changing it.
- **Rules** (`/rules/`): list, add, edit, reorder and switch off. *Preview* shows which lines a rule would change before it is saved. Saving re-runs the classifier on auto rows only.
- **Equipment types** (`/equipment/`): purchase price, upkeep and share replaced.
- **Leaving an event out:** a small Analytics box on the event page, shown only with the permission, says whether the event counts and why (its kind, its status or an exclusion), its client type and where that came from, and offers Leave out with a required reason, or Put back. It also says when changing the kind would be the better fix. The same from the Events table. Keep the change to the event page small.
- **To check** (`/quality/`), each line with a count and a link to where it is fixed:
  - a bill below zero, or more than 10% away from its event's price;
  - a counted event with no payer;
  - a client that is not classified, and a client whose type disagrees with its fund;
  - a mixed package with no split, and splits that don't add up;
  - a charge line still Other;
  - a rental with no vendor;
  - an event whose rentals are not in its price (the old discount system);
  - an event whose price has problems (`events.pricing.problems`);
  - a past event that is still not confirmed;
  - an event of the default kind that looks like a rental, an internal event or a placeholder by name. The events admin already has that filter: link to it, don't rebuild it.
- Tests: every page saves and records who; hand rows survive `classify_charges --all`; a split that doesn't add up warns and saves with a reason; a preview writes nothing; the permissions, including a client's own people.

### Phase 7: the spreadsheet, the help pages, and the last checks

- **A spreadsheet** of the whole analysis, with the prototype's sheets: Trends, Rentals & ROI, Read me, Events, Charges, Services, Extras, Clients. The data sheets hold values. The summary sheets use live formulas (`SUMIFS`, `COUNTIFS`, `INDEX` with `MATCH`; no `XLOOKUP`, `FILTER` or `UNIQUE`) so the Treasurer can still try things in Excel. Arial, money as `$#,##0;($#,##0);"-"`, cells meant to be edited in yellow with blue text, and a Read me sheet with the definitions from "What the analysis covers". It is built from `metrics.py`'s output and works nothing out again.
- `manage.py export_event_analytics --from 25 --to 27 --out file.xlsx` writes the same file without a browser.
- A test opens the file with openpyxl and checks every summary formula points at a range that exists. If LibreOffice is there (`soffice` on the path, or the path in an environment variable), it recalculates into a temporary folder with `soffice --headless --convert-to xlsx` and asserts no cell is an error. Without LibreOffice that part is skipped.
- **Help:** `docs/help/analytics/`, following the other help folders: what each report means, how a client's type and a charge's kind are decided, how to split a mixed package, how to leave an event out and when to change its kind instead, and the "to check" list. Each analytics page links to its help page.
- **Last checks:** the whole suite with `--parallel 16`, compared against a clean checkout for the tests that always fail on Windows; `check_analytics.py`; `check-page` on every analytics page; and a short report listing what changed since the prototype and every judgment call.

### Phase 8: a client type for one event (A10)

Asked for after the build: one way to set a client's type, and an override for one event.

- **The field.** `BaseEvent.client_type_override` (an `events.ClientType`, empty by default) and `client_type_reason`. Both on `BaseEvent`, beside `lnl_own`, so the rule reads them without asking which model an event is. Not on the event form: they are set from the event page, like a client's type from the client's page.
- **The rule.** `client_type_answer` gains a step: LNL's own, then **the event's override**, then a type set on the client, then the event's fund, then the client's fund, then unknown. Its source is "Set on this event". Finance's figures, analytics, the workbook and the client page all follow it with no change of their own.
- **Who.** Site-wide `events.edit_event_fund` or `analytics.edit_analytics` (`events.clients.can_set_event_type`). Everyone who sees a client's type sees the event's.
- **Hard to get wrong.** The choice leaves out the type for LNL's own events, which the tick decides, and is refused on an event ticked LNL's own. Setting one needs a reason. Clearing it needs none. It can be changed on a closed event, because it changes no money and no record of what happened, only how the event is counted, as a client's type already does.
- **Shown.** The Billing panel on the event page says what the event counts as and why, for everyone who sees client types, with the picker for those who may set it. The analytics box stops repeating the type when the Billing panel shows it. To check lists events with an override, by eye and not counted as problems, each with its reason.
- **Copies.** Copying an event keeps the override and its reason: a copy of a show is the same arrangement.
- **One copy of the fund rule.** To check's "type disagrees with the fund" reads finance's `client_type_of_fund` instead of its own two lines.
- **Tests and checks:** the rule's order, the page's permissions and refusals, the copy, To check, and the migration forward and back on an empty database, a copy of real rows and MySQL.

## What the maintainer still has to supply

1. Breakdowns for the mixed packages listed in the addendum: amounts per equipment type, or the vendors' quotes. Typed in on the Phase 6 split page.
2. A look through the loaded client types, above all the clients with no Workday fund on file. Under A4 these now change finance's figures as well as the analysis.
3. A purchase price and yearly upkeep for any equipment type they want a payback figure for.
4. Whether the groups that hold `finance.view_subledger` are the right people to see analytics, and to edit it.
5. The kind of each event the addendum lists as left out: Test / Joke, Placeholder, or an exclusion.

## Out of scope

- The Workday ledger: settled lines, payments, encumbrances, SGA budgets and funding requests. Margin and what was received stay on finance's Events report.
- Changing how events are priced or billed. Analytics only reads prices.
- Correcting a wrong bill. It is listed under "to check", and the Treasurer corrects it on the Billing page.
- Forecasting of any kind. The Treasurer has decided against it (`finance/CLAUDE.md`). The buy or rent table works from past rental spend and figures a person typed. It predicts nothing.
- Linking an equipment type to what LNL owns. The old inventory is gone, and checkout will be rebuilt on Snipe-IT. That link waits for it.

## Later

Possible because of the overhaul, not in the prototype, and not in any phase above. Each needs the maintainer to ask for it.

- **Programs year on year.** Events in a program (New Student Orientation, a festival) compared with the same program last year: events, full price, rented-in spend. The facts already carry the program.
- **Crew hours beside revenue.** Hours are written at check-out now, so an event's labour could sit beside its price.

## Open questions

- **A7.** Are the events the addendum lists better given a kind with `counts_in_stats` off, which also takes them out of finance's figures, or left as they are and excluded here only?
- **A6.** Client types, charge kinds and equipment types as lists in the admin: agreed, or should charge kinds stay fixed in code, since the reports are built around those eight?
- **Who edits.** Phase 2 gives `edit_analytics` to the same groups as `view_analytics`. Setting a client's type now moves finance's figures, so it may belong to fewer people.
- **Not confirmed events.** Pages leave them out by default, and the prototype counted them. Is the default right?

## Progress

- 2026-12-08: first draft, for production's code, kept outside the repository.
- 2026-12-11: rewritten for `events-overhaul` and added to `docs/plans/`. The maintainer decided A1, A2, A4 and A5. Nothing built.
- 2026-12-12: the maintainer asked for the whole plan to be built on a new branch, `event-analytics` (off `events-overhaul`), committed a phase at a time. Where the plan left a question open, the proposed answer was built, and each phase below says so.
- **Phase 1 built** (2026-12-12): `events.ClientGroup` (the enum, which finance still calls `ClientType`), the `events.ClientType` list with five seeded rows and a `purpose` for the ones a fund or the LNL's own tick places, and `Organization.client_type` and `client_type_source` (migrations events 0060 and 0061). `finance.models.client_type_answer` is the rule and says where each answer came from; `client_type_for` returns its group, and `org_client_type` answers for a client alone. The rows are cached like finance's other lists. `changes_client_type` lets any fund onto a client with a type. The client page shows the type and its source to officers who see billing site-wide, and offers a picker to those with `events.edit_org_billing` site-wide (`events.clients.can_set_type`); a client's own people are refused. The admin sets the source to "set by hand" when the type is changed there. Differs from the plan: `client_of` now reads a show's clients from what a list already loaded, because the rule asks for the payer on every event; the answer is the same. Tested: `events.tests.test_client_types`, and the events and finance suites whole. Migrations checked forward and back on an empty database, a copy of real rows and MySQL.
- **Phase 2 built** (2026-12-12): the `analytics` app, registered and mounted at `/db/analytics/`, with an Analytics area in the top bar. Its two permissions sit on `analytics.Access`, a model with no table (as `data.GlobalPerms` holds `data.search`). Migration analytics 0002 gives both to every group holding `finance.view_subledger`; on a copy of real rows that is the Officer group alone, and `fixtures/groups.json` gives them to Officers on a new install. `work_split` and `activity_trends` moved to `analytics/reports.py`, the show loader (`Work`, `load_work`, `CLIENT_GROUPS`, `category_names`, `earliest_event_date`) to `analytics/work.py`, and the term helpers to `data/terms.py` (Home reads them too). Finance's old report addresses redirect with their query string, and its Reports tab links across. Setting a client's type now takes `analytics.edit_analytics` instead of Phase 1's stand-in. Differs from the plan: the report pieces (`Column`, `Row`, `Section`, `Stat`, `Report`, `Period`, `as_csv`) and the `money` and `figure` filters stay in finance, and analytics imports them, because analytics depends on finance anyway and nothing else needs them, so moving them to `data/` would have been churn; finance's report tables became a partial (`finance/partials/_report_body.html`) both apps include, and analytics pages load `finance.css` for it. `finance.activity`'s `_lines_2019`, `_lines_legacy` and `_rental_fee` became public (`lines_2019`, `lines_legacy`, `rental_fee_of`) for analytics to price with. The tests of each show's service value moved with the loader to `analytics.tests.test_work`; finance keeps its tests of what a show is charged. The reports' notes now describe client types and kinds, not the fund alone and test events. No figure changed: the moved tests pass with only their imports changed.
- **Phase 3 built** (2026-12-12): the six models (migration analytics 0003), and the kinds, 16 equipment types and the prototype's generic rules seeded (0004). `analytics/classify.py` reads the rules in two passes, kind then equipment type; `ensure_classified` keeps stored rows in step and never touches a `hand` or `reviewed` row. Saving a rental, one-off or multi-bill charge classifies it (`analytics/signals.py`). `classify_charges` and `load_analytics_choices` are built, and the deploy guide says to run both once. `analytics/CLAUDE.md` holds the app's rules. Decisions made while building: the prototype's one hard-coded exception (lighting with power cable is lighting, not a mixed package) became data, a rule's *word for a sort of gear* box plus `EquipmentType.goes_with`; the prototype's rule for transport plus rights on a one-off was folded into the rights rule, which comes first and covers it; no seeded rule points at an event kind, because the kind for gear-only jobs could only be found by its name, so the Treasurer adds that rule on the Rules page (Phase 6); the reason for splits that don't add up is kept on the classification (`split_note`), because finance's overridable checks take a fixed list of finance's own rule codes; events can't import analytics, so copying an event sends `events.copying.line_copied` for each rental and one-off, and a copy keeps a person's classification (and its source), while a rule's answer needs no copying because the rules classify the copy the same way. The private choices file was built from the prototype's Clients sheet into `runtime/` on the maintainer's machine; the addendum describes it.
- **Phase 4 built** (2026-12-12): `analytics/facts.py` (`EventFact`, `build_facts`, `charge_lines`, `counted`), `analytics/metrics.py` (one function per report, plus `year_figures` for the check), and `tools/checks/check_analytics.py` with its worker. `finance.activity.event_price_parts` gives the full price beside what a show is charged, and `finance.tests.test_activity` now holds the full price to `cost_total_pre_sga` too. Two hooks in finance's report pieces: a `Row` can carry the purple bar and a `Section` can name a chart drawn above it. **On a copy of the prototype's database, every one of the 27 figures in the addendum matches to the cent**, with the private choices loaded and events not confirmed counted. Decided while building: a confirmed event that has ended counts as held, because the job that moves it to Happened may not have run; the charge kinds for hired-in gear and for LNL's gear rented out got a `purpose` (`rented-in`, `gear-out`), because transport has the same boxes as hired gear and the reports must tell them apart; a rule for rentals also matches a multi-bill's rental charges. The payer is the multi-bill's *Bill to* first, as the prototype had it, while the client type stays finance's rule (A4), so on an event billed on another client's multi-bill the two can name different clients.
- **Phase 5 built** (2026-12-12): the Trends, Rentals, Events and Charges pages under `/db/analytics/`, each with its CSV, its controls in the address (`from`, `to`, `cutoff`, `not_confirmed`, `lnl_own`), and tabs in the Analytics area. Charts are drawn by `static/js/analytics.js` with Chart.js 2.4 in the `--lnl-chart-*` colours, purple only for a projection service (DESIGN.md says so now). Events can't see by name are counted and not named; rows of events with projection carry the purple bar. Differs from the plan: each chart is drawn inside the card of the table it comes from (above it) rather than beside it, so it keeps its width on a phone; the same-stretch figures are rows of the Events and Money tables rather than a table of their own, so counts and money each keep their own column format. "N things to check" waits for Phase 6. Checked: the page tests (permissions, empty database, the address changing the figures, hidden events, the purple bar, a fixed query count), and every page photographed in both modes at both widths on a copy of real rows.
- **Phase 6 built** (2026-12-12): Review, Split, Clients, Rules (with Preview and switch off), Equipment and To check under `/db/analytics/`, each needing `edit_analytics`, with tabs; the Analytics box on the event page through a template tag; "N things to check" on Trends for people who classify. Differs from the plan: each Review row is saved on its own (Save or Accept) rather than all at once, because a line's kind decides which other boxes matter; the split page uses the site's shared add and remove rows (`formset_rows.js`); the "likely the wrong kind" item links to the events admin's existing filter and has no count, because the filter's own rule lives there; the Analytics box is only for people who classify, and shows nothing to anyone else. A10 (a client type for one event) was not built, as proposed.
- **Phase 7 built** (2026-12-12): the workbook (`analytics/spreadsheet.py`), downloaded from Trends and Rentals or written by `manage.py export_event_analytics --from 25 --to 27 --out file.xlsx`, with the prototype's sheets: Trends, Rentals & ROI and Read me, then the data sheets Clients, Events, Charges, Services and Extras. The summaries are `SUMIFS`, `COUNTIFS`, `INDEX` and `MATCH` formulas over the data; an event's client type looks its client up on the Clients sheet, so changing a type there moves every summary; buy or rent's inputs are yellow cells. `analytics.tests.test_spreadsheet` checks every formula's range exists and, where LibreOffice is installed, recalculates the file and finds no error cell (it ran here). The help page covers every page, classifying and the workbook. Final checks: the whole suite with `--parallel 16`, `check_analytics.py` against the prototype's figures (every one matches), and every analytics page photographed in both modes at both widths.
- **Phase 8 built** (2026-12-13), at the maintainer's request (A10): `BaseEvent.client_type_override` and `client_type_reason` (migration events 0062), second in `client_type_answer` after the LNL's own tick, so finance's figures, analytics and the workbook all follow it. Set from the Billing panel on the event's page (`events:client-type`) by anyone with the site-wide `events.edit_event_fund` or `analytics.edit_analytics`, the maintainer's choice of both; a reason is required, LNL's own types aren't offered, and an event ticked LNL's own refuses one. The Billing panel says what the event counts as and why to everyone who sees client types, and the analytics box stops repeating it there. A copy keeps it. To check lists overridden events by eye, not counted as problems. A type set on the client still beats the event's own fund, as the maintainer chose. To check's fund test now calls finance's `client_type_of_fund` (made public for it) instead of its own copy. Decided while building: it can be set on a closed event, because it changes no money or record, only how the event is counted, and events/CLAUDE.md says so. Checked: the rule's order, the page's permissions and refusals, the copy and To check in tests; the migration forward and back on an empty database, a copy of real rows, empty MySQL and a MySQL copy of production; the event page photographed in both modes at both widths.
- **UI pass** (2026-12-13), at the maintainer's request to make the pages easier to read: the five classifying pages became one *Classify* tab with a view for each (To check first, then Review lines, then Clients, Rules and Equipment); while the last year runs, the change column is given only on same-stretch rows (*Change, same stretch*, the maintainer's choice), each same-stretch row sits under its figure, and the headline tiles show the same stretch; Trends folds the earlier years' client type and service mix tables under the latest year's; Events and Charges got a find box and room for their money columns; Review lines has one button that accepts, or saves when a box was changed; Clients and Equipment keep Save at the foot of the screen; To check leads with links to what has something in it and lists what is all clear once at the end, with money and days in the site's forms; Buy or rent says when no purchase price is set. No figure changed except where the change column is given.

## What changed since the prototype

- **Which events count** goes by the event's kind and status now that the test and cancelled flags are gone. Events not confirmed yet are left out by default; with them counted, the figures are the prototype's.
- **Client types** are one answer for the whole site (A4): a type set on the client, else the fund. Finance's figures read the same types, so loading the prototype's choices moves finance's "Not classified" too.
- **Service value by category** is after discounts and fees (finance's definition, A8), where the prototype's was before. No headline figure depends on it.
- **Multi-bill charges** are a third source of charge lines, which the prototype never saw (production had no finance app).
- **Rules are data.** The prototype's rules are seeded, its one hard-coded exception is `EquipmentType.goes_with`, and the rules naming real events and clients are loaded from the private file.
- **The payer** on tables is the multi-bill's *Bill to* first, as the prototype had it; the client type is finance's rule, so for an event on another client's multi-bill the two can name different clients.

## Open questions after the build

The proposed answers were built; each is the maintainer's to confirm or change.

- A10: no client type for one event at first; added in Phase 8 at the maintainer's request. A6: client types, charge kinds and equipment types are admin lists.

Decided by the maintainer on 2026-12-13:

- **Who edits:** the Officer group, as built (the same people who read finance's books).
- **A7:** the events the prototype left out are given the Test / Joke kind by hand, which takes them out of finance's figures too, rather than being left out of analytics alone. The private choices file no longer loads them as exclusions; exclusions stay for a real event with a junk charge.
- **Events not confirmed yet** stay out by default, as built.
- Still the maintainer's to supply: the breakdowns of the mixed packages (typed on the Split page), a look through the loaded client types on the Clients page (*Loaded, not looked at*), and purchase prices for buy or rent on the Equipment page.

