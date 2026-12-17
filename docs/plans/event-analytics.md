# Event analytics

Status: **plan only for this branch, nothing built here, waiting for the maintainer's review.** Rewritten 2026-12-16 for `claudes-plan` as it is now (WPI's terms in the database, the new crew, gear priced item by item) and to start small, with charts first. An earlier version of this plan was built in full on `origin/event-analytics` and never merged. That branch is now where finished parts are taken from, one at a time.

The real figures, events and clients behind this are in a private addendum, `docs/plans/event-analytics-private.md`, kept out of git through `.git/info/exclude`. The repository is public: nothing from the addendum goes into this file, a migration, a fixture, a test, a commit message or a pull request. A worktree doesn't contain it, so read the main clone's copy. Its phase numbers and decision numbers are those of the earlier version (see "Reading the old branch").

## Goal

Officers can open one page and see how LNL is doing: how many events, when, who for, and what they used, this term against the same term last year. They read it from charts, not from tables of figures.

It starts with one page and four charts. After that it grows a chart at a time, when the maintainer asks for one. So the first phase has two jobs: to be useful by itself, and to make the next chart cheap to add.

## Decisions

"Decided" is the maintainer's. "Proposed" means this plan chose it and the maintainer hasn't yet said yes.

| # | Decision | |
|---|---|---|
| D1 | **Start simple.** One page and four charts, then add comparisons, breakdowns and charts as they are asked for. Nothing in the backlog below is built until then. | Decided 2026-12-16 |
| D2 | **Charts first.** The chart is the page. The figures behind it are one click away under *Show figures*, closed at first, because a chart on a canvas can't be read by a screen reader or copied into a spreadsheet. | Decided 2026-12-16 (the fold is proposed) |
| D3 | **Terms come from the database.** Analytics asks `events/terms.py` which term a day is in and never holds dates of its own. | Decided 2026-12-16 |
| D4 | **Take parts from the old branch, don't merge it** (see "The old branch"). | Proposed |
| D5 | **A new app, `analytics`,** at `/db/analytics/`, with its own area in the top bar. It isn't part of finance, so someone can be given it without being given the books. | Decided 2026-12-11 (was A1) |
| D6 | **Never the Workday ledger.** Analytics reads events, prices and bills. Margin, payments and funding requests stay finance's. No forecasting (`finance/CLAUDE.md`). | Decided 2026-12-11 |
| D7 | **One answer for each figure.** Prices come from `finance/activity.py`, client types from `finance.models.client_type_for`, fiscal years from finance's helpers, projection from `events.models`. Analytics may import events and finance. Nothing imports analytics. | Decided 2026-12-11 (was A3) |
| D8 | **Finance keeps its two reports about events** (*Student organizations and departments*, *Event activity*), and *Event activity* moves onto the database's terms in Phase 1, so it and the charts put every event in the same term. The earlier plan moved both reports into analytics first (A2), which is a large change that shows nobody anything new. Whether the charts replace *Event activity* one day is asked once they cover it. | Decided 2026-12-16, changes A2 |
| D9 | **The Event Production and Projection switch is on the page.** The earlier plan left it off. Movies are a large share of all events, so without the switch they hide what the event side is doing. | Proposed |
| D10 | **Real term dates back to fall 2019,** from WPI's published calendars. Events before that have no term, and are still counted by year. | Decided 2026-12-16 |
| D11 | **The first four charts:** events by term, this term against last year, what people book, who we work for. | Decided 2026-12-16 |

## What changed since the earlier version

| Then | Now |
|---|---|
| Terms were fixed dates in code, with one E-Term. | `events.Term` rows with the real first and last day of classes, and E-Term 1 and 2 apart. This makes new things possible: see "What terms make possible". |
| A vendor on each rental (`events.Vendor`). | Removed (events 0084), because nobody filled it in. Analytics has no vendor. |
| LNL gear rented out was a one-off charge, found by matching words. | The Rental kind prices each pull list line (`EventKind.priced_by_gear`, `Event2019.gear_total`). `finance/activity.py` already includes it. Old years still have one-off charges. |
| Crew roles were rows. | One `Position` row per person and department, with a free-text role (events 0060 to 0065). Read the tier and the department, never the role. |
| Filters sat in a grey box. | A page's filters join its header (`docs/plans/events-ui.md`), and calendars have Show chips. Use the shared pieces in `docs/develop/front-end.rst`. |
| `data.terms` was to hold the term helpers. | `events/terms.py` holds them. |

