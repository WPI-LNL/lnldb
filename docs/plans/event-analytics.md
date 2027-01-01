# Analytics

Status: **every phase is built (2026-12-24) and merged into `claudes-plan`: Phase 1 in 1536f8c8, the rest from the branch `analytics-phases` in f14d2cea. The rest waits for the maintainer's review.** `docs/reference/analytics.rst` says how it works today. This file has why it is so, and what each phase asked for before it was built: where the two differ, Progress says what changed. It holds everything from the three earlier plans (see "Where this plan came from").

The real figures, events and clients behind this are in a private addendum, `docs/plans/event-analytics-private.md`, kept out of git through `.git/info/exclude`. The repository is public: nothing from the addendum goes into this file, a migration, a fixture, a test, a commit message or a pull request. A worktree doesn't contain it, so read the main clone's copy. Its phase numbers and decision numbers are those of the earlier versions. Only Phases 4, 8 and 9 below needed it.

## Goal

Officers can open one page and see how LNL is doing: how many events, when, who for, and what they used, this term against the same term last year. They read it from charts, not from tables of figures.

It started with one page and four charts (Phase 1) and grew a set of charts at a time, when the maintainer asked (Phases 2 to 11). So Phase 1 had two jobs: to be useful by itself, and to make the next chart cheap to add.

## Where this plan came from

| When | What | Where it is now |
|---|---|---|
| 2026-12-08 | A one-off script that builds the Treasurer's yearly spreadsheet, and a first plan to make the site do the same | On the maintainer's machine. The addendum says where |
| 2026-12-11 to 13 | That plan, rewritten and built in full (eight phases): client types, charge classification, Trends, Rentals, Events and Charges pages, a To check list, an Excel workbook | `origin/event-analytics`, its own `docs/plans/event-analytics.md`. Decisions A1 to A12 |
| 2026-12-14 | A second plan from an exec design sketch, built in full (five phases): Demand, Crew, People, filters on every page, milestones | `origin/event-analytics`, `docs/plans/analytics-more.md`. Decisions C1 to C9 |
| 2026-12-16 | The restart: the maintainer asked for it to start simple and lead with charts. One page, four charts, the rest a backlog. Finance's part and the past terms were built that day | This file's Phase 1 and decisions D1 to D11 |
| 2026-12-21 | All of the above folded into this file | Here |

The old branch was never merged and never will be (D4). It is a parts bin: see "The old branch".

## Decisions

"Decided" is the maintainer's. "Proposed" means a plan chose it and the maintainer hasn't yet said yes. The A and C numbers are the earlier plans', kept so the addendum and the old branch's code still read.

### How it is built

| # | Decision | |
|---|---|---|
| D1 | **Start simple.** One page and four charts, then add comparisons, breakdowns and charts as they are asked for. No later phase is built until the maintainer asks for it. | Decided 2026-12-16 |
| D2 | **Charts first.** The chart is the page. The figures behind it are one click away under *Show figures*, closed at first, because a chart on a canvas can't be read by a screen reader or copied into a spreadsheet. | Decided 2026-12-16; the fold decided 2026-12-21 |
| D3 | **Terms come from the database.** Analytics asks `events/terms.py` which term a day is in and never holds dates of its own. | Decided 2026-12-16 |
| D4 | **Take parts from the old branch, don't merge it.** | Decided 2026-12-21 |
| D5 | **A new app, `analytics`,** at `/db/analytics/`, with its own area in the top bar. It isn't part of finance, so someone can be given it without being given the books. | Decided 2026-12-11 (A1) |
| D6 | *Changed 2026-12-27: yearly totals are shown to people who can see the books (S3 of `analytics-before-snipe.md`).* **Never the Workday ledger.** Analytics reads events, prices and bills. Margin, payments and funding requests stay finance's. No forecasting (`finance/CLAUDE.md`). | Decided 2026-12-11 (C5) |
| D7 | **One answer for each figure.** Prices come from `finance/activity.py`, client types from `finance.models.client_type_answer`, fiscal years from finance's helpers, projection from `events.models`, terms from `events/terms.py`. Analytics may import events and finance. Nothing imports analytics. Where a rule exists, analytics calls it or links to its page: activation is the Secretary dashboard's, whose report is owed is `events/reports.py`'s, who is crew is `events/crew.py`'s. | Decided 2026-12-11 (A3, A8, C6) |
| D8 | **Finance keeps its two reports about events** (*Student organizations and departments*, *Event activity*). *Event activity* reads the database's terms, so it and the charts put every event in the same term. Whether the charts replace it one day is asked once they cover it. | Decided 2026-12-16, built. Changes A2. Replaced by D18 |
| D18 | **Finance's reports say what money moved or is owed, from the books; analytics' say what LNL did, from events.** *Event activity* and *Student organizations and departments* are analytics' now, and their old addresses go there. Changes D8. | Asked for 2026-12-23, split chosen while building, built |
| D9 | **The Event Production and Projection switch is on the page,** opening on both sides as it does everywhere else. Films are a large share of all events, so without the switch they hide what the event side is doing. | Decided 2026-12-21 |
| D10 | **Real term dates** from WPI's published calendars. Events on a day no term covers have no term, and are still counted by year. | Decided 2026-12-16; loaded back to fall 2016 (`terms.md`) |
| D11 | **The first four charts:** events by term, this term against last year, what people book, who we work for. | Decided 2026-12-16 |
| D12 | **One tab for each topic** as later phases are built (Money, Demand, Crew). Today's page stays as the overview, and each tab loads only its own data. | Decided 2026-12-23, built: Overview, Timing, Clients, Money, Crew and Reports |
| D13 | **Service value opens with the rental fee.** The choice stays, so *Without rental fee* still gives finance's *Event activity* figure. The fee is added only to an event that was charged it: an event on the original 15% discount never was, so it gets none. **Changed 2026-12-31:** the reports open with the fee too and take the same choice, so every page shows one figure, and each heading says *with rental fee* or *without rental fee*. | Decided 2026-12-23, built. Reports follow it from 2026-12-31 |
| D14 | **An event is held once it starts,** here and in finance's reports. | Decided 2026-12-23, built |
| D15 | **Brown is the second series color,** ahead of red, which finance uses for money out. *No term* keeps the quiet gray. | Decided 2026-12-23, built |
| D16 | **The button that applies a filter says *Show*** on every page of the site, held by a test. A button that changes records, such as the ledger's bulk edit, may still say *Apply*. | Decided 2026-12-23, built |
| D17 | **The Clients tile leaves out LNL's own events and events with no client.** By term, the first days of July of the earliest year stay out, and the chart says so. | Decided 2026-12-23, built |

