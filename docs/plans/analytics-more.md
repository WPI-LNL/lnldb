# More analytics: demand, crew and the shape of the work

Status: **all five phases built on `event-analytics`, a commit a phase (2026-12-14), waiting for the maintainer's review.** Progress says what differs from the plan.

## Goal

The analytics app (`docs/plans/event-analytics.md`, all eight phases built) answers the Treasurer's questions: how many events, who for, what they were worth and what was hired in. Exec asks more of the same data: when requests arrive and how late, which weeks are crunch weeks, which buildings use which services, how much work the crew does and how it is shared, whether new members stay, and whether crew chiefs file their reports. The maintainer supplied a design sketch for an exec analytics module and asked for it to be applied as a guide, not as truth: it was written without knowing what analytics already has or how the database records things.

This plan takes what the sketch asks for, keeps what the data can answer, says where each part goes, and leaves out what another page already owns.

## What the sketch asked for, and what happens to it

The sketch has about sixty views. Each row is one of its sections.

| The sketch | Here |
|---|---|
| Ground rules: count events not groups, leave out tests and placeholders, fiscal years from July, terms A to E, two money numbers never mixed, filters in the address, CSV everywhere, a "missing data" count | Already how analytics works: an event counts by its kind and status, a test is a kind that doesn't count, fiscal years and terms are finance's and `data.terms`', full price and charged are separate figures, every table has a CSV, controls are in the address, and To check counts what is missing. Kept. New: the filters reach every page (Phase 5) |
| Timeline markers (COVID, a new price list, a funding change) on long charts | A list edited in the admin, drawn on the charts (Phase 1). It starts empty, because the repository is public and the dates are the club's to choose |
| Home KPIs: events, value, billed, sub-rentals, crew-hours, active crew, short notice | Trends' tiles have events, full price and charged. Crew-hours and active crew join them (Phase 4); short notice is on Demand (Phase 2) |
| 2.1 to 2.4: events and value by client type per term, value against billed, value per event | By year is on Trends. Terms (Phase 1), full price against charged as lines (Phase 1), and the spread of full price per event by client type and by kind (Phase 1) |
| 2.5, 3.3, 3.4: hired-in gear, extras, rent or buy | On Rentals already |
| 2.6: estimates against invoices, buffer use | Later. Quotes are frozen documents now, but the buffer the sketch measures isn't recorded |
| 2.7 to 2.10, 6.4: FR tracker, spend by category, cost to serve, ledger cleanup, booth revenue | Not here. They read the Workday ledger, which analytics never reads (`analytics/CLAUDE.md`), and finance already has them: the SGA Funding tab, Income and spending, the queue |
| 3.1, 3.2: service mix and tiers | On Trends (by year) and Activity (by term) already |
| 3.5: peak concurrent demand | Demand (Phase 2): the busiest moments, and days with two or more events at once per service |
| 3.6, 3.7: buildings and services | Demand (Phase 2): events per building by year, and a building by service heat table |
| 3.8: equipment maintenance | Not here. The old equipment inventory was removed and stays removed |
| 3.9: rain plans | Later. The overhaul records rain places, and none has been recorded yet |
| 4.1 to 4.8, 4.10: crew-hours, load, retention, pipeline, first crew chief, chief coverage, report compliance, check-in against hours | Crew (Phase 3), from hours, check-ins, crew rows, reports and trainings |
| 4.3: a table of every member | People, a view of Crew (Phase 4) |
| 4.9: positions filled, interest, people passed over | Later, and partly impossible: an interest row is deleted once the position is filled, so who was passed over isn't kept |
| 4.11: activation status | Not copied. The Secretary dashboard owns the activation rule (`accounts/views.py`), and People links to it. A second copy would be a second answer |
| 5.1, 5.2: top clients, new and returning | Top clients is on Trends. New and returning clients on Demand (Phase 2) |
| 5.3: lead time | Demand (Phase 2) |
| 5.4: request funnel | Demand (Phase 2): what became of the requests for each year's events, with who called them off where the status log says |
| 5.5, 5.6: calendar heatmap, weekday by hour | Demand (Phase 2), as heat tables |
| 5.7: programs and groups | Later. No event is in one yet; the facts already carry both |
| 5.8: survey scores | Demand (Phase 2) |
| 5.9: client data health | Not here. The yearly check of a client's details is the events app's (`events/clients.py`) |
| 6.1, 6.5: film showings, projectionist load | Showings on Demand (Phase 2), projection hours and PIT levels on Crew (Phase 3) |
| 6.2, 6.3: attendance, cost per attendee | Later. Nothing records attendance, and the maintainer chose to add no field for now |
| 7.1: data health page | To check, which grows by what the new pages need (Phase 3) |
| 7.2: term snapshots frozen as PDFs | Later. Every page prints, and the workbook freezes a copy as it was downloaded |
| 10: a nightly fact table | Not needed. `build_facts` loads any span of years in a fixed number of queries, held there by a test, so the figures are always live and there is nothing to keep in step |