## What terms make possible

The old branch could only cut a year at fixed days. With real dates for each term:

- **The same point in the term.** Week 3 of B-Term against week 3 of last B-Term, even when the two started on different days. A term still running is compared fairly.
- **Week of the term.** Whether LNL is busiest in week 2 or week 6, and which terms differ from that.
- **Classes against breaks.** Orientation, winter break and the days after classes can be told apart from the term they count in (`Period.in_classes`).
- **Academic days.** Holidays and wellness days are calendar notes, so a quiet week can say why.

### Two things to settle first

**Past terms aren't typed in.** Migration 0079 seeds 2026 to 2027 only, so today every event before A26 has no term and no comparison with last year can be drawn. `docs/plans/terms.md` lists this as still to do. Phase 1 starts with it.

**Terms and fiscal years don't line up exactly.** A fiscal year starts on July 1, and E-Term 1 counts until the day before E-Term 2 begins, a few days into July. Proposed: a chart cut by term takes whole terms, each in the fiscal year its classes start in, so a fiscal year reads E2, A, B, C, D, E1 and no term is split. A chart cut by year goes by July 1 as finance does. The two can differ by the few events in those days, and the note under the chart says so.

An event on a day no term covers goes in a grey *No term* bar. Nothing is guessed (decision T4 in `terms.md`).

## The old branch

`origin/event-analytics`, last commit b5054b19 (2026-12-14). It has about 5,000 lines of Python in `analytics/` besides its tests, for pages called Trends, Rentals, Events, Charges, Demand, Crew, People, an area for classifying charges, and an Excel workbook. Its figures were checked against the Treasurer's spreadsheet and matched to the cent.

Why not merge it:

- **It is the opposite of D1 and D2.** It is many pages of tables with charts above some of them.
- **It conflicts.** A trial merge into `claudes-plan` stops on 16 files, among them `events/models.py`, `finance/activity.py` and the event pages.
- **Its migrations clash.** It has events 0060 to 0062, and `claudes-plan` has committed others with those numbers.
- **Its rules are out of date** where the table above says so: fixed term dates, vendors, and prices without gear rented out.

What to do with each part:

| Part on the branch | Here |
|---|---|
| `static/js/analytics.js`: one function that draws any chart from its data, in the site's colours, in both modes | **Phase 1**, cut down to bars, lines and horizontal bars |
| `analytics/migrations/0001_access.py`: a permission on a model with no table | **Phase 1**, with `view_analytics` only |
| `client_of` reading clients a list already loaded, instead of a query for each event | **Phase 1** if the query count needs it |
| Comparing only like with like while a year runs | **Phase 1**, by week of term |
| `analytics/demand.py`: how far ahead requests come, weekday by hour, buildings, new clients | Backlog, **When we're busy** and **Who for** |
| A client's type set by hand, and the list of types (`events.ClientType`) | Backlog, **Client types** |
| `analytics/crew.py`: crew-hours, who stays, crew chiefs, reports | Backlog, **Crew** |
| `analytics/facts.py`: full price, charged and billing status for each event, booked events included | Backlog, **Money**. Phase 1 uses finance's `load_work` instead |
| `analytics/classify.py`, the charge lists, rules and Classify pages | Backlog, **Hired-in gear** |
| `analytics/spreadsheet.py` and `tools/checks/check_analytics.py` | Backlog, **The yearly workbook** |
| Milestones drawn on charts | Backlog |
| Per-person tables, the To check page, filters by building and program on every page | Not planned. Ask for them |

