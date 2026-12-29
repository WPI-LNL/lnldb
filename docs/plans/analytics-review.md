# Analytics after the maintainer's review

Status: **every phase built 2026-12-24** on `analytics-phases`, a commit after each, at the maintainer's request. Merged into `claudes-plan` (f14d2cea) and pushed. Waits for review: the other developer has more to look at (2026-12-28).

The maintainer went through every analytics page, report and the workbook on a local copy, and compared them with what exec and SGA have asked for this year. The review itself has real figures and names in it, so it is not in the repository. This plan is what it asked for, without them.

## What was asked

1. **Figures that are wrong or mislead.** *Who stays* puts a percent sign on a head count. LNL's own events are counted three ways. *Billed* and *Service value* stand side by side in the split report and are not the same kind of figure. Crew-hours are given as if every event had its hours in.
2. **Hard to dig into.** A number doesn't lead to the events behind it. The menus at the top are lost when you change tabs. An address with a mistyped choice shows everything and says nothing.
3. **Too few ways to cut it.** Only the last 3, 5 or 10 years. Only building, funding and partition narrow a page. The typical event is pooled over every year asked for. Hired-in gear is in dollars only: not how often, nor who paid.
4. **The SGA picture is on four pages,** and nothing can be kept as it stood on the day it was given to SGA.
5. **Gaps:** film attendance and cost per person, projectionist training over time, what volunteer hours are worth.
6. **Words exec doesn't use:** *Partition*, *Place the charges*, *External wear percentage*.
7. **The workbook's Events sheet** has no building, term, kind, crew-hours or notice.

## Decisions

| # | Decision | When |
|---|---|---|
| R1 | Every phase is built in one go, with a commit after each, on `analytics-phases`. | Maintainer, 2026-12-24 |
| R2 | *Partition* stays: it is finance's word across the site. *Place the charges* becomes *What charges were for*. *External wear percentage* becomes *Department and external share*. | Maintainer, 2026-12-24 |
| R3 | **Film attendance is not built yet.** Attendance is counted in MyWPI (CampusGroups), and finance already knows what the rights cost, so a typed box for each would be a second copy of both. It needs more thought: see "Open". | Maintainer, 2026-12-24 |
| R4 | **Data is put right by hand on production,** not by code or a migration: a client's category, an event's kind, a building's name, a charge's parts, a purchase price. *To check* lists what needs it, with a link to each. | While building |
| R5 | **The split report gives two shares,** of the work (service value) and of what was charged. The share LNL has said in public matches the second on the local copy, and the page only showed the first. Which one LNL quotes is exec's to agree. The maintainer chose (2026-12-28): both, the share of what was charged first. | While building |
| R6 | The menus at the top follow you from tab to tab, by the address (`Area.carry` in `data/navigation.py`), not the session, so a link still says everything. | While building |
| R7 | A page can end at any fiscal year (*Up to*). A past year is read as it stood on its last day, so every chart, tile and report works unchanged. | While building |
| R8 | **Any report can be kept as it stands** (*Keep a copy*): the figures are stored, with who kept them and when, and a kept copy never changes. | While building |
| R9 | **Not built,** because the database has nothing to build them from: LNL against outside vendors (no quotes on file), who wants to work which events (the events overhaul's interest work), estimate against final cost and the rain line (the overhaul), facts about equipment for a funding request (the equipment's own inventory), and how counts change when parts of one event become a group (the overhaul). | While building |

## Phases

1. **Wrong figures, words and warnings.** The percent sign, the two renames, a warning when no client counts as LNL's own, charged beside billed with a share of each, events with no hours said under the crew-hours chart and listed in *To check* (with clients that have no category and equipment types with no purchase price), a warning for a choice in the address that isn't one, and the menus kept from tab to tab.
2. **More ways to cut it.** *Up to* a fiscal year, and client type, kind of event and service at the top of every tab. One client by a link. The typical event by fiscal year. Hired-in gear by how often and by who paid. The workbook's extra columns.
3. **The events behind a number.** One list of events that takes the same choices as the tabs. A bar and a row of figures lead to it.
4. **SGA-funded work on one page,** a report for a fiscal year, a term or any dates, and a kept copy of any report.
5. **Crew.** Projectionist training given each year by level, and what the hours would be worth at an hourly figure typed in the admin.

## Open

- **Film attendance and cost per person** (R3). Choices to weigh: read a file exported from CampusGroups for each night, or type the one number from it; and take the rights cost from the expenses finance has linked to the event, which would be the first time analytics reads the ledger (D6 and D7 of `event-analytics.md` say it never does), or have finance's own reports give cost per person. The maintainer will ask the other developer (2026-12-28). *Planned 2026-12-29 in `film-attendance.md`: a typed number, costs linked to the film showing, and a per-film total in analytics.*

## Progress

