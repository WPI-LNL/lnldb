# Analytics: Explore, more to count, and a report by person

**Status:** All six phases built 2026-12-29 and committed (018a4e6e), waiting for one review of the whole. Filters that take several (5743df97) and a polish pass were added after, at the maintainer's word; the polish pass is uncommitted. Every decision below is the maintainer's, made or accepted that day. "Open" lists what is still to settle before a merge.

It is built in the `analytics-fixes` worktree, on its branch, one phase at a time, after the Members and Trainings charts and the tiles that link to lists (c172ea0f). Merging into `claudes-plan` is the maintainer's step.

The working notes this plan was written from are private and stay out of the repository. Nothing here, in a test, a fixture, a comment or a commit message is a real name, figure or date of an event.

## What was asked

Analytics answers the questions somebody thought of when a chart was built. The maintainer wants it to answer the next one without a code change:

1. **More to count and more ways to cut it,** on a tab where the reader picks what is counted, how it is split, a second split, and the columns.
2. **One named service or extra as a filter** on every tab ("every event that used this one service"), and a client picked by typing.
3. **Four small charts** that the tabs are missing: whether hours are typed in, busy weeks by crew-hours, extras booked, and the typical event's crew-hours.
4. **A table of people by name,** for exec only.
5. **Finance's Queue says when lines wait in other years.** Today Balances can count unsettled lines while the Queue, on this year, says it is clear.

| # | What | Phase |
|---|---|---|
| R1 | More things to count: full price, charged, not charged, crew-hours | 1 |
| R2 | More ways to split: building, SGA-funded or not, client category | 1 |
| R3 | Columns by month as well as by term and fiscal year | 1 |
| R6 | An *Explore* tab: a count, a split, a second split and the columns | 2 |
| R4 | One named service or extra as a filter on every tab | 3 |
| R5 | A client picked by typing, under *More filters* | 3 |
| C1 | Crew: events with hours typed in | 4 |
| C2 | Timing: *Busy weeks* by crew-hours | 4 |
| C3 | Services: extras on *Services booked* | 4 |
| C4 | Money: crew-hours on *The typical event* | 4 |
| P1 | A *People* report by name, behind a new permission | 5 |
| F1 | Finance: the Queue says how many lines wait in other years | 6 |

## What is there today

Checked against the code on 2026-12-29. Check a name again before relying on it.

- **The first Overview chart already works the way Explore will.** `overview.over_time` reads `COUNTS` (`charts.py`: events and service value), `SPLITS` (`overview.py`: kind, client type, service) and `charts.columns(ask)`. Its *Count* and *Split by* menus are made from those two, so a new row shows there at once.
- **Every tab loads shows without costs.** `charts.load` calls `activity.load_work(costs=False)`. `Work.full_price` and `Work.charged` read one-off charges, hired gear and LNL's own gear, and fail loudly on such a show. That is on purpose.
- **Crew-hours aren't on a show.** `crew.hours_on(work)` gives each event's hours in one query, without the rows nobody could have worked. *SGA-funded beside the rest* and the *SGA-funded work* report use it.
- **Finance answers who an event counts as being for, not its category.** `client_type_answer` returns a `ClientAnswer` of group, external and source. The category is read inside it and not handed on.
- **`ask.service` is a service category's name,** and `Work.booked` the set of category names a show has a service or an extra in. Nothing says which item.
- **A page narrows to one client only by a link** (`?client=`). The site's client picker is `OrgLookup` (`events/lookups.py`), which answers only to holders of `events.view_org`.
- **Nothing in analytics names a person.** A table of people by name was built on `origin/event-analytics` (`people` and `_load_people` in its `analytics/crew.py`) and left out of the restart (`event-analytics.md`, "Not planned").
- **A report opens for `view_analytics`,** or for `finance.view_subledger` where it is marked `books`. `report_views._may_open` is asked by the list, by the page, its CSV and *Keep a copy* (through `_opened`), and by a kept copy (`_copy`).
- **The Queue follows the year picked** (`FilterState.apply_to_workday`), and its empty state says every imported line is settled.
- **The last analytics migration here is `0003_member_count`.**

## Decisions