### Reading the old branch

- `git show origin/event-analytics:<path>` reads a file without switching branches. Its own `docs/plans/event-analytics.md`, `docs/plans/analytics-more.md` and `docs/reference/analytics.rst` explain every part and why it is as it is.
- The decisions A1 to A12 and C1 to C9 that its code mentions are in those two plans.
- **Don't delete the branch** until the backlog is built or dropped. It is the only copy.
- Port a part by reading it and writing it against today's code, with its tests. Don't cherry-pick: each commit touches files that have since changed.
- Never reuse one of its migrations as it is. Write a new one, numbered after the last one here.

### A development database that ran the old branch

A database that was migrated on the old branch still has its tables and columns, which `claudes-plan` knows nothing about. Two of those columns (`events_organization.client_type_source` and `events_baseevent.client_type_reason`) can't be empty and have no default, so **saving a new client or a new event fails** with `NOT NULL constraint failed`. Only such a database is affected. Production and a fresh install are not.

To repair one, work on a backup first. Then drop the columns `client_type_id` and `client_type_source` from `events_organization`, and `client_type_override_id` and `client_type_reason` from `events_baseevent`, with their indexes. Drop the `analytics_*` tables and `events_clienttype`. Delete the `django_migrations` rows for the app `analytics` and for events `0060_client_types`, `0061_seed_client_types` and `0062_event_client_type_override`. This has to be done before analytics' own first migration, or Django takes the old rows to mean it has already run. It is a repair of one machine's file, so it is done by hand or with a scratch script and never as a migration in the repository. Check first that nobody typed anything into those tables.

## How a chart is made

This is what makes the next chart cheap. `analytics/charts.py` holds one list, as `events/lists.py` does for the event lists:

- **A chart is one function and one row in `CHARTS`.** The row has a key, a title and the function. The function takes the events and what the page was asked for, and returns the labels, the series, the unit (a count, dollars or a percent) and the shape (stacked bars, lines or horizontal bars).
- **Everything else follows from that answer:** the drawing, the *Show figures* table, the CSV and the empty state. A new chart needs no template, script or view of its own.
- **The tests loop over `CHARTS`,** so a new chart is checked for an empty database, for invented data and for the number of queries without anyone writing that test again. A chart still gets one test of its own for the sums it does.

The first chart has three choices, each a short list in the same file. Adding a comparison or a breakdown is adding a row:

| Choice | To start with | Easy to add later |
|---|---|---|
| **Count** | Events, service value | Full price, charged, crew-hours |
| **Split by** | Kind of event, client type, service | Building, SGA-funded, program |
| **Per** | Term, fiscal year | Week of term, month |

An event can use several services, so counting events by service counts some of them more than once. A breakdown says whether its groups overlap. Those that do are drawn as lines and never stacked, because a stack would add up to more events than there were. Service value by service does add up, so it is stacked.

### Rules for every chart

- One chart answers one question, and its title is that question or its answer in plain words.
- Stacked bars for parts of a whole, lines for one stretch of time against another, horizontal bars for a ranking. Doughnuts stay on finance's dashboard: they can't show a change.
- At most six series. The rest are *Other*.
- Colours are `--lnl-chart-*`. Purple is Projection and movies only (`DESIGN.md`, "The Purple Is Taken Rule"). *Not classified* and *No term* are grey. The legend and the table name everything, so colour is never alone.
- Chart.js 2.4, already loaded by `base.html`, draws them. No library is added.
- A figure that covers part of a term or a year says so ("B26 so far").
- No chart names an event. One that names clients counts only the events `events.visibility.visible_to` returns for the reader.

## Phase 1: one page, four charts

### The terms

