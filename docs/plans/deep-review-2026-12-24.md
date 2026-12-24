# Deep review, third pass (2026-12-24)

Status: **under way.** Asked for by the maintainer to run once the rest of analytics was built. The second pass (`deep-review-2026-12-21-2.md`) covered the whole code base two days earlier, so this one looks hardest at what is new since: the analytics tabs, reports and workbook, what a client category counts as (events and finance), charges and the rules that sort them, and the two reports that moved from finance.

On `analytics-phases` itself, at the maintainer's request, and not on a branch of its own. Compared with `claudes-plan` (1536f8c8). Not pushed.

Security findings are in `deep-review-2026-12-24-private.md`, which git does not track.

## Progress

- Baseline (d7df900e): 4,203 tests, with only the three that always fail on Windows. `flake8 --select F,E722` clean outside old migrations. `makemigrations --check` clean. The migrations the branch adds pass forward and back on SQLite and MariaDB.
- Sweep 1, UI: done. Three readers photographed the analytics tabs, the reports and charges, and one page of each kind in the rest of the site, at phone, tablet and desktop width in both color modes, as an ordinary officer, a member and signed out. 4,218 tests, the same three failing.
- Sweep 2, speed: not started.
- Sweep 3, structure: not started.
- Sweep 4, documentation: not started.
- Sweep 5, security and permissions: not started.
- Sweep 6, everything else: not started.

## Summary

To be written when the six sweeps are done.

## Before merging

## Questions

### Sweep 1: UI

- (UI) *Sort the charges* can read as putting them in order. Rename it *Place the charges*? I'd rename it. Left as it is.

## Fixed

### Sweep 1: UI

- **Charts:** milestone lines were drawn too far right, a quarter of a year out on a ten-year chart. They sit on their day, and close ones no longer write their numbers over each other.
- **Charts:** a tooltip repeated a name the axis had cut short. It has the whole name.
- **Charts:** picking from a menu lost the keyboard's place, and changing a menu at the top after one on a chart jumped down to that chart. The menu that was used keeps the focus, on every page with such a menu, and the top menus go to the top.
- **Charts:** on a phone up to five menus stacked in ragged rows. They sit two to a line. Every card had an empty strip at its foot. Heatmap column names were tilted when they had room.
- **Charts:** in dark mode the bars for events still to come were the brightest. They are faint in both modes.
- **Charts:** split by service, the lines fell to zero in terms still to come. They stop at today.
- **Charts:** *Who stays* and *New people* don't follow the building, funding and partition choices, and now say so when one is set.
- **Words:** several lines under charts said something that wasn't so (no events you can see, credits in the table, worked in two terms).
- **Reports:** a long table printed a nearly blank first sheet and repeated its total on every sheet. Fixed in finance's reports too.
- **Reports:** picking a fiscal year for *Student organizations and departments* did nothing while dates were set.
- **Reports:** tables have real headings, films have the Projection bar, warnings link to where they are put right, and the long *Clients* report has a box to find a client.
- **Charges:** saving, canceling and going back keep the list's filters. A charge that isn't gear could keep equipment parts. The form marks its errors as other forms do. *Go by the rules* is *Let the rules decide* and asks first, because it deletes the parts.
- **Charges:** no tab was lit on the list or a charge's page. *Money* is.
- **Client categories:** the *Counts as* boxes cut off the reason, and warnings read "a External".
- **Workbook:** it prints one page wide, says which year isn't over, and a client's type is picked from a list. A mistyped type dropped the client out of the summaries without a word.
- **Search:** "charts" found no page once the tab was renamed. It and "graphs" find Analytics.
- **Surveys:** the dashboard's lines were too faint (about 2:1) and one read as Projection's purple.
- **My workorders:** an empty section says *None yet* where it showed a bare table heading.
- **Finance:** the dashboard's note about client types was out of date, and undoing one entry asked to "Remove all 1 entry".
- **Top bar:** with every area shown it was wider than the page at about 1000 pixels. The search box is narrower there.

## Left alone

### Sweep 1: UI

- Blue and brown bars are close in brightness. The order is the maintainer's (D15), and the tooltip and table name each part.
- *Event activity* and *Charges* keep one heading for the first column of every table, because their CSV is one table to filter.
- Finance's report pages keep their choices in a panel and not in the filter row. It is older than this branch and works.
- The 500 page is always light, on purpose.