| # | Decision | Who and when |
|---|---|---|
| E1 | **Free-form questions get a tab of their own, *Explore*.** This is the ask that "no other tab until the maintainer asks" waits for. | Maintainer, 2026-12-29 |
| E2 | **The named filter covers extras as well as services.** | Maintainer, 2026-12-29 |
| E3 | **Analytics gets a table of people by name, for exec only, behind a permission of its own** (`analytics.view_people`). It brings back, narrower, what `event-analytics.md` lists under "Not planned". It is a report: no chart or tab names a person, as before. | Maintainer, 2026-12-29 |
| E4 | **The Queue says how many lines wait in other years.** Finance's rules come from the Treasurer, and the Treasurer has agreed to the note. The maintainer sees its exact words before it is committed. | Maintainer, 2026-12-29 |
| E5 | **As little as possible changes outside Analytics and Finance,** since the code is close to finished. "Where the work may go" lists every place. Anything else stops the phase and is asked first. | Maintainer, 2026-12-29 |
| E6 | **Built in the `analytics-fixes` worktree, on its branch.** No new branch or worktree. | Maintainer, 2026-12-29 |
| E7 | **The hand work comes after this ships, on production:** equipment prices, what charges were for, client categories, hours and spending targets. So those boxes are empty while this is built, and for a while after. Every new chart and report has an empty state and a line under it that say what is missing. A blank chart, or a zero that reads as a real figure, is a bug. | Maintainer, 2026-12-29 |
| E8 | **A count says what it needs loaded,** and only the tab whose reader picked it pays: costs for full price, charged and not charged, one query of hours for crew-hours. Every other tab still loads without costs, and no default page asks the database more. | Maintainer, 2026-12-29 |
| E9 | **Charged and Not charged use the words and the sums of the *SGA-funded work* report** (`Work.charged`, and full price less that), so a chart and that report agree. LNL's own events count as `Work.charged` counts them, and the line under the chart says how. | Maintainer, 2026-12-29 |
| E10 | **Client category is finance's answer, never `client.category` read in analytics.** Finance's `ClientAnswer` also says which category answered, `Work` hands it on, and analytics reads only its name as a label. An event no category answered for (LNL's own box, or a fund) is one gray group, *No category*. If that is more than a small change in `finance/models/vocabularies.py`, the other two splits are built and the maintainer is shown what finance would need. | Maintainer, 2026-12-29 |
| E11 | **What two tabs share lives in `charts.py`:** `Split`, `SPLITS`, `_add_up` and `_other` move there beside `COUNTS`, and `overview.py` imports them back. Its tests pass untouched. | Maintainer, 2026-12-29 |
| E12 | **A filter's value in the address is a kind and an id, never a name,** for a named service or extra as for a client. Names repeat and change. | Maintainer, 2026-12-29 |
| E13 | **The People report is not `books`, not in the yearly workbook, on no tab and in no chart's CSV.** `Listed` gains a `permission`, and every door asks it. Officer is the only group that holds it. Beside hours, events and crew chief counts it has meetings attended and crew chief reports written, and not trainings. | Maintainer, 2026-12-29 |
| E14 | **Phase 6 adds no model, field or migration,** and changes neither what the Queue lists nor what Balances counts. | Maintainer, 2026-12-29 |
| E15 | **The first Overview chart keeps the longer menus** once Explore is there: the same counts and splits as Explore. E17 takes its place. | Maintainer, 2026-12-29 |
| E16 | **By month has no limit on the years.** Ten years is 120 columns, and the chart thins its labels and stays readable. Decided from a picture of it. | Maintainer, 2026-12-29 |
| E17 | **The first Overview chart is events by kind, with only *Per* and *Still to come*,** and a link to Explore for any other count or split. It takes the place of E15: two tabs with the same menus was one of the duplicates the maintainer asked to have gone. | Maintainer, 2026-12-30 |
| E18 | **The years are one filter: a first fiscal year and a last, any two with an event on file.** It takes the place of *Years* (3, 5 or 10) and *Up to*, which set the same thing between them. | Maintainer, 2026-12-30 |

## Where the work may go

| May change | For |
|---|---|
| `analytics/` | Everything but Phase 6 |
| `finance/` | `activity.py` (R2, R4), `models/vocabularies.py` (R2, if small), `views/ingest.py` (Phase 6), and tests |
| `site_tmpl/analytics/`, `site_tmpl/finance/`, `static/js/analytics.js` | The two apps' own templates and script. Only R5 and Phase 6 need them |
| `data/navigation.py` | One `Tab` for Explore, and names added to the Analytics area's `carry` |
| `accounts/reference.json` | One line: `analytics.view_people` on Officer |
| `docs/` | Reference, help and plan files for the two apps |

Out: `events/`, `accounts/` code, `members/`, `meetings/`, shared templates, `base.html`, shared styles and settings. A phase that can't be finished without one of those stops, says which line and why, and waits.

## Phases

One phase at a time. Each ends with its tests, its docs, this file's Progress, the uncommitted diff and a proposed commit message, then stops for review.

### Phase 1: more to count, more splits, by month

All three show on the first Overview chart as soon as they exist, so the phase can be reviewed before Explore is built.

- **R1, four rows in `COUNTS`:** *Full price*, *Charged*, *Not charged* and *Crew-hours* (E8, E9). `Counting` says when it needs costs, `charts.load` takes `costs` and hands it to `load_work`, and `overview.load` sets it from the count picked, as it sets `priced` today. Crew-hours are loaded once when picked and looked up by event, so a count is still a function of one show. The line under the chart says crew-hours are a floor until every event has its hours in, in `crew.no_hours`' words. None of the four goes on a tile.
- **R2, three rows in `SPLITS`:** *Building* (`clients.building_of`, names as recorded), *SGA-funded* (`charts.FUNDING`'s words) and *Client category* (E10). None overlaps. A split by program waits until events are in programs.
- **R3, *Month* in `PER`:** a column for each month of the fiscal years asked for, the one that is on labeled *so far*, with `spans` so milestones and the links to *Events* work. `PER` is shared, so *Crew-hours by term*, *Services booked*, *SGA-funded beside the rest* and *Members* get the choice too, and each is opened by month before the phase is called done.
- **Tests:** each new count's sum and each new split's groups; the first chart counting Charged agrees with the *SGA-funded work* report for the same events; the load asks for costs when the count needs them, so full price on a show without costs can't be a silent zero; the generic tests open every new choice and hold the query counts.
- **Docs:** "Adding a chart" and the Overview section of `docs/reference/analytics.rst`, the charts help page, `whats-new.md`.

### Phase 2: the Explore tab

A tab like the others: `analytics/explore.py`, a row in `views.TABS`, an address named `explore`, and a `Tab` after Crew and before Reports that asks for `analytics.view_analytics`. No view, template or script of its own.

- **First, the move** (E11), with Overview's behavior and tests unchanged.
- **Menus at the top,** since they change every chart on the tab: *Years*, *Count* (every row of `COUNTS`), *Split by* and *And by* (None, then every row of `SPLITS`), *Per* (with month) and the rental fee choice. Building, Funding, the Partition switch and *More filters* come from the view. A name shared with another tab's menu means the same thing there, because the area carries names from tab to tab.
- **The wide chart:** the count picked, split one way, a column for each term, year or month. Stacked, or lines where the groups overlap and events are counted. It has `spans`, and its title says what was asked. It is the first Overview chart without the events still to come.
- **The two-way table,** a heatmap: a row for each group of *Split by*, a column for each of *And by*, over the years asked for. The biggest groups on each side, the rest as *Other*. With *And by* on None it has nothing to draw and says to pick a second split. Where either split overlaps, the line under it says an event counts under each.
- **The load** is a small class of cached parts, as Services and Money have: prices only for money, costs only when the count needs them, what was booked and the building only when a split reads them, hours only for crew-hours. One chart's CSV loads nothing only the other reads. Every load goes through `charts.load`, so one client's page still counts only what its reader may see.
- **Tiles and notes:** the count picked for this fiscal year so far beside the same days of last year, and the events behind it, which lead to the *Events* report. `NOTES` reuses the notes on service value and on which events count, with a line each for Full price, Charged, Not charged and Crew-hours.
- **Tests:** `test_tabs.py` checks the tab by itself once it is listed. Added: the wide chart's sums, the table's cells, the table with no second split, and Explore agreeing with the first Overview chart for the same count, split and columns.
- **Docs:** the list of tabs, a section for Explore, "What the tabs share" and "Adding a chart" in the reference page; the charts help page; the first paragraph of `analytics/CLAUDE.md` and the top of `charts.py`; `whats-new.md`.

### Phase 3: two page filters

Both go under *More filters*, narrow every tab, and follow the reader from tab to tab and into the *Events* report. Each is a new name in three places: `views._more`, `views.LISTED` and the area's `carry`.

- **R4, one service or extra** (E2, E12). In finance, `Work` gains a sibling of `booked` that gives the items themselves, keyed as a `Line` is, loaded under the same `booked=True` so it costs no query a tab isn't paying for. In analytics, a new field on `Ask`; a menu offered only once a category is picked, its services and then its extras, an extra named as the reports name one; and `_kept` keeps the shows that booked it, reading no event older than the page does, exactly as the category filter does. An item of another category in the address falls back to the category alone, without a warning.
- **R5, a client picker.** `OrgLookup` as it is, offered only to holders of `events.view_org`. Everybody else keeps today's link. The control goes in analytics' own template, and whatever the picker sets up at page load is set up again in `go`, since a menu redraws the page in place. If it needs a shared template, `base.html` or anything in `events/`, the phase stops there and R5 is asked about.
- **Tests:** the patterns are the two *More filters* tests in `test_page.py`. A service, an extra, an item of the wrong category, and *Events* narrowed the same way. The picker shows for a holder of `events.view_org` and for nobody else, and a client picked narrows every tab as the link does. The pages are photographed in light and dark.

### Phase 4: four small charts

Each is a function, or a choice on a function that is there, and a row in a tab's `CHARTS`. Each new choice has a name no other menu on its tab uses.

- **C1, *Events with hours in*,** on Crew beside *Crew chief reports*: the third value of `Crew.held`, drawn as `covered` draws the second. It is the chart that says whether the hours can be trusted, so every note that calls crew-hours a floor reads as it does.
- **C2, *Busy weeks* by crew-hours,** on Timing: a choice of Events or Crew-hours. The hours are loaded only when picked, so the tab's default page asks no more.
- **C3, extras on *Services booked*,** on Services: a choice of Services or Extras in the same category. The line under the chart and the Show menu's label follow the choice.
- **C4, crew-hours on *The typical event*,** on Money: a choice of Service value or Crew-hours. An event with no hours in is left out and counted under the chart, the unit is a count, and no label reads as dollars. A group of too few events is still only in the table.
- **Tests:** one each on the sums, and the generic tests with each new choice picked as well as the default.

### Phase 5: the People report

This reverses a rule on purpose (E3). The rule that no chart or tab names a person stays, and its tests pass untouched.

- **The permission:** `view_people` ("See analytics by person") on `Analytics.Meta.permissions`, in a new migration numbered after `0003_member_count`, checked forward and back on SQLite and MySQL. Officer gets it in `accounts/reference.json`. No new group, and the migration seeds nothing.
- **Who may open it** (E13): `Listed.permission`, asked by `_may_open`, at every door: the list, the page, its CSV, *Keep a copy*, a kept copy, and a kept copy's pages in the admin. Somebody without it doesn't see the report listed and is refused as for any other report.
- **What it shows:** a row for each person who worked in the years asked for. Their name (or username), hours, events (hours or a check-in), times as crew chief, crew chief reports written, meetings attended, first year, last worked, and hours in each of the last two years. Most hours first, then by name. A row links to the member's page only where the reader may open it.
- **How:** ported by reading the old branch, never cherry-picked, without its trainings column. Reports written leave out drafts, as everything does. Meetings attended is the first thing analytics reads from `meetings`, so `analytics/CLAUDE.md`'s line on what analytics may import gains it in the same change, and nothing in `meetings/` changes. The Crew tab's query count doesn't rise, and its charts draw what they drew. Names come in one query, for the people in the table only, at the very end, and nothing else in `crew.py` comes to hold one. A person with no name on file, or whose account is no longer active, still has a row: it is a record of the past.
- **Rules text in the same change:** `analytics/CLAUDE.md`, "Rules every chart keeps", a line in `event-analytics.md` under "Not planned", and the reports help page, which says who can see it.
- **Tests:** refused at every door with `view_analytics` alone, and with `finance.view_subledger` alone; `test_access.py` knows the permission; a name that starts with `=`, `+`, `-` or `@` is safe in the CSV; the sums for two invented people.

### Phase 6: the Queue says what waits in other years

Stands alone, so it can be built and reviewed at any point. The wording goes to the Treasurer through the maintainer before it is committed (E4).

- With a fiscal year picked, one count query of the unsettled lines outside it, on the same side. Above zero, the list's top and its empty state say how many wait in other years, with a link that shows them and keeps the side. At zero the empty state keeps today's sentence, which is then true. With *All years* picked, nothing new.
- The site's own notice and empty-state classes. No styling added (E14).
- **Tests:** lines in two years with one picked; a side picked; all years; nothing waiting anywhere. The Queue's query count test, and finance's word and interface tests.
- **Docs:** `docs/help/finance/import-and-settle.rst`, the Queue's part of `docs/reference/finance.rst`, `whats-new.md`.

## A phase is done when

- `analytics` passes, and `finance` for a phase that touched it. The generic tests in `test_tabs.py` pass without being loosened: one that stands in the way is a finding to bring back.
- No query count rose on a tab's default page.
- `check_page.py` has photographed every changed page in light and dark, and the pictures were looked at and stay on the machine.
- `check_migration.py` passes for Phase 5's migration, on MySQL too.
- The reference and help pages, `analytics/CLAUDE.md` where a rule's words changed, and `whats-new.md` changed with it.

## Left out

- Gear values, depreciation, pull lists, the rental price list and outside quotes (`pricing.md`, waiting on Snipe-IT).
- Event series (`event-series.md`), and film attendance (`film-attendance.md`, in another worktree).
- A forecast of any kind, a draft budget, money on hand, and an automatic history of old ledger lines.
- A new field on events, a line of the ledger in analytics, and a split by program.
- On the People report: trainings.
- The hand work of E7.

## For the maintainer's own file

`maintainer-answers.md` is the maintainer's, so nothing here edits it. The line it could gain, under *Analytics*:

> **An Explore tab, a named service or extra as a filter, and a table of people by name for exec only** (2026-12-29, `analytics-explore.md`). The table is a report behind `analytics.view_people`; no chart or tab names a person.

## Open

Answered 2026-12-29, and now in the decisions: how Charged counts LNL's own events (E9), what an event with no category is called (E10), Overview's menus (E15), the People report's columns and who holds its permission (E13), and the Treasurer's yes to the Queue's note (E4).

Neither thing that was to be shown first came up. The category split needed two small lines in finance (Phase 1). The client picker stayed inside analytics' own template and script: the site's picker and its lookup are used as they are, and no shared template, `base.html` or `events/` file changed (Phase 3).

To settle before a merge: the Queue's exact words, for the Treasurer (Phase 6 in Progress), and `analytics.0003_member_count` and `analytics.0004_view_people` on MySQL, which this machine has none of.

Also to settle before the branch is merged: another worktree may add an analytics migration of its own, and two numbered alike need a merge migration.

## Progress

- 2026-12-29: planned. Nothing built. The worktree was clean at c172ea0f, so each phase's diff stands apart from the earlier work. Carried over from that work and still unchecked: `analytics.0003_member_count` on MySQL, and the whole suite since the last layout changes.
- 2026-12-29: the maintainer answered the open questions and accepted E8 to E14. The People report gains meetings attended and crew chief reports written.
- 2026-12-29: **Phase 1 built,** uncommitted.
  - Four counts (*Full price*, *Charged*, *Not charged*, *Crew-hours*), three splits (*Building*, *SGA-funded or not*, *Client category*) and *Month* in `PER`. All show on the first Overview chart.
  - Finance, two small changes: `ClientAnswer` also says which category answered (`Work.category`), and `load_coming` takes `costs`, so events still to come can be counted at full price too. Nothing else in finance moved.
  - Decided while building: a split's function takes the `Ask` as well, so the category split can read the names the load put there. A count says `in_services` when it is made of an event's services. Only service value is, so only it is shared out by service and stacked. Full price, charged and crew-hours by service put an event's whole figure under each service it booked, as lines, and *Other* and *As percent* count that figure and not 1.
  - A month still to come has a column only when something is booked in it, as a term does.
  - Differs from the plan: no test makes a *No building* group, because every location has a building in the database. The group is still gray if one ever lacks it.
  - Two tests that went by the order of the lists were changed to name what they mean: one took the last split to be *Service*, and one looked for a *No term* column under every *Per*.
  - The maintainer saw the picture of ten years by month and left it with no limit (E16).
  - Checked: the whole suite passes but the one test that always fails on Windows. The first chart with each new count, split and month, and the Crew, Services and Clients charts by month, were looked at in light and dark at desktop width. Not checked: the suite on MySQL (the phase has no migration and no new query shape), and phone width, which analytics needn't be polished for.
- 2026-12-29: **Phases 2 to 6 built,** uncommitted, in one go at the maintainer's word, to be reviewed together.
  - **Phase 2, Explore.** `Split`, `SPLITS`, the sums and the chart's body moved from `overview.py` to `charts.py` (`over_columns`), with `building_of` and `whole_hours`, which a split and a count read. Overview's chart is `over_columns` plus the events still to come, and its tests pass unchanged. `explore.py` has the wide chart and the two-way table, a row in `views.TABS`, an address and a `Tab`. Differs from the plan: no `Loaded` class, since one `charts.load` with only what the picks need does the same in fewer lines. The table names the biggest 12 groups down and 8 across. In a cell, a count shared out by service (service value) is shared out; any other is whole under each group, and the line under the table says so.
  - **Phase 3, a named service or extra.** `Work.items` in finance (loaded under `booked`), `Ask.item`, a *Service or add-on* menu once a category is picked (`?item=service-12`), kept by `_only_code_can_say`, carried by the area and by the *Events* report. One of another category falls back to the category, quietly.
  - **Phase 3, the client picker.** The site's own picker widget on the `Orgs` lookup, drawn under More filters for holders of `events.view_org`, in place of the menu that only lets a client go. `analytics.js` sets it up again after a redraw and redraws when a client is picked or taken out. Nothing outside analytics changed for it. Tried in a browser: typing finds a client and picking one redraws in place.
  - **Phase 4.** *Events with hours in* on Crew; *Count* on Busy weeks; *Show* (services or extras) on Services booked; *Measure* (service value or crew-hours) on The typical event. Hours are read only when asked for.
  - **Phase 5, People.** `analytics.view_people` (migration `0004_view_people`, Officer's grant in `accounts/reference.json`), `Listed.permission`, asked by `_may_open` at the list, the page, the CSV, keep and a kept copy, and by `KeptReportAdmin` in the admin. Columns as E13. Differs from the plan: it reads check-ins, chiefs, reports and meetings itself, so the Crew tab's loader and its query count are untouched; a deleted account's row says *Deleted account*.
  - **Phase 6, the Queue.** One count of the lines waiting in other fiscal years on the same side. Under the first figure: "N more in other fiscal years", a link to every year. In place of *Queue is clear* when the year is empty: "Nothing to settle in this fiscal year. N lines wait in other fiscal years. Show all years". Nothing new with every year shown or nothing waiting elsewhere. **The Treasurer has not seen these words.**
  - Checked: the whole suite, 5,866 tests, passes but the one that always fails on Windows. `check_migration.py` on `0004`: forward, back and forward on an empty SQLite and on a copy. `check_page.py` on eleven addresses (Explore three ways, Crew, Timing, Services, Money, the Reports list, People, the Queue with and without lines) in light and dark, at desktop and phone width: 44 of 44 ok, and five looked at by eye.
  - Not checked: anything on MySQL (no server on this machine), so `0003` and `0004` and the suite there are still owed. The docs build. The picker by keyboard alone and on a phone.
- 2026-12-29: the six phases committed as 018a4e6e. Then, asked for by the maintainer: *Building*, *Client type*, *Kind of event* and *Service* each take several, as a menu of boxes to tick (`charts.several`, `Select.several`), joined by commas in the address, keeping the events that fit any. One value in an old link still works. *Service or add-on* is offered with one category ticked. Funding, the count, split and per menus stay one choice. Tried in a browser on a tab; the menu stays open as the page redraws.
- 2026-12-29: the filters that take several committed as 5743df97 and the branch pushed. Then a polish pass over every tab and report, asked for by the maintainer: the last of an odd run of half-width charts fills its row (Crew had half a row empty), the *People* report has a find box as *Clients* does, the services-or-extras menu on *Services booked* is labeled *Count* (it stood beside a second *Show*), and on a phone the menus of boxes and the client box fill their column. Looked at in light and dark at both widths. Left as they are: a heatmap of few columns stops short of its card's right edge, which is its cell's widest size, and a long choice is cut short in a half-width menu on a phone.
- 2026-12-29: the polish pass committed as 25ae7c32. Then the *Clients* report was given the shape of *Events*, as the maintainer asked: a row is one line with *Client type* in a column of its own (it was a second line under the name, and not in the file), and *Clients*, *Events* and *Service value* stand as tiles at the top, with the warning about LNL's own client.
- 2026-12-29: a tab's *Clients* tile counts this fiscal year's clients, and its link listed every client of the years the report covers, so the two disagreed. The report's *Show* gained *With an event in the last year* and the tile leads there. A test holds the tile and the list to the same number. Committed as f3a92ba6 with the report's new shape.
- 2026-12-29: a table of colored cells (a heatmap) was sized for 160px columns and an 80px side whatever its names were, so a few long column names were tilted under cells with room for them and long row names took the cells' room. It is now sized by its names, and a column name too long for its cell goes on several lines; only a single word too long for its cell still tilts the names. Every tab was opened with each option of each menu (948 addresses, desktop and phone width) and measured. What is left is by design: tilted names where eight or more columns share half a row or a phone, and ten years of columns on a phone, where figures that don't fit their cell are left to the table under the chart.
- 2026-12-30: the maintainer asked that what is global across analytics be as clear as finance's top bar. *Building*, *Funding*, the partition switch and *More filters*, which every tab has, moved into the bar joined to the tab row (``area_bar``, with finance's styles). The maintainer then said the bar holds only what is on every tab, so *Years* and *Service value*, which each tab chooses for itself, stay under it with a tab's other menus. ``DESIGN.md`` has the rule. The bar stays in view on a wide screen and scrolls away on a narrow one. The client box under *More filters* took the site's input style. The report pages keep their choices under their titles. Committed as af72d35f.
- 2026-12-30: the maintainer said the data is all there and sometimes hard to find, and chose all six of what was offered. The site's search finds every chart and report by name (a list in ``data/navigation.py`` that the app adds to, so nothing imports analytics); a narrowed page lists what narrows it in the bar, each with a cross, and *Clear all*; a tab of more than two charts lists them under its tiles; Overview has *Where to find*, twelve questions that lead to a chart; Explore has four ready-made questions; and *Measure* and *Compare* became *Count*, as on every other chart. All in ``analytics/finds.py``, with a test that fails when a question names a chart that is gone.
- 2026-12-30: the maintainer asked for every filter to be gone over, since *Years* and *Up to* set one thing between them, and for it to be clear which filters are for all of analytics, which for a tab and which for a chart. Now one thing is set in one place. *Years* is a first and a last fiscal year in the bar (``?since=`` and ``?upto=``; an older ``?years=5`` still reads) on every tab, on a report of several years and on the list of charges (E18). The first Overview chart counts events by kind and links to Explore for the rest (E17). *Service value* has a menu only where service value is counted, and Overview's bar says when it is off. *Members* has a *Per* of its own, where it shared one with *Crew-hours*. The two charts of *Services* that pick a category call the menu *Category*, where it had the name of the *Service* filter. The list of reports hands the bar's choices to the report it opens, and a report hands them back. Every tab and report was opened from one year to all twenty-six: *Buy or rent* failed on one year that isn't over and now says it has no whole year, and a table of cells with more than ten columns takes the whole row. Left as it is: by term, the years from before terms were typed in are one tall *No term* column, and every year at once takes some seconds. *More filters* keeps its place when it is opened, as the maintainer asked: the fold holds only its name, and its menus are the next thing in the bar, on a row of their own. The maintainer then asked how to see SGA-funded events against the rest, a figure asked for often, which took two menus on Explore: Overview gained *SGA-funded and not*, the events of each fiscal year shown split that way (the maintainer's choice over a link to Explore or a count on the Clients chart). The chart then read as mostly not SGA-funded where the maintainer knew otherwise, because LNL's own events were in that group: they are now a gray group of their own on top (the maintainer's choice over leaving them out), each group in a color that stays its own, with the SGA-funded ones at the foot of the bar. It shows once finance's rule can tell LNL's own events apart, which takes the *LNL's own* box or a client category that counts as LNL itself.
- 2026-12-30: the maintainer asked that any figure open what is behind it, within reason. A bar, a cell or a row of a chart of buildings, services, kinds of event, client types or clients opens that group's events in the days the chart covers, as a year or a term already did. Every tile leads somewhere: the events or clients it counts, the report that has more (only for a reader who may open it), or the chart on the same tab. Left without a link: a chart of hours of the day or weeks of a term, of people, of money that came in, and a group that is no one thing (*Other*).