- A data migration in `events` adds the terms from E-Term 2 of 2019 to E-Term 2 of 2026, from WPI's published academic calendars: 43 rows if every year had all six terms. It starts at an E-Term 2 because A-Term takes in orientation only when the term before it is there. It skips a term somebody has already typed in, and rolls back as 0079 does. **The dates come from WPI's calendars, with the source named in the migration, and the maintainer checks them before it is committed.** None is worked out or guessed. 2020 and 2021 need the most care, because COVID changed the calendar after it was first published. A term whose dates can't be found is left out and reported, and its events show as *No term*.
- This also gives those years their terms on the calendar, on event pages and in the event list's filter, so look at those pages too.
- `events/terms.py` gains the few things the charts need, with tests: the terms of a fiscal year and the week of the term a day is in. The same term a year earlier (`year_before`) and the same point in another term (`same_point`) were added with finance's report. Weeks run Monday to Sunday, and the week classes start in is week 1.

### Finance's Event activity report

Built ahead of the rest of the phase on 2026-12-16 (see Progress). What follows is what was asked for.

- Its *by term* view (`_trend_periods` and `_comparison` in `finance/reports.py`) asks `events/terms.py`. The fixed dates in `finance/activity.py` (`TERM_STARTS`, `term_for`, `terms_between`) are removed with their tests. E-Term 1 and 2 become two columns.
- The change column compares the latest term with the same term a year earlier, up to the same point in the term, as the second chart does. It used to compare the same calendar dates.
- Events with no term get a *No term* column, so the columns still add up. Years before fall 2019 have no terms, so the report says so there and points to the view by year.
- **Some past figures by term will change,** because an event near a break can move to the term beside it. Totals by year must not. List what moved on a copy of real rows and report it to the maintainer.
- Update the report's note about fixed days, `docs/reference/finance.rst` and `docs/help/finance/reports.rst`. Memo matching in `finance/suggestions.py` reads a term code's days from `events/terms.py` too where that term is typed in, and keeps its months (`WPI_TERM_MONTHS`) for years that aren't, since it only narrows where a suggestion looks.

### The app

- `analytics`, registered, mounted at `^db/analytics/`, with an area in `data/navigation.py`.
- One permission, `analytics.view_analytics`, given by a migration to every group that holds `finance.view_subledger`, who can already read these figures in finance's reports. There is nothing to edit yet, so there is no second permission.
- No tables.

### The page

`/db/analytics/`, extending `base_admin.html`. The header holds the years (the last three fiscal years at first) and the partition switch. Every choice is kept in the address, so a view can be bookmarked or sent.

Across the top are three tiles: events, service value and clients this fiscal year so far, each with the same days of last year under it. Then the charts:

1. **Events by term.** The large one, with the three choices above. It opens as events, by kind, per term.
2. **This term against last year.** Events so far, adding up week by week through the term, this year's line over last year's. It opens on the term that is on, and any term with a year before it can be picked.
3. **What people book.** Events using each service, this fiscal year beside last, as horizontal bars. While the year runs, both cover the same days.
4. **Who we work for.** The ten clients with the most events this fiscal year, as horizontal bars. LNL's own events are left out.

### The data

Use `finance.activity.load_work`, which finance's *Event activity* report already uses. It returns every event that went ahead, up to today, with its client, client type, services and service value. It leaves out tests, called-off events and anything still to come, so the first version shows what LNL has done and not what is booked.

It isn't as cheap as its docstring says. It also works out what each event was billed, and loads the whole price list again for every multi-bill it meets. The charts don't need the bill, so give `load_work` a way to skip it and test that the number of queries stays fixed as events are added. Load the events once for the page and pass them to every chart.

### Done when

- Tests: 403 without the permission, the navigation tests, an empty database, each choice changing the figures, the grey *No term* and *Not classified*, a hidden event, a term compared with one that started on another day, and the query count. For finance's report: the view by year unchanged, and the view by term agreeing with the first chart.
- `check-page` on the page in light and dark mode at desktop and phone width. `check-migration` on the terms and the permission, forward and back, on MySQL too.
- Docs: `docs/reference/analytics.rst` (short, with "how to add a chart"), a help page, `docs/develop/architecture.rst`, the app list in the root `CLAUDE.md`, and `docs/plans/terms.md`'s "Still to do".

Then stop for review. Use it for a while before choosing what comes next.