- 2026-12-24: plan written.
- 2026-12-24: **Phase 1 built.**
  - *Who stays* shows its head count without a percent sign: a series in a table of percentages can say it is a count (`Answer.rows` gives each figure's unit).
  - The two renames (R2).
  - A warning on every tab, the split report and *To check* while no client is in a category that counts as LNL's own. That one missing step was behind all three ways LNL's own events were counted.
  - The split report has what was charged (less hired gear), the hired gear, and a second share (R5). Outside clients have a row of their own once there are any.
  - Crew-hours say how many of this year's events have no hours in. *To check* lists those, clients in no category and equipment types with no purchase price.
  - A choice in the address that isn't one is said at the top of the page.
  - The menus at the top follow from tab to tab (R6).
  - The online Help has no analytics pages because it is built from `master`. They are in `docs/help/analytics/` and go out with the deploy.
- 2026-12-24: **Phase 2 built.**
  - *More filters* on every tab: *Up to* a fiscal year (R7), *Client type*, *Kind of event* and *Service*, and one client by a link. They are closed until one is used, so the row of menus is no longer than it was.
  - Client type, service and client are read by code, not a query, so those three cost about a second on the local copy when picked.
  - *The typical event* can be split by fiscal year. With *Client type* set to student organizations, that is the size of their events before and after a change.
  - The *Charges* report says how many times each type was hired and who paid, by the event: its client from SGA's money, its client otherwise, or not in the event's price at all.
  - The reports of the last few years take *Up to* as well.
  - The workbook's *Events* sheet has the term, kind, building, crew-hours and days of notice.
- 2026-12-24: **Phase 3 built.**
  - A new report, *Events*, lists the events of a fiscal year or any dates, with every menu a tab has. It names only the events the reader may see, and the rest are one line, so its total is every event's.
  - A year or a term of a chart leads to it, by a click on the bar and by a link under *Show figures*, narrowed as the page was. The two charts of *Crew* the menus don't narrow have no links (`Chart.events`).
  - Each row of *Who the work was for* in the split report leads to its events.
  - Not done: a link from one segment of a stacked bar (the list's own menus narrow it instead), and links from the rows of *Event activity*, *Clients* (a client's page already lists its events) and the tiles.
- 2026-12-24: **Phase 4 built.**
  - A new report, *SGA-funded work*: the events, clients, service value, what was not charged, the typical event and crew-hours of a fiscal year or any dates, and a row for each client that leads to its events.
  - *Keep a copy* on every report (R8). A copy is the report's CSV as it stood, with who kept it and when, listed under *Kept copies* on the Reports tab. Migration `analytics.0007_kept_report`.
  - Decided while building: a copy is what its keeper saw, so somebody else opens it only with `events.view_hidden_event` and `events.view_event_billing`. It keeps the tables, not the tiles above them. It is deleted in the admin, not on the page.
- 2026-12-24: **Phase 5 built.**
  - *What the hours are worth*: a third choice on the crew-hours chart and a table of the Crew report. The hourly value is a list in the admin (`HourValue`, a day and a figure), so it can change from year to year, and nothing shows until one is typed in.
  - *Projectionist training*: a chart on the Crew tab and a table of the Crew report, the PIT levels passed each year by level.
  - Migrations `analytics.0008_hour_value` and `0009_officer_lists`, which lets the Officer group edit the hourly values and rename or delete kept reports in the admin.
  - Not built: how many people hold each level today. The Projection pages already say that.
- 2026-12-24: **Checked.** The whole suite passes but the three tests that always fail on Windows. The three migrations go forward and back on an empty SQLite database, a copy with rows, and both on MariaDB. Rolling back leaves the Officer group's new rights, as 0006 does. The changed pages were looked at in light and dark at desktop and phone width.
  - Found while looking: the share of what was charged left hired gear out, which reads far higher than the share anyone gets by adding up bills. The tile now gives both.
  - Not checked: the click on a bar in a real browser (the links under *Show figures* are tested), and *Keep a copy* by hand (it is tested).
- 2026-12-24: **Faster, and no jump.** Asked for after the review: the pages should feel quick, and a menu sent the page to its top and back down.
  - A menu, the partition switch and a tab now draw the page in place (`go` in `analytics.js`). Nothing reloads, the page stays where it was, and the address changes as before.
  - Charts are drawn at once. Chart.js grew them for a second on every load.
  - A tab is fetched when the pointer rests on it.
  - Client type, service and client cost less when picked: an event's client is read from what was loaded with the list (`finance.models.client_of`), and a service alone loads no clients.
  - Left alone: the tabs' own loading, which is a fifth of a second or less on the local copy.

## Before merging

- Migrate: `analytics.0007_kept_report`, `0008_hour_value` and `0009_officer_lists`.
- Type in at least one volunteer hour value in the admin, or *What the hours are worth* stays empty.
- The data steps only a person can do, all listed by *To check*: put LNL's own client in a category that counts as LNL itself, give the other clients a category, split the mixed charges, and type in purchase prices. Add milestones in the admin for the days that explain a change.
