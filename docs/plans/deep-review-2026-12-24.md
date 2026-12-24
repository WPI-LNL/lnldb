# Deep review, third pass (2026-12-24)

Status: **all six sweeps done.** Waits for the maintainer's review. Asked for by the maintainer to run once the rest of analytics was built. The second pass (`deep-review-2026-12-21-2.md`) covered the whole code base two days earlier, so this one looks hardest at what is new since: the analytics tabs, reports and workbook, what a client category counts as (events and finance), charges and the rules that sort them, and the two reports that moved from finance.

On `analytics-phases` itself, at the maintainer's request, and not on a branch of its own. Compared with `claudes-plan` (1536f8c8). Not pushed.

Security findings are in `deep-review-2026-12-24-private.md`, which git does not track.

## Progress

- Baseline (d7df900e): 4,203 tests, with only the three that always fail on Windows. `flake8 --select F,E722` clean outside old migrations. `makemigrations --check` clean. The migrations the branch adds pass forward and back on SQLite and MariaDB.
- Sweep 1, UI: done. Three readers photographed the analytics tabs, the reports and charges, and one page of each kind in the rest of the site, at phone, tablet and desktop width in both color modes, as an ordinary officer, a member and signed out. 4,218 tests, the same three failing.
- Sweep 2, speed: done. Two readers measured every analytics page and 617 pages of the rest of the site, before and after, on a copy of the database. 4,231 tests, the same three failing. No migration.
- Sweep 3, structure: done. Two readers went over the analytics app, which was written in one night, and everything else that changed since the last review with the longest and most deeply nested functions left. 4,225 tests, the same three failing. No migration. Nothing people see or do changed: 2,248 analytics answers for six sorts of reader, 492 drawn charts and 281 answers from the rest of the site were compared before and after.
- Sweep 4, documentation: done. Two readers checked every statement about analytics, and everything the new work made untrue in the rest of the docs, docstrings, help text and pages. 4,225 tests, the same three failing. The docs build with their one known warning. One migration, `finance` 0024, which changes help text only and was taken forward and back on SQLite and an empty MariaDB.
- Sweep 5, security and permissions: done. Two readers tried every address as every kind of user, on a copy, and read what changed since the last review. Nothing critical, high or medium was found outside what the earlier reviews list. The details and four questions are in a private file that is never committed (`deep-review-2026-12-24-private.md`, on the maintainer's machine only). 4,238 tests, the same three failing. No migration.
- Sweep 6, everything else: done. Two readers looked for what is wrong and not untidy. One worked out nearly every analytics tile, chart and report table for FY23 to FY27 with plain SQL, for all events and each side. The other read the whole diff outside analytics and walked the main paths from a request to a closed year. 4,257 tests, the same three failing. One migration, `events` 0101, forward and back on SQLite and two MariaDB copies.

## Summary

- **Covered:** every analytics page, report, CSV and the workbook in all six sweeps. In the rest of the site, everything changed since the last review, and one page of each kind, 617 pages for speed and about 1,100 address and method pairs for permissions.
- **Found:** nothing critical. The worst were figures that were wrong in small ways (days at once, impossible hours, the workbook's price of old events) and analytics pages that took up to twice the time they need. Security was seven small gaps.
- **Tests:** 4,203 before, 4,257 now. The same three fail on Windows as before (two need WeasyPrint, one is about path separators).
- **Not checked:** production itself, real PDFs, a real Microsoft sign-in, speed on MySQL, a real phone, and two real requests at the same moment. *Buy or rent*'s years to pay off, percentage charges on multi-bills and split charges were checked only on invented rows, because the data has none.

## Before merging

1. **Migrate.** This branch adds `events` 0099 to 0101, `analytics` 0003 to 0006 and `finance` 0024. All pass forward and back on SQLite and MariaDB. Until they run, the analytics and events pages give an error.
2. **Set up analytics** as in `deploy.md`: put the club's own client in the category *LNL itself*, then load the private list with `--dry-run` first.
3. **Look at three joke or worksheet events** whose made-up charges swamp *Every charge by what it was for*. Give them a kind that doesn't count in statistics.
4. **No package to install and no server setting to change.**
5. **People will notice:** some events move between student organizations, departments and LNL's own in finance's figures, because the client's category decides now. Totals don't change. *Event activity* and *Student organizations and departments* are under Analytics, and the old addresses lead there.

## Questions

Each says what I'd do, and none has been done. Four more are in the private file.

1. **LNL's own events on Money.** Ones SGA doesn't pay for count as *Charged*, though nobody is charged for them. Show them as a third part of the bar, leave them out, or keep it? I'd show a third part.
2. **Finance's *Departments*.** The *Events* and *Income and spending* reports count outside clients in it. Rename it *Departments and external*, as in analytics? I'd rename it. The help page explains it for now.
3. **The name *Sort the charges*.** It can read as putting them in order. Rename it *Place the charges*? I'd rename it.
4. **The admin's event form** lists every account in eight drop-downs: 2 MB and about 2 seconds. Use typed ids with a magnifying glass, as other admin forms do? I'd change it.
5. **The `CLAUDE.md` files.** Add these? In the root: analytics is charts and reports for officers and what charges were for, and a client category's `counts_as` decides what finance and analytics count its events as, never the price (`finance.models.client_type_answer`). In `events/`: copying a sub-rental or one-off sends `charge_copied`, and events never imports analytics. I'd add them.
6. **Films added twice.** Should bulk add warn when the same showings are there already, as new meetings do? I'd add it with the events overhaul.
7. **Old bill versions.** Bills saved while they lived in the events app can't be opened from the admin's history. Rewrite them with a migration, or leave the message? I'd leave it unless somebody needs one.

From the last review's list, the new code answers questions 2, 25, 28, 54, 61 and 78, and part of 14. Question 52 there is wrong: the survey dashboard does draw its chart.

## Fixed

### Sweep 1: UI (a00269b9)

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

### Sweep 2: speed (9c1796fa)

- **Analytics:** an event is loaded with only the columns something reads, what it booked comes as plain rows, and clients and prices are loaded only where a chart asks. Processor time for a page, three years then ten: Overview 169 to 120 ms and 354 to 201, Timing 111 to 70 and 328 to 141, Clients 272 to 130 and 609 to 286, Money 156 to 125 and 531 to 359, Crew 240 to 182 and 474 to 396.
- **Analytics:** percentage charges on multi-bills are priced together. Money over ten years went from 472 queries to 101 with 46 such charges, and the charges list from 440 to 77.
- **Analytics:** when a client was new is one query with no list of clients in it, 106 ms to 6 ms. The workbook works a cell's style out once a column, 1607 to 1083 ms over ten years. Heatmaps read the page's colors once a drawing and not once a cell.
- **Analytics:** 730 answers (410 mixes of choices, every CSV, every report and the workbook, for three sorts of reader) were compared before and after, and none differs.
- **Admin lists:** hours, crew chief reports, extras and surveys asked three queries a row (309 to about 10, 230 ms to 50). The people list asked 821 and asks 9, price lists 213 to 27, clients 136 to 14. Quotes, survey responses, radios and their logs, temp cards, key rings, the lockbox log, film showings, rule overrides and charge rules had the same fault.
- **My workorders:** a query for each client someone is on (a page that took 700 ms takes 460 for someone on many).
- **Finance:** a query for each line on a funding request's page and on the encumbrance form.
- **Client categories:** reading them costs finance's pages no query a row and at most one a page.

### Sweep 3: structure (77def871)

- **Analytics:** what a tab has to have is written down at the top of `charts.py`, and every tab has all of it. Every choice is a `Choice` read from the address, where some were fields of `Ask`.
- **Analytics:** finding charges (`charges.py`) is apart from drawing them (`money.py`), and the pages that sort them are `charge_views.py`. The long functions (loading the crew, the crew and To check reports, the workbook, drawing a chart) are split into named parts, and helpers written up to four times are written once.
- **Analytics:** every report takes the same question and gives back the same kind of answer, so the view has no special cases. The tests share one set of invented shows (`analytics/tests/util.py`).
- **Finance:** the client type rule asks the category in one place, and its cached list is an ordinary row in `apps.py`. The ledger's filters, a refused queue entry, saving opening balances and comparing two versions of a line are functions of their own.
- **Finance:** two helpers analytics uses have public names (`date_words`, `plural`).
- **Removed as unused:** the `get_item` template filter and `FRLineItemForm.BUDGET_ONLY`.
- **Small repeats:** a doubled test in the approval view, four hand-written file reads in `release.py`, and a hand-written walk of the templates in a test.

### Sweep 4: documentation (5c1b682b)

- **A wrong figure, found by checking the docs:** a row of hours too long to be real still counted toward *New people* and *Who stays* on the Crew tab, though the notes say it is left out. It is left out now, with a test.
- **Client type:** thirteen places in finance's docs, docstrings, help text and dashboard said the Workday fund alone decides it. They now say the category first, then the fund.
- **New help page,** *Client categories*: how to set a client's, what each counts as, and *Counts as* on one event.
- **Analytics help** is two pages, one for the charts and one for the reports and the workbook, in the order of the tabs.
- **The analytics reference page** is put in order, with how to add a tab, a report and a choice, what *To check* lists and what `load_analytics_choices` does. It no longer says the app keeps nothing.
- **Notes on the pages:** the rental fee, a purchase's years to pay off, client types and what the workbook does with an event's own client type are put right, and repeats are gone.
- **The map in `architecture.rst`,** the README and the developer data page describe the app as it is now.

### Sweep 5: security (c475d935)

- Seven small fixes, each with a test. Their details are in the private file.
- **Analytics:** every address is tested against each kind of reader (`analytics/tests/test_access.py`), and matches the menus and the docs.
- **Two reports:** *Event activity* and *Student organizations and departments* put the events you can't see on one line without a client's name, as the *Clients* report does. Totals are the same.
- **Workbook:** a multi-bill's charge says *Multi-bill* under Event, and a name with a character Excel can't hold no longer stops the download.
- **Sort the charges:** a form sent twice saves its parts once.

### Sweep 6: everything else (the commit with this line)

- **Timing:** *Days with events at once* counted only days an event started on, so two running past midnight together counted one day. *Busy weeks* had an almost empty row for the term before the years shown.
- **Overview:** a booking after this fiscal year fell under *No term* or vanished. It is counted in the line under the chart.
- **Money:** hiring that nobody has split or placed was missing from *Buy or rent* without a word. The line under it says how much. The tooltip no longer says a type with no price typed in costs $0.
- **Workbook:** *Full price* and *Charged* on events with the original 15% discount included hired gear and a fee the events app never charges.
- **Charges:** a split charge whose price changed later kept its old parts without telling anyone, and goes back on the list. A charge with no kind left in the admin still counts. A percentage on a multi-bill shows what it comes to and not $0.
- **Menus:** the Back button left the analytics menus on the last pick while the page showed the one before.
- **`load_analytics_choices`:** a mistake in the file is said plainly and saves nothing.
- **Client categories:** *LNL itself* could end up saying nothing if it was there before the migration. Migration 0101 fills it in only where it is empty.
- **Event's Billing tab:** the reason beside *Counts as* showed even when something else had decided it.
- **Pickers:** a person or client deleted while a form was open gave an error page (question 2 of the last review). The picker says so.
- **Billing and the queue:** a new multi-bill with no event ready to bill came back with no message. Settling a line that is already settled gives one clear message.
- **Admin:** opening a version of a record too old to read gave an error page, and says so now.
- **Small ones:** amounts in the balance messages are written as money, a refused status on *Add access* shows its error, and the Markdown help link is https.
- **Found in the last pictures:** the menu fix above printed a code comment beside every analytics menu. It is fixed, and a test covers every template.

## Left alone

### Sweep 1: UI

- Blue and brown bars are close in brightness. The order is the maintainer's (D15), and the tooltip and table name each part.
- *Event activity* and *Charges* keep one heading for the first column of every table, because their CSV is one table to filter.
- Finance's report pages keep their choices in a panel and not in the filter row. It is older than this branch and works.
- The 500 page is always light, on purpose.

### Sweep 2: speed

- Finance's Events page and Billing's Paid tab for all years are slow to draw (questions 15 and 16 of the last review).
- The crew chief report rule (`events.reports.duties`) loads whole people and events, about a fifth of the Crew tab's time over ten years. The Hall of Shame and the reminders read the same rows, so naming the columns needs care for a small gain.
- `icons.css` lists every icon, because a quick link can use any of them.
- Django's own delete pages in the admin ask thousands of queries for a category. Nobody opens them often.

### Sweep 3: structure

- The admin's querysets that load a list's relations each differ for a reason. Most already use Django's own setting for it.
- `work_split` and `activity_trends` are long, but each builds one report from top to bottom.
- Finance's dashboard, upload and queue views are long and read in order. Splitting them means passing five or six values around.

### Sweep 4: documentation

- The root, `events/` and `finance/` `CLAUDE.md` files. Nothing in them is untrue, but a few lines would help (question below).

### Sweep 5: security

- What was found and left on purpose is in the private file.

### Sweep 6: everything else

- Rolling back `events` 0100 stops if an event's own category is *LNL itself*. Change that category first.
- The same form sent twice makes two events or two bills, if the browser's guard is off or six seconds pass.
- Two old Django spellings in finance's first migrations stop working in Django 6.0. That is for that upgrade.
- A client name with `*`, `?` or `~` in it is a wildcard in the workbook's lookup.