## Backlog

Nothing here is scheduled. Each row is a set of charts that belong together and what it needs. They are in the order this plan would suggest, but any can be next.

| Charts | What it needs | Learned on the old branch |
|---|---|---|
| **When we're busy:** terms by week of term as a shaded grid, weekday by hour, how far ahead events are asked for, the most events at once | Nothing new. The grids are tables with shaded cells | An event recorded after it started has no notice time. Show it apart, never as a negative. Leave totals out of the shading |
| **What's coming:** booked events as a lighter part of each bar | Events that are confirmed and not yet held, which `load_work` leaves out | A confirmed event that has ended counts as held, because the scheduled job that marks it may not have run |
| **Client types:** a type set by hand on a client, so *Not classified* shrinks and departments split from outside clients | A list in the admin, a field on a client and one on an event, and finance's rule reading them (the old plan's Phases 1 and 8). This moves finance's figures too | Most clients have no Workday fund on file, so the types loaded from the private file matter |
| **Who for, over time:** new and returning clients, each client year by year, buildings | Nothing new | A client is new in the year of its first event on file. Building names are as recorded, misspellings included |
| **Money:** what the work was worth, what was charged, what SGA covered, the typical event | The full price and the charge for each event (`Work.full_price` and `Work.charged` have both) | Use prices, not bills, so a mistyped bill can't bend a year. Use medians, because a few large shows pull an average |
| **Crew:** crew-hours and people by term, how the work is shared, who stays, crew chiefs | Hours, check-ins and `Position` rows, by tier and department | A few hours rows are impossible and would swamp a year. Rows more than 72 hours longer than their event were left out and listed |
| **Hired-in gear, and buy or rent** | Sorting every charge line by kind, with rules, split packages and pages to do it on. By far the largest piece | See the old plan's Phases 3 and 6. Today's gear priced on the pull list has to be added |
| **The yearly workbook:** the Treasurer's spreadsheet, made by the site | All of *Client types*, *Money* and *Hired-in gear* | The figures to match are in the addendum, with the check that compares them |
| **Milestones:** a line on the charts for a day that matters, such as a new price list | A small list in the admin | Starts empty, because the repository is public |
| **Programs and groups year on year** | Events put in programs. There were none when this was written | |

## Out of scope

- The Workday ledger, and forecasting of any kind (D6).
- Changing how events are priced, billed or given a term. Analytics only reads them.
- The finance dashboard and finance's other reports. Only *Event activity* changes.

## Open questions

None that stop Phase 1. D2 (the figures folded under each chart), D4 and D9 are proposed and will be easiest to judge on the page itself.

## Progress

- 2026-12-08: first draft, for production's code, kept outside the repository.
- 2026-12-11: rewritten for `events-overhaul` and added to `docs/plans/`.
- 2026-12-12 to 2026-12-14: that version, and `analytics-more.md` after it, built in full on `event-analytics`. Not merged.
- 2026-12-16: rewritten for `claudes-plan`, smaller and with charts first, at the maintainer's request. Checked against a copy of the development database: `load_work` runs on it, and only events from A26 on have a term. The maintainer then decided D8, D10 and D11. The maintainer's development database was repaired as described above, after a backup. Nothing built.
- 2026-12-16: **finance's part of Phase 1 built** at the maintainer's request, ahead of the rest. *Event activity* by term reads `events/terms.py` (each term whole, in the fiscal year its classes start in; *No term* for days no term covers; the change from the same term a year before, up to the same point in it). `finance/activity.py`'s fixed term dates are gone. Memo matching reads a term code's days from the typed-in terms, with its months kept for years not typed in. `events/terms.py` gained `year_before` and `same_point`. Until past terms are typed in, the report's term view shows most of FY26 under *No term* and has no change column. The past terms are still to do.
- 2026-12-16: **the past terms are in** (`events/data/wpi_terms.csv`, A16 to E2-28, loaded by `manage.py load_terms`; see `terms.md`). Phase 1 can start from them.