### Rules the later phases keep

| # | Decision | |
|---|---|---|
| A4 | **A client's type has one answer everywhere.** A person can set it by hand on the client, and finance's figures read the same answer as analytics. The type still never decides what a show is charged: `is_sga_funded` does. | Decided 2026-12-11. Built in Phase 4, on the client's category |
| A5 | **Real names never go in a migration.** Migrations seed only generic lists. The real choices (client types, the rules that name an event or a client) are loaded by a command from a private file, on the maintainer's machine and once on production. | Decided 2026-12-11. The command is built (`load_analytics_choices`) and has run only on a copy |
| A6 | **The lists are data:** client types, charge kinds, equipment types and classification rules are rows edited in the admin. Code reads a row's boxes and `purpose`, never its name. | Decided 2026-12-23, built. A client's type is its `ClientCategory` |
| A7 | **Leaving an event out is a question of its kind.** A test, a joke or a placeholder gets a kind with `counts_in_stats` off, by hand, which takes it out of finance's figures too. An analytics exclusion is only for a real event with a charge that makes its price meaningless. | Decided 2026-12-13. The box exists. The exclusion was not built (Phase 8) |
| A10 | **A client type for one event:** an override on the event with a required reason, second in the rule after the "LNL's own" tick. Set by people with site-wide `events.edit_event_fund` or `analytics.edit_analytics`. | Decided 2026-12-13. Built in Phase 4 as a category on the event, on its Billing tab, for `edit_event_fund` only |
| A11 | **Drawing a page never writes.** A line with no classification is classified in memory for the page. Rows are written by a signal, a command, or a person saving. | Finance's rule, kept. The rules' answers are never saved at all, only a person's |
| A12 | **Anything a rule decides, a person can change,** and what a person chose is never overwritten by a rule, a command or a load. | The Treasurer's standing rule |
| C2 | **Milestones are a list in the admin** that starts empty, because the repository is public. | Decided 2026-12-14. Built in Phase 10 |
| C3 | **Impossible hours are left out and listed.** An hours row more than 72 hours longer than its event is left out of every crew figure, and the page says how many. Twelve hours was tried first and left out ordinary build days. | Decided 2026-12-23. Built in Phase 7. The *To check* report lists them |
| C4 | **No new fields on events** for analytics. What needs one (film attendance, who paid for a rental, a quote's buffer, a list of reasons for calling off) waits to be asked for. | Decided 2026-12-14 |
| C7 | **Whose hours count:** hours on an event whose kind has `counts_for_activity` on. An event that was called off but still had crew counts. | Decided 2026-12-23. Built in Phase 7 |
| C8 | **Grids are heatmap charts,** drawn with a chart library, not shaded tables: weekday by hour, week of term and who stays. Each keeps *Show figures* and its CSV like any other chart (D2), so it can still be read aloud and copied. The library is self-hosted in `static/vendor/` and loaded only on the tabs that draw a grid. The site's Chart.js is 2.4, so check what works beside it before choosing. | Decided 2026-12-23, in place of shaded tables. Built in Phase 2 with the site's own Chart.js and no new library, because none works beside it |
| | **Who sees and who edits:** the Officer group, the same people who read finance's reports. Events not confirmed yet are left out by default. | Decided 2026-12-13, built |

## What the code gives you today

Checked on 2026-12-21, on 2026-12-22 after the second deep review, and on 2026-12-24 during the third. **Check a name before relying on it.**

| What | Where | Note |
|---|---|---|
| The app | `analytics/`, since Phase 1 | A module for each tab (`overview.py`, `timing.py`, `clients.py`, `money.py`, `crew.py`) with its own `CHARTS`. `charts.py` has what they share, `views.py` the one view. `docs/reference/analytics.rst` says how to add a chart, a tab or a report |
| Terms | `events/terms.py`: `term_for(day)`, `periods()`, `all_terms()`, `year_before(period)`, `same_point(period, day, other)`, `days_of(code)`, `finder()` | A `Period` has `first` and `last` (the days it counts), `classes_start`, `classes_end`, `code`, `term`, `year`. `weeks_in(period)` and `week_of(period, day)` give the week of the term. `finder()` places many days with the terms worked out once |
| Terms of a fiscal year | `finance.activity.terms_in(fiscal_years)` | Each term whole, in the fiscal year its classes start in. Finance's report and the charts both call it |
| Every event that ran, priced | `finance.activity.load_work(first, last, today)` returns `Work` rows: `event`, `day`, `client`, `client_type`, `lines`, `value`, `full_price`, `charged`, `value_in(category)` | Leaves out tests, called-off events and anything still to come. `billed=False` skips working out what each event was billed, which the charts don't need, `costs=False` the hired gear and one-off charges, `priced=False` the prices too (for shows that are only counted), `booked=True` loads what those booked, `clients=False` leaves out who they were for, `filters=` narrows the shows and `related=` loads more with each show. It is built on `priced_shows` and `Prices` |
| Events still to come | `finance.activity.load_coming(states, today)` | The same `Work` rows, for the first chart's *Still to come* |
| Charges | `analytics/charges.py`: `load(first, last, narrowed)`, `for_page(ask)` | Every sub-rental, one-off, multi-bill charge and priced pull list line, each with what it was for |
| Client type | `finance.models.client_type_answer(event)` says the group, whether it is an outside client and where the answer came from; `client_type_for(event)` only the group, one of `finance.models.ClientType` | LNL's own tick, then a category set on the event with a reason, then the client's category (`ClientCategory.counts_as`), then the event's Workday fund, then the client's |
| Fiscal years | `finance.models.fiscal_year_for`, `fiscal_year_bounds`, `started_between` | The start month is a setting the Treasurer edits |
| Projection | `events.models.HAS_PROJECTION`, `projection_q(choice)`, `projection_filter`, `events_with_projection(ids)` | An event is Projection's when its kind is a film, never by a booked service (`docs/plans/projection-by-kind.md`) |
| Who may see an event | `events.visibility.visible_to(user, events)` | Never read the visibility fields yourself |
| Which events count | `EventKind.counts_in_stats`; `events.states.WENT_AHEAD`, `NOT_OFF` | |
| Gear rented out | `EventKind.priced_by_gear`, `Event2019.gear_total`, already in `Work.full_price` | Old years have one-off charges instead |
| Crew | `Position` (one row per person and department, `tier`), `Hours`, check-ins, `events/crew.py` | Read the tier and the department, never the free-text role |
| Vendors | Gone (events 0084) | Analytics has no vendor |
| Report tables and CSV | `finance.reports`: `Column`, `Row`, `Section`, `Stat`, `Report`, `as_csv`, `csv_cell` | The tables are drawn by `site_tmpl/partials/_report_tables.html`, for finance and analytics |
| Charts | Chart.js 2.4, `static/js/Chart.bundle.min.js`; `lnlThemeCharts()` in `lnl.js`; `--lnl-chart-1` to `-8` and `--lnl-chart-quiet` in `lnl-theme.css`; `static/js/charts.js` is finance's dashboard and `static/js/analytics.js` analytics' charts | The page that draws loads Chart.js itself, with `defer` |
| A permission with no table | `data.models.GlobalPerms` | The pattern `analytics.models.Analytics` follows |
| Giving a permission to a group | `accounts/migrations/0028_radio_permissions.py`, and `fixtures/groups.json` for a new install | Permissions go on the Officer group (`deploy.md`). The migrations are collapsed before the deploy, so follow the pattern in use and don't invent one |
| Menus | `Area(...)` in `data/navigation.py` | The navigation tests open every link with exactly its permission |
| A list of things as rows of data | `events/lists.py`, `LISTS` | The model for `CHARTS` |
| Query count test | `assertQueriesHold` in `data/tests/util.py` | |

## Rules for the app

These are in `analytics/CLAUDE.md`, which has the current wording.

- **The ledger only as yearly totals** (D6, as S3 of `analytics-before-snipe.md` changed it). No Workday lines, entries, encumbrances or funding requests.
- **One answer for each figure** (D7). Never write a second copy of a rule finance or events already has.
- **Nothing imports analytics.** Where events has to tell analytics something, it sends a signal and analytics listens.
- **Drawing a page never writes** (A11), and **a person's choice is never overwritten** (A12).
- **Read a list's boxes and `purpose`, never its name** (A6).
- **No real names in the repository** (A5). Tests and docs use invented names and figures.
- **Totals count every event. Anything that names an event or a client counts only what `visible_to` returns for the reader,** and says how many it left out without naming them.
- **A new chart is a function and a row in its tab's `CHARTS`,** never a view, a template or a script of its own.

## How a chart is made

This is what makes the next chart cheap. Each tab's module holds one list, `CHARTS`, as `events/lists.py` does for the event lists:

- **A chart is one function and one row in `CHARTS`.** The row has a key, a title and the function. The function takes what the tab loaded and what the page was asked for, and returns the labels, the series, the unit (a count, dollars or a percent) and the shape (stacked bars, lines, horizontal bars, ranges or a heatmap).
- **Everything else follows from that answer:** the drawing, the *Show figures* table, the CSV and the empty state. A new chart needs no template, script or view of its own.
- **The tests loop over `CHARTS`,** so a new chart is checked for an empty database, for invented data and for the number of queries without anyone writing that test again. A chart still gets one test of its own for the sums it does.

The first chart has three choices of what it counts, and *Years* and *Still to come* beside them. Another thing to count is a row in `COUNTS` (`charts.py`) and another way to split it a row in `SPLITS` (`overview.py`). Another *Per* needs its columns worked out in `charts.columns`:

| Choice | Today | Could be added |
|---|---|---|
| **Count** | Events, service value | Full price, charged, crew-hours |
| **Split by** | Kind of event, client type, service | Building, SGA-funded, program |
| **Per** | Term, fiscal year | Week of term, month |

An event can use several services, so counting events by service counts some of them more than once. A breakdown says whether its groups overlap. Those that do are drawn as lines and never stacked, because a stack would add up to more events than there were. Service value by service does add up, so it is stacked.

### Rules for every chart

- One chart answers one question, and its title is that question or its answer in plain words.
- Stacked bars for parts of a whole, lines for one stretch of time against another, horizontal bars for a ranking. Doughnuts stay on finance's dashboard: they can't show a change.
- At most six series, except in a heatmap. The rest are *Other*.
- Colors are `--lnl-chart-*`. Purple is Projection and films only (`DESIGN.md`, "The Purple Is Taken Rule"). *Not classified* and *No term* are gray. The legend and the table name everything, so color is never alone.
- Chart.js 2.4 draws them. No library is added.
- A figure that covers part of a term or a year says so ("B26 so far"). The tiles and *What people book* compare it with the same dates of last year. Charts of terms or years show it beside whole ones, which is why it is labeled.
- Money follows the site's rule: below zero in parentheses, `$0` for zero, `?` for not known, a gray dash for doesn't apply.
- No chart names an event.

### Terms and fiscal years

A fiscal year starts on July 1, and E-Term 1 counts until the day before E-Term 2 begins, a few days into July. A chart cut by term takes whole terms, each in the fiscal year its classes start in, so a fiscal year reads E2, A, B, C, D, E1 and no term is split. A chart cut by year goes by the fiscal year as finance does. The two can differ by the few events in those days, and the note under the chart says so. This is how finance's *Event activity* already works.

An event on a day no term covers goes in a gray *No term* bar. Nothing is guessed (T4 in `terms.md`).

## Phase 1: one page, four charts

Read `PRODUCT.md`, `DESIGN.md`, `docs/develop/front-end.rst`, `finance/CLAUDE.md`, `events/CLAUDE.md` and `data/CLAUDE.md` first. It was built on the branch `analytics`, off `claudes-plan` after `deep-review` was merged into it (decided 2026-12-21).

### Already built (2026-12-16)

- The past terms: `events/data/wpi_terms.csv` (A16 on) and `manage.py load_terms`.
- Finance's *Event activity* by term reads `events/terms.py`. Its fixed term dates are gone. `year_before` and `same_point` were added for it.

### 1. The terms' last helper

`events/terms.py` gains the week of the term a day is in, with tests. Weeks run Monday to Sunday, and the week classes start in is week 1. The days a term counts before week 1 are one step, *Before classes*, and the days after the week classes end in are one step, *After classes* (decided 2026-12-21), so orientation and a winter break each show as a step and not as a run of empty weeks.

Lift "the terms of a fiscal year" out of `finance.reports._trend_periods` into one function that finance's report and the charts both call.

### 2. The app

- `analytics`: registered in `INSTALLED_APPS`, mounted at `^db/analytics/` with namespace `analytics`, with a module docstring on every file.
- One permission, `analytics.view_analytics` ("See analytics"), on a model with no table, as `data.GlobalPerms` holds `data.search`. A migration gives it to the Officer group, written like `accounts/migrations/0028_radio_permissions.py` (it makes the permission row itself, and reversing leaves the grant alone), and `fixtures/groups.json` gives it on a new install. There is nothing to edit yet, so there is no second permission.
- No other tables.
- An *Analytics* area in `data/navigation.py`, one tab, under `view_analytics`. A new icon needs `tools/icon_font.py` run (root `CLAUDE.md`).

### 3. The data

Use `finance.activity.load_work`. Give it a way to skip working out what each event was billed (the charts don't use `Work.billed`), and leave finance's own callers as they are. Load the events once for the page and pass the same list to every chart.

- The kind of each event has to come with the load, not a query per event.
- The partition switch filters the loaded events with one call to `events_with_projection`. (Since the second deep review it is a filter on the load itself, `HAS_PROJECTION`, so the other side's shows are never loaded.)
- The client chart keeps only events `visible_to` returns, found with one query over the loaded ids.

### 4. The page

`/db/analytics/`, extending `base_admin.html` and filling its blocks. The header's filters hold the years (the last three fiscal years at first) and the partition switch (`lnl-partition`). Every choice is kept in the address, so a view can be bookmarked or sent.

Across the top are three tiles (`lnl-stat`): events, service value and clients this fiscal year so far, each with the same days of last year under it. Then the charts:

1. **Events by term.** The large one, with the three choices above. It opens as events, by kind, per term.
2. **This term against last year.** Events so far, adding up week by week through the term, this year's line over last year's. It opens on the term that is on, and any term with a year before it can be picked. Last year's line runs its whole term. This year's stops at today.
3. **What people book.** Events using each service, this fiscal year beside last, as horizontal bars. While the year runs, both cover the same days.
4. **Who we work for.** The ten clients with the most events this fiscal year, as horizontal bars. LNL's own events are left out.

Each chart is a card: the title, the canvas, a line saying what it covers, and *Show figures* (a `<details>` with an `lnl-table` of the same answer and a CSV link). An empty answer shows a few words in place of the canvas.

`static/js/analytics.js` is one function that draws any chart from its answer (passed with `json_script`), in the site's colors in both modes, redrawn when the color mode changes. Take the old branch's file and cut it down to bars, lines and horizontal bars. The script tag has `defer`, and so does Chart.js where the page loads it.

The CSV is written from the same answer, every cell through `finance.reports.csv_cell`.

### Done when

- **Tests:** 403 without the permission; the navigation tests; an empty database; each choice changing the figures; the gray *No term* and *Not classified*; a hidden event counted in a total and missing from the client chart; a term compared with one that started on another day; the week-of-term helper at both ends of a term; the query count holding as events are added, for the page and for `load_work` without bills. For finance's report: the view by year unchanged, and the view by term agreeing with the first chart. The front-end tests (no written color, no px font size, no hand-made header, `defer`).
- **Checks:** the `check-page` skill on the page in light and dark mode at desktop and phone width, on invented data. The `check-migration` skill on the permission's migration, forward and back, on MySQL too.
- **Docs:** `docs/reference/analytics.rst` (short, with "how to add a chart"), a help page in `docs/help/`, the app in `docs/develop/architecture.rst` (it depends on events and finance, never the reverse), the app list in the root `CLAUDE.md`, `analytics/CLAUDE.md`, and this plan's Progress.

Then stop for review, with the uncommitted diff and a proposed commit message. The maintainer uses it for a while before choosing what comes next.

## Later phases

All are built. Each keeps what it asked for beforehand, so what a phase *needs* or *adds* below is the plan and not always what is there: Progress says how it was built. "Port from" names the file on the old branch it was written from.

### Phase 2: when we're busy

**Built 2026-12-23,** as the *Timing* tab. The heatmaps are drawn by the Chart.js the site already has (stacked bars), so no library was added after all.

- **Shows:** each term by week of term as a shaded grid; weekday by start hour; how far ahead events are asked for (under a week, one to two weeks, two to four, one to three months, more, entered after) and the share at short notice; the most events running at once.
- **Needs:** nothing new in the database. A heatmap piece and its library (C8), shared with Phase 7: colors from the theme's tokens, in light and dark mode.
- **Learned:** an event recorded after it started has no notice time, so show it apart, never as a negative. Events brought in from the old system carry the day they were brought in. Leave totals out of the heatmap's colors. A running year's calendar stops at today or its last booked event.
- **Port from:** `analytics/demand.py`, `analytics/tests/test_demand.py`.

### Phase 3: what's coming

**Built 2026-12-24,** on the Overview tab's first chart.

- **Shows:** booked events as a lighter part of each bar, and a tick for events not confirmed yet (off by default).
- **Needs:** events that are confirmed and not yet held, which `load_work` leaves out. Stages: Held (Happened, Reviewed, Closed), Booked (Confirmed), Not confirmed (Expected, Requested, Accepted).
- **Learned:** a confirmed event that has ended counts as held, because the scheduled job that marks it may not have run. A past event still not confirmed is a data problem, not an event.
- **Port from:** `analytics/facts.py` (`build_facts`, `counted`).

### Phase 4: client types

**Built 2026-12-24,** on the client categories the site already had, so the `ClientType` list and the fields below were never added. See Progress for what that changed.

It also takes LNL itself out of *Who we work for*: its events aren't ticked *LNL's own*, and the type set on the client is the fix chosen on 2026-12-23. Until somebody puts LNL's client in the category *LNL itself*, the bar stays.

The one phase that changes events and finance. It moves finance's figures, so read `docs/plans/events-overhaul-dependencies.md` first and report what moved.

- **Shows:** *Not classified* shrinks, and departments split from outside clients.
- **Adds, in `events`:** a `ClientType` list edited in the admin (name, order, active, the group it belongs to, a `purpose`), seeded with Student organization, Department, External, LNL's own and Can't be placed; `Organization.client_type` and `client_type_source` (empty, `hand` or `loaded`); `BaseEvent.client_type_override` and `client_type_reason` (A10). Finance's enum stays as the fixed groups its sums depend on.
- **The rule,** one function in finance that also says where the answer came from: the "LNL's own" tick; the event's override; a type set on the client; the event's Workday fund; the client's fund; otherwise not classified. A type on the client comes before the funds on purpose: a client can have the student org fund on file and still be a department, and the fund is copied onto its events.
- **Who:** a second permission, `analytics.edit_analytics`, for the Officer group. A client's type is set on the client's page, site-wide only, so a client's own people can never set it. The client's own form never offers the field. `finance.models.changes_client_type` lets any fund onto a client that has a type.
- **The real types** are loaded by `manage.py load_analytics_choices <file>` from the private file (A5): by the client's exact name, marked `loaded`, never over a `hand` choice, safe to run twice, reporting what it skipped.
- **Decide in `events/copying.py`:** a copy keeps the override and its reason.
- **Before the migrations:** a development database that ran the old branch has columns with these same names. Repair it first (see "The old branch").
- **Port from:** `events/migrations/0060` to `0062` (read them, write new ones), `finance/models/vocabularies.py` (`client_type_answer`), `events/clients.py`, `analytics/editing.py` (the Clients page), `events/tests/test_client_types.py`.

### Phase 5: who for, over time

**Built 2026-12-24,** as the *Clients* tab.

- **Shows:** new and returning clients per year, each client year by year, events per building and what each building books.
- **Needs:** nothing new.
- **Learned:** a client is new in the year of its first event on file. Building names are as recorded, misspellings included.
- **Port from:** `analytics/demand.py`.

### Phase 6: money

**Built 2026-12-23,** as the first tab of its own (D12). See Progress for where it differs from what follows.

- **Shows:** what the work was worth, what was charged and what SGA covered, as lines over the years; the typical event by client type and by kind (how many, the median, the middle half, the largest).
- **What the work was worth** is service value with the rental fee, as on the first page (D13), so hired-in gear at cost and one-off charges are out of it. What was charged has both in it, so the page has to say that the two lines don't cover the same things. Decided 2026-12-23.
- **Needs:** `Work.value`, `Work.rental_fee` and `Work.charged`, which exist.
- **Learned:** use prices, not bills, so a mistyped bill can't bend a year. Use medians, because a few large shows pull an average. Read a frozen price first, which `finance/activity.py` already does. `cost_total_pre_sga` leaves rentals out of an event on the old discount system and `Work.full_price` adds them back: say which the chart uses.
- **Port from:** `analytics/metrics.py`, `analytics/tests/test_trends.py`.

### Phase 7: crew

**Built 2026-12-24,** as the *Crew* tab. See Progress for what was left out.

- **Shows:** crew-hours and people who worked by term; how the work is shared (hour bands, the share done by the ten with the most); who stays, as a heatmap by the year of someone's first hours; people working for the first time and first-time crew chiefs; held events that needed crew and had no chief; crew chief reports owed, written and missing; projection hours.
- **Needs:** hours, check-ins, `Position` rows by tier and department, reports and trainings, loaded in a fixed number of queries.
- **Rules:** C3 and C7. Reports owed come from `events.reports`. Activation is never copied: link to the Secretary dashboard. A check-in with no hours counts as an event worked. No table of people by name (see "Not planned").
- **Port from:** `analytics/crew.py`, `analytics/tests/test_crew.py`. It was written before `Position` took its present shape, so check every read of the crew.

### Phase 8: hired-in gear, and buy or rent

**Built 2026-12-24,** on the *Money* tab. See Progress for what is simpler than what follows.

By far the largest piece. Needs the addendum.

- **Shows:** rented-in spend by equipment type and year; transport, LNL's rental fee, LNL gear rented out and film rights by year; buy or rent for each equipment type (average yearly rental spend beside a typed purchase price, yearly upkeep and the share a purchase would replace, giving the payback in years).
- **A charge line** is anything on an event or a bill that is not a service or an extra: `events.Rental` rows, `events.EventArbitrary` one-offs, `finance.MultiBillingCharge` rows, the worked-out rental fee (shown as a line, never saved as one), and since the Rental kind, a pull list's priced lines. A multi-bill's charge counts once, in the fiscal year of the bill's earliest event.
- **Adds, in `analytics`,** each registered with reversion: `ChargeKind` (boxes `pass_through`, `takes_equipment_type`, a `purpose`), `EquipmentType` (with `purchase_price`, `yearly_upkeep`, `replace_share`), `ClassificationRule` (priority, a pattern on the item's or the event's name, an amount range, the source, an event kind, and what it decides), `ChargeClassification` (one per line, `auto`, `reviewed` or `hand`), `ChargeSplit`, and `EventExclusion` (A7). No vendor.
- **Rules are rows,** so the Treasurer adds one without a code push. The generic ones (words any club would use, an amount below zero is a credit) are seeded. One that names a real event or client is loaded from the private file. A line on an event whose kind has `priced_by_gear` is LNL gear rented out by its kind, with no word matching.
- **Mixed packages are never split by guessing.** They stay "needs a split" until someone types the breakdown. Splits that don't add up warn and save with a reason.
- **Pages,** under `edit_analytics`: lines to review (accept, change or split), the rules with a preview that writes nothing, equipment prices, and a short list of what to check.
- **Commands:** `classify_charges [--all] [--dry-run]`, which never touches a `hand` or `reviewed` row.
- **Events can't import analytics,** so copying an event sends a signal for each copied line, and a copy keeps a person's classification.
- **Port from:** `analytics/models.py`, `classify.py`, `signals.py`, `editing.py`, `quality.py`, migrations `0003` and `0004` (the seeds), and their tests.

### Phase 9: the yearly workbook

**Built 2026-12-24,** on the Reports tab. Its sheets are Summary, Buy or rent, Read me, Events, Charges, Services and Clients. The check was run once by a script, and `tools/checks/check_analytics.py` was not made.

- **Shows:** the Treasurer's spreadsheet, made by the site: Trends, Rentals & ROI and Read me, then data sheets (Clients, Events, Charges, Services, Extras). Summaries are formulas over the data sheets (`SUMIFS`, `COUNTIFS`, `INDEX` with `MATCH`), so the Treasurer can still try things in Excel. `openpyxl` is already a dependency.
- **Needs:** Phases 4, 6 and 8.
- **The check:** `tools/checks/check_analytics.py` compares the site's figures with the ones in the addendum, on a copy. The old branch matched all of them to the cent. Those figures were measured on a copy of production from before the overhaul, so a difference today can be right: find the cause of each and report it, and let the maintainer decide.
- **Port from:** `analytics/spreadsheet.py`, `tools/checks/check_analytics.py`, `analytics/tests/test_spreadsheet.py`.

### Phase 10: milestones

**Built 2026-12-24.**

- **Shows:** a line on every chart of years or terms for a day that matters, such as a new price list, named in words under the chart.
- **Adds:** `analytics.Milestone` (a day, a label, notes), edited in the admin, registered with reversion, starting empty (C2).
- **Port from:** `analytics/migrations/0005_milestones.py`, the plugin in `static/js/analytics.js`.

### Phase 11: filters on every chart

**Built 2026-12-24.**

Asked back into the plan on 2026-12-21.

- **Shows:** every chart cut down to one building, or to SGA-funded events or the rest, beside the years and the partition switch. Each choice is kept in the address like the others.
- **Needs:** nothing new for building and SGA-funded. A filter by program waits until events are in programs (see below).
- **Learned:** building names are as recorded, misspellings included. A filter cuts the loaded events once, before any chart sees them, so no chart knows about it.
- **Port from:** the filter bar of `analytics/reports.py` and its tests.

### Waiting on data that doesn't exist yet

Programs and groups year on year (no event is in a program yet), rain plans used, film attendance and cost per head, a quote against its invoice, a list of reasons for calling off (C4).

### Not planned

Ask for these. They were built on the old branch and left out of the restart.

- A table of people by name (hours, events, times as chief). Decided on 2026-12-14 to be open to everyone with `view_analytics`, then left out on 2026-12-16. Built on 2026-12-29 as the *People* report, behind a permission of its own (`analytics-explore.md`, Phase 5).
- A page of every event and a page of every charge. The charges have one since Phase 8, for whoever may sort them (*Sort the charges*, *Every charge*), and the yearly workbook has a row for each event and charge.

## The old branch

`origin/event-analytics`, last commit b5054b19 (2026-12-14), branched from an early `events-overhaul`. It has about 5,000 lines of Python in `analytics/` besides its tests. Its figures were checked against the Treasurer's spreadsheet and matched to the cent.

Why not merge it:

- **It is the opposite of D1 and D2:** many pages of tables with charts above some of them.
- **It conflicts.** A trial merge into `claudes-plan` on 2026-12-16 stopped on 16 files, among them `events/models.py`, `finance/activity.py` and the event pages. It has only got further away since.
- **Its migrations clash.** It has events 0060 to 0062, and `claudes-plan` has committed others with those numbers.
- **Its rules are out of date:** fixed term dates in `data/terms.py`, vendors, prices without gear rented out, projection by service, British spellings.

How to use it:

- `git show origin/event-analytics:<path>` reads a file without switching branches. Its `docs/reference/analytics.rst` explains every part.
- Port a part by reading it and writing it against today's code, with its tests. Don't cherry-pick: each commit touches files that have since changed.
- Never reuse one of its migrations as it is. Write a new one, numbered after the last one here.
- **Don't delete the branch** until the maintainer says so. It is the only copy of what was left out: what "Not planned" lists, and what each phase's Progress says was not built.

### A development database that ran the old branch

Such a database still has the old tables and columns. Two of the columns (`events_organization.client_type_source` and `events_baseevent.client_type_reason`) can't be empty and have no default, so **saving a new client or a new event fails** with `NOT NULL constraint failed`. Production and a fresh install are not affected. The maintainer's main development database was repaired on 2026-12-16. Older copies may not be.

To repair one, work on a backup first, and check that nobody typed anything into those tables. Drop `client_type_id` and `client_type_source` from `events_organization`, and `client_type_override_id` and `client_type_reason` from `events_baseevent`, with their indexes. Drop the `analytics_*` tables and `events_clienttype`. Delete the `django_migrations` rows for the app `analytics` and for events `0060_client_types`, `0061_seed_client_types` and `0062_event_client_type_override`. Do it before analytics' own first migration, or Django takes the old rows to mean it has already run. It is a repair of one machine's file, done by hand or with a scratch script, never a migration in the repository.

## Out of scope

- The Workday ledger, and forecasting of any kind (D6).
- Changing how events are priced, billed or given a term. Analytics only reads them.
- Correcting a wrong bill. The Treasurer does that on the Billing page.
- The finance dashboard and finance's other reports.
- The equipment LNL owns. The old inventory is gone and stays gone.

## Open questions

None for Phase 1. The maintainer answered these on 2026-12-21: the figures fold under each chart, closed (D2); the partition switch is on the page and opens on both (D9); *Before classes* and *After classes* are one step each; the old branch gives parts and is never merged (D4); filters come back as Phase 11 and the rest of "Not planned" stays out; Phase 1's figures are checked against finance's *Event activity* report, and the addendum's figures are left for Phase 9.

On 2026-12-23 the maintainer answered the rest: D12 to D17, A6, C3, C7 and C8, what *worth* means on the Money tab, and Phase 6 as the next phase. Nothing is still proposed.

What the maintainer has to do by hand, on each database, once this is deployed:

- Run `manage.py load_analytics_choices <file>` with the private file, with `--dry-run` first (A5).
- Put LNL's own client in the category *LNL itself*, on its page.
- Give the few events that shouldn't count a kind with `counts_in_stats` off (A7).
- Type in prices for *Buy or rent* and the days for milestones, in the admin.
- Go through *Sort the charges*.

## Progress

- 2026-12-08: first draft, for production's code, kept outside the repository.
- 2026-12-11: rewritten for `events-overhaul` and added to `docs/plans/`.
- 2026-12-12 to 2026-12-14: that version, and `analytics-more.md` after it, built in full on `event-analytics`. Not merged.
- 2026-12-16: rewritten for `claudes-plan`, smaller and with charts first, at the maintainer's request. The maintainer decided D8, D10 and D11.
- 2026-12-16: **finance's part of Phase 1 built.** *Event activity* by term reads `events/terms.py` (each term whole, in the fiscal year its classes start in; *No term* for days no term covers; the change from the same term a year before, up to the same point in it). `finance/activity.py`'s fixed term dates are gone. Memo matching reads a term code's days from the typed-in terms, with its months kept for years not typed in. `events/terms.py` gained `year_before` and `same_point`.
- 2026-12-16: **the past terms are in** (`events/data/wpi_terms.csv`, A16 to E2-28, loaded by `manage.py load_terms`; see `terms.md`).
- 2026-12-21: the three plans made one, at the maintainer's request, and checked against the code. What changed: the later phases carry what the old plans and the old build learned, so the old branch's plans are no longer needed to build them; the permission goes to the Officer group by name (`deploy.md`; on real rows it is the same group as before); Chart.js is loaded by the page once `deep-review` merges; `assertQueriesHold` is the query test once it does; projection is by kind; no vendor. Nothing built.
- 2026-12-21: the maintainer answered the open questions (see "Open questions"), and Phase 1 was started on the branch `analytics`.
- 2026-12-21: **Phase 1 built**, in four stages with a commit each, on `analytics`.
  - Stage 1: `events.terms.weeks_in` and `week_of`; `finance.activity.terms_in`, which finance's *Event activity* report now calls. Its figures did not move.
  - Stage 2: the app, `analytics.view_analytics` on a model with no table, the migration that gives it to the Officer group, `fixtures/groups.json`, and the *Analytics* area in the top bar.
  - Stage 3: `analytics/charts.py` with `CHARTS` and the four charts; `load_work(billed=False, related=...)`.
  - Stage 4: the page, `static/js/analytics.js`, *Show figures* and the CSV.
  - Decided while building: the *Years* choice is how many fiscal years the first chart covers (3, 5 or 10), since the other three charts are this year against last by definition. The term picker offers every term that has begun, and a term with none typed in a year before draws one line and says so. *Who we work for* asks which events the reader may see only for this fiscal year's events, in one query. The series of a split are colored in order of size, so a kind's color can change when the choices do; the legend and the table name each one. Last year's line and last year's bars are gray, so this year's stands out.
  - Checked: the app's tests (31) and the site's shared tests; the page in light and dark mode at desktop and phone width on a copy of the maintainer's database; the migration forward, back and forward again on an empty database, a copy with rows and MariaDB. The migration checker warns that 0001 holds a model and a data step together: the model has no table, so there is no table change for MySQL to be unable to undo. Rolling back leaves the grant in place on purpose, as `accounts` 0028 does.
  - Reviewed by five readers, each finding checked by a second, and six fixed: a followed term older than the years shown was not loaded; *Other* counted an event once for each small service it booked; the client chart said only *No events* when every event was hidden from the reader; a long client name ran off the chart; a legend swatch went gray when its first bar was a *No term* one; and the note under a chart by term now says a few days of July count in the E-Term before. Left as designed at the time: one load for the whole page, so following an old term loaded back to it. The second deep review changed that (see below).
  - To do on a database that predates this: run `manage.py migrate`, and `manage.py load_terms` if the past terms aren't in it, or every past event lands in *No term*.
  - Follow-ups, not built: a client named for LNL itself whose events aren't ticked *LNL's own* shows in *Who we work for* (data to tidy, or Phase 4). A long client name is cut short on a phone's chart; the table under it has it whole.
- 2026-12-22: **Phase 1 went through the second deep review** (`deep-review-2026-12-21-2.md`, on the branch of that name, off `analytics`). What it changed here:
  - Migration `0002_drop_old_branch_permissions` removes the permissions the old branch left in a development database that ran it. Its `view_analytics` sat on another model, so 0001 made a second one and the page failed for everyone but a superuser there. The old grants go with them and are not moved (D5). A database that never ran the old branch has nothing to remove.
  - The page loads only the days a chart reads (`charts.stretches`): last fiscal year and this one, the older years asked for, and the two terms of the second chart where those are older still. Following an old term no longer loads every year since.
  - Shows older than last fiscal year are loaded without their prices (`load_work(priced=False)`, `Work.lines` is None) unless the first chart counts service value or is split by service. A `Split` says `priced`. Hired gear and one-off charges are never loaded (`costs=False`), and the Projection switch is a filter on the load.
  - One chart's CSV loads the older years only for a chart marked `all_years` in `CHARTS`.
  - In a chart of lines each series has its own shape of point, and the *No term* column stands apart in gray. Gray is its own token, `--lnl-chart-quiet`, darker on a dark page. `COLORS` was put in a new order, with the four that stand out most on white first.
  - Each chart's card has the id `chart-<key>`, and its own form comes back to it.
  - The app's tests are 45.
  - Docs: the help page explains *so far*, *Other*, *Nothing booked*, *Before classes* and *After classes* and why the *Clients* tile is smaller than it looks; `DESIGN.md` has the chart colors; "No kind" is gone, since every event has a kind.
- 2026-12-23: at the maintainer's request, notes at the foot of the page saying how service value is worked out (finance's own note, drawn by the shared `partials/_notes.html`), and a page choice that adds LNL's rental fee to service value or leaves it out. It opened without the fee at first (changed the same day, D13).
- 2026-12-23: the maintainer answered every question still open (see "Open questions"). D13, D15 and D16 were built the same day, and Phase 6 after them. So was a second menu on the term chart, now *One term against another*: any two terms, or one alone. The page's menus change it as soon as one is picked, with no button, as the clients page's do.
- 2026-12-23: **Phase 6 built,** with its layout planned first and agreed with the maintainer.
  - *Analytics* has two tabs, *Overview* and *Money* (`/db/analytics/money/`, `analytics/money.py`), drawn by one template and one view function.
  - One stacked bar for each year, *Charged* and *SGA-funded, not charged*, in place of three lines. `Work.charged` has hired-in gear in it and service value doesn't, so lines of the two would have misled. The parts are both service value and add up to it.
  - The typical event is a range: the middle half as a bar and the median as a mark, with the count and the largest in the table. Chart.js 2.4 has no floating bars, so each is stacked on a clear one. A group with fewer than five priced events has no bar, and an event with nothing priced is left out and counted.
  - *Years* moved from the top of *Overview* to the one chart it changes. On *Money* it is at the top, because it changes both.
  - Not ported from the old branch: full price for each event. The tab is about LNL's own work only.
- 2026-12-23: the maintainer asked for every remaining phase, a reports section and a split between finance's reports and analytics, built overnight on `analytics-phases` with a commit after each.
- 2026-12-23: **Phase 2 built,** the *Timing* tab: busy weeks and starting hours as heatmaps, notice, and days with events at once. The app became a module for each tab with one view and one template, and `test_tabs.py` checks every tab and chart. A heatmap is stacked bars in the site's own Chart.js, because the libraries that draw one need a newer Chart.js that can't share a page with it (C8 expected a new library).
- 2026-12-24: **Phase 3 built.** *Still to come* on the first chart: booked events as one paler part of each bar, whatever the split (a paler shade of every group would have doubled the legend), and the ones not confirmed yet when asked for. A term with only bookings gets a column, *C27 to come*. `finance.activity.load_coming` reads them; the tiles and every other chart still count held events only. A past event nobody confirmed is a data problem and is on no chart.
- 2026-12-24: **Phase 5 built,** the *Clients* tab: new and returning clients, the busiest clients year by year as a heatmap, events per building beside last year, and what each building books. Only the heatmap of clients names anyone, and it follows the same rule as *Who we work for*.
- 2026-12-24: **Phases 10 and 11 built** together. *Building* and *Funding* are at the top of every tab and are filters on the load. `Milestone` (migration 0003) is edited in the admin, and each chart of terms or years marks it with a numbered dashed line, named in the words under the chart.
- 2026-12-24: **Phase 7 built,** the *Crew* tab: hours by department or people by term, how the work is shared, who stays as a heatmap, new people, events with no crew chief, and reports written and missing. Not built: trainings and PIT levels passed (the Secretary's and the Head Projectionist's pages have them) and the share of hours with a check-in. Projection hours are the *Projection* department on the first chart.
- 2026-12-24: **Phase 4 built,** but on `ClientCategory`, which the events overhaul had added since this phase was written, and not on a second list of types beside it.
  - A category says what it *counts as* (events 0099 and 0100). Finance's one rule, `client_type_answer`, reads the event's LNL's own box, then a category set on the event with a reason, then the client's category, then the funds. Finance still sums outside clients with departments; analytics shows them apart.
  - A new category, *LNL itself*, takes a client's events out of *Who we work for*. The client for LNL has to be put in it by hand, on its page.
  - `load_analytics_choices` fills in clients that have no category from the private file, and never changes one a person chose unless told to (`--replace`). It has been run only on a copy.
  - What moved in finance's figures on that copy: one event, from departments to student organizations, whose client's category and fund disagree. Outside clients leave *not classified* once they are given the External category.
  - Not needed, so not built: a second permission to edit types. A category is set by whoever may edit clients, and an event's by whoever sets its funding.
  - The client form still never switches a client between the student organization fund and another one, as before.
- 2026-12-24: **Phase 8 built,** simpler than planned (migrations analytics 0004 to 0006).
  - Two charts on *Money*: gear hired in by type (or every charge by what it was for), and buy or rent. *Sort the charges* (now *Place the charges*) is the list for people with `analytics.edit_analytics`.
  - The rules place a charge whenever a page needs it, in memory, so only what a person says is saved. That made the stored automatic rows, the command that kept them in step and the signals on every save unnecessary.
  - The lists (kinds, equipment types with their prices, rules) are edited in the admin (A6), so there are no pages for them.
  - Not built: `EventExclusion` (A7). The three events it was for get a kind that doesn't count, as decided on 2026-12-13. Until that is done on a database, their charges stand out on *Every charge by what it was for*.
  - Checked on a copy: FY25's rental fees match the addendum to the cent.
- 2026-12-24: **The Reports tab and the split with finance** (D18). Four new reports (*Clients*, *Charges*, *Crew*, *To check*) beside the two that were finance's. The code and tests of those two moved to `analytics/reports.py`; pricing stays in `finance/activity.py`. Finance keeps its *Events* report, because billing, payments and margin are its own.
- 2026-12-24: **Phase 9 built,** the *Yearly workbook* on the Reports tab, and the figures checked against the addendum.
  - The check was run by a script on a copy, and is not a tool in the repository: on the copy the addendum names, counted the way the prototype did, all seven money and event figures of all three years match to the cent. The two counts by client type match or are one or two events off, once the private list is loaded over the categories migration 0072 gave: those events are on clients the list can't place, with a fund of their own.
  - Loading that list without `--replace` keeps the student organization category that LNL's own client got from its fund, so *LNL itself* has to be set on it by hand.
  - Every formula was worked out in LibreOffice, and the totals are the page's.
- 2026-12-24: **After the third deep review,** the maintainer answered its questions (`deep-review-2026-12-24.md`). *What the work was worth* has a third part and a fourth tile for LNL's own events, *Sort the charges* is *Place the charges*, and the workbook leaves out what was typed on the charges of an event the reader can't see.