## What the data can answer

Measured on a copy of production on 2026-12-14. The counts are kept out of this file.

- **Lead time** (`submitted_on` to `datetime_start`) means something only where the request was recorded before the event. Events imported from the old system carry the import date, so their request is "after" the event. An event recorded after it started has no lead time and is counted as *entered after*, rather than as a negative. No date is written in code: the rule is the same for every year.
- **Hours** go back years; **check-ins** start later; **crew chief rows** go back as far as hours. A few hours rows are impossible (more hours than the event lasted, many times over) and on their own would multiply a year's crew-hours. See C3.
- **Status log** entries before statuses existed carry a day only where one was on record (`StatusChange.known`). Who called an event off (`called_off_by`) is asked when it happens, so it is filled only from then on.
- **Programs, groups, rain places, position interest, new-style survey answers**: none recorded yet.
- **Old survey answers** exist for a small number of events.

## Decisions

Decided by the maintainer on 2026-12-14 unless marked. "Proposed" means this plan chose it.

- **C1. Per-person tables are for everyone who sees analytics** (`analytics.view_analytics`), the maintainer's choice. No new permission.
- **C2. Milestones are a list in the admin** (`analytics.Milestone`: a day, a label, notes), starting empty, the maintainer's choice. They are drawn as a line on every chart whose axis is years or terms.
- **C3. Impossible hours are left out and listed** (proposed). An hours row with more hours than its event lasted plus three days (72 hours, for setup and strike), counted from the event's start and end, is left out of every crew figure, each page says how many, and To check lists them with a link to the event's hours. Counting them would make a year's chart meaningless; changing them would be deciding for someone. A row on an event with no end later than its start is kept. First written as twelve hours; on real rows that left out dozens of ordinary build days (20 to 40 hours on a three-hour show), so it became three days, which leaves out only what nobody could have worked.
- **C4. No new fields** on the events models, the maintainer's choice. What needs one (film attendance, who paid for a rental and what it cost, a buffer, a cancellation reason list) is under Later.
- **C5. Analytics still never reads the ledger.** Views built on Workday lines stay finance's.
- **C6. One copy of each rule** (`analytics/CLAUDE.md`). Activation is the Secretary dashboard's; whose report is owed is `events/reports.py`'s; who counts as crew on an event is hours and check-ins as `events/crew.py` records them. Where a rule exists, analytics calls it or links to it.
- **C7. Whose hours count** (proposed): hours on an event whose kind has `counts_for_activity` on, the box that already says "its hours count toward member activation". An event that was called off but still had crew counts.
- **C8. Heat tables, not new chart types** (proposed). A calendar, weekday by hour, building by service and retention are tables whose cells are shaded by value (`Section.heat`), so they read without colour, print, and download as CSV. Chart.js 2.4, already loaded, draws the bars and lines. No library is added.
- **C9. Pages** (proposed). Two new tabs in the Analytics area: *Demand* and *Crew*, with *People* a view of Crew. Trends gains sections rather than a new page.

## Phases

One at a time, each committed when built (the maintainer's request), each with its tests, its docs and this plan's Progress.

### Phase 1: groundwork, and more on Trends

- `analytics.Milestone` (migration, admin, reversion).
- `static/js/analytics.js`: line charts beside the bars, and a plugin that draws each milestone on a chart of years or terms.
- Trends:
  - **Terms**: events per term by client type, every term of the years asked for, as a stacked chart and a table, with each term against the same term a year earlier.
  - **What the work was worth**: full price, LNL work, charged and covered by SGA as lines over the years, drawn from the Money table.
  - **Full price per event**: for each client type and each event kind, how many, the median, the middle half and the largest, so "what does an average event cost" has an answer that a few big shows don't skew.
- Tests: the term table against invented events, the spread, a milestone on the chart data, the heat shading, the query count holding.

### Phase 2: Demand

A new page, `/db/analytics/demand/`, under `view_analytics`.

- `Section.heat` in finance's report pieces: numeric cells shaded by their share of the section's largest, in the site's chart colour, from a number on the cell, never a written colour. The CSV is unchanged. (Moved here from Phase 1, where nothing used it yet.)

- **Lead time**: requests by how far ahead they came (under a week, one to two weeks, two to four, one to three months, more, entered after), per year, and the share under two weeks by client type. A tile with this year's share under two weeks.
- **New and returning clients** per year: a client is new in the year of its first counted event on file.
- **What became of requests**: for each year's events, held or booked, still not confirmed, declined, and cancelled, split by who called it off where the status log says.
- **The calendar**: the last year asked for, a row per week and a column per weekday, shaded, with the term each week is in.
- **Day and hour**: weekday by start hour, shaded.
- **Busiest moments**: the most events running at once, the days with two or more at once, and for each service how often two or more events needed it at the same time.
- **Buildings**: events per building per year, and building by service, shaded.
- **Films**: events with projection per term, LNL's own and for clients.
- **What clients said**: the survey's average rating per year and how many answered (`events.surveys`).
- Tests for each, including an event entered after it started and an event with no end.

### Phase 3: Crew

A new page, `/db/analytics/crew/`, under `view_analytics`, with a loader (`analytics/crew.py`) that reads hours, check-ins, crew rows, reports and trainings for the years in a fixed number of queries.

- **Crew-hours per term** with the number of people who worked (hours or a check-in) and the median hours per event.
- **How the work is shared**: the share of hours done by the ten people with the most, and people by hours band, per year.
- **Who stays**: retention by the year of a person's first hours, as a heat table of the share still working each year after.
- **The pipeline**: people working for the first time, first-time crew chiefs, and trainings held by type with how many trained, per year; days from first hours to first time as crew chief.
- **Crew chiefs**: held events that need crew with no chief, chiefs per year, events per chief.
- **Reports**: of the reports owed (`events/reports.py`'s rule), how many were written, how long after the event, and how many are still missing.
- **Check-in**: the share of hours that came with a check-in, per year, from when check-in started.
- **Projection**: hours in projection categories and PIT levels earned per year.
- To check: impossible hours rows (C3), and held events that needed crew and had no chief.
- Tests for each, the impossible row rule, the query count.

### Phase 4: People, and crew on Trends

- **People**, a view of the Crew tab: one row per person with hours in the years, their hours, events, times as crew chief, reports written, meetings attended, trainings, first year and last event, with this year against last. A find box, CSV, and names linking to profiles. A link to the Secretary dashboard for activation (C6).
- Trends' tiles gain crew-hours and people who worked, with the same stretch beneath while a year runs.
- Tests, including someone with hours only on a kind that doesn't count for activity.

### Phase 5: filters everywhere, help, and last checks

- The filters the sketch asks for, kept in the address and applied to Trends, Demand and Crew alike: event kind, building, SGA-funded, and program when there are any. Each page says which filters are on.
- Help pages for Demand, Crew and People; the reference page; the area rules.
- Last checks: the whole suite, `check_analytics.py` (no money figure should move), and every analytics page photographed in both modes at both widths.

## Out of scope

- The Workday ledger and everything read from it (C5).
- Activation rules, client checks and anything else another page owns (C6).
- New fields on events (C4).
- Forecasting of any kind (finance's standing rule).

## Later

Each needs the maintainer to ask for it.

- **Film attendance and cost per attendee**: a head count per showing.
- **Rentals: who paid and what it cost**: beside what was charged.
- **Estimates against invoices**, once a buffer is recorded.
- **Programs and groups year on year**, once events are in them.
- **Rain plans used**, once rain places are recorded.
- **Term snapshots**: a stored, dated copy of a term's figures.
- **A cancellation reason list** beside who called it off.

## Progress

- 2026-12-14: plan written from the maintainer's design sketch, against the code on `event-analytics` and a copy of production. Decisions C1, C2 and C4 are the maintainer's.
- **Phase 1 built** (2026-12-14): `analytics.Milestone` (migration analytics 0005, the admin, reversion), drawn by a small Chart.js plugin in `static/js/analytics.js` on every chart of years or terms and named in words in the line under the chart. `metrics.chart_data` now gives one chart for each section that names one, so bars and lines are drawn by one function. Trends gained *Events by term* (by client type, against the same term a year earlier), *Full price per event* (median and quartiles by client type and by kind) and the Money table as lines. Decided while building: the change on a term is given only once it has ended and when the years don't cut it short, as the change column does for years; a term still to come is shown only when something is booked in it; heat tables moved to Phase 2, the first phase that uses them. Checked: tests for each (`analytics.tests.test_trends`), the analytics suite, Trends photographed in both modes at both widths with an invented milestone on a scratch copy.
- **Phase 2 built** (2026-12-14): the Demand page (`analytics/demand.py`, `/db/analytics/demand/`, a tab after Trends) with lead time and short notice, new and returning clients, what became of requests, the calendar, weekday by hour, most at once and the busiest days, buildings and what they book, films by term and the survey; `Section.heat` and `Column.shaded` in finance's report pieces, drawn with five shade classes and no row stripes. Decided while building: films split into movies shown (the kind whose purpose is `movie`) and projection at other events, because on real data LNL's movies aren't ticked as LNL's own, so "LNL's own and for clients" put every showing under clients; a running year's calendar stops at today or its last booked event, not at fifty empty weeks; totals are left out of the shading, so a week's days are shaded against each other; dark mode has stronger shades, since the light steps barely showed on a dark page. Buildings are read as recorded: two spellings of one building, or "not listed", show as rows of their own. Checked: `analytics.tests.test_demand`, the front-end rules, and the page photographed in both modes at both widths on a copy of real rows.
- **Phase 3 built** (2026-12-14): the Crew page (`analytics/crew.py`, `/db/analytics/crew/`, a tab after Demand): crew-hours, people who worked, events with hours and the median hours an event took, by term, as bars with people as a line on a second axis; how the work is shared (hour bands, the share done by the ten with the most); who stays (a heat table of each year's newcomers); the pipeline (first hours, first time as crew chief, days between, people trained by training); crew chiefs (chiefs, events with one, events a chief, held with none); crew chief reports from `events.reports.duties` (owed, written, missing, days to write); hours with a check-in from the first year of check-in; projection hours and PIT levels. To check gained *Hours longer than the event* and *Held events with no crew chief*. `load` reads it all in a fixed number of queries, held there by a test. Decided while building: the impossible-hours margin went from twelve hours to three days (C3); reports owed count only events marked Happened or later, because that is the Hall of Shame's rule, while the analytics facts count a confirmed event that has ended as held. Checked: `analytics.tests.test_crew` and the page photographed in both modes at both widths on a copy of real rows.
- **Phase 4 built** (2026-12-14): *People*, a second view of the Crew tab (`/db/analytics/crew/people/`): one row per person who worked, with hours, events, times as crew chief, reports, meetings attended, trainings received, first year, last day worked and the last two years' hours, names linking to profiles, a find box and its CSV; the Secretary dashboard is linked for people who can change membership (C6). Trends' tiles gained crew-hours and people who worked, with the same stretch of the year before beneath while a year runs (`crew.headline`). Decided while building: a check-in with no hours counts as an event worked, as it does for "people who worked"; the tiles leave out impossible rows like the Crew page. Checked: tests for the table, the tiles, the permissions and the query count, and the page photographed in both modes at both widths on a copy of real rows.
- **Phase 5 built** (2026-12-14): the filters every analytics page shares, kept in the address: kind of event, building, SGA-funded, and program once there are programs. They are applied once, where a page builds its facts, so every table, chart, CSV, To check and the workbook agree; the crew figures keep only rows about the matching events. The title, the printout, the notes and the workbook's Read me say which are on. Decided while building: Rentals, Events and Charges take the filters too, since they read the same facts; a multi-bill's own charges count when its earliest event matches; who stays, the pipeline's firsts and whether a client is new stay about every year on file, because they are about the person or the client, not the event. Help, reference and the plan are up to date. Last checks: the analytics, data, finance and events suites, `check_analytics.py` against the trusted figures, every analytics page photographed in both modes at both widths, and the docs build.
