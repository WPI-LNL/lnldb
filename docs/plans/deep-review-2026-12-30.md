# Deep review of analytics (2026-12-30)

Status: **all six sweeps done, waiting for the maintainer's review.** A six-sweep review of the analytics code only, asked for by the maintainer after the filters were gone over: the `analytics` app, its templates, `analytics.js`, its styles and its docs.

On `analytics-fixes` itself, as the third and fourth reviews were on their branches, with a commit after each sweep. Compared with `claudes-plan`. Not pushed.

Security findings are in `deep-review-2026-12-30-private.md`, which git does not track.

`deep-review-2026-12-27-2` is not merged yet and changed five analytics files in small ways (a placeholder, the print header's name, one button's place, two lines of `reports.py` and `analytics.js`). Those places were left as they are here, so the two don't conflict.

## Progress

- Baseline (322a4a90): 5,876 tests, with only the one that always fails on Windows (`accounts`, path separators) and 9 skipped. `flake8` on the app has two old notes in the tests (a blank line each) and nothing else.
- Sweep 1, UI: done. All 19 analytics pages were photographed at desktop and phone width in light and dark mode (76 pictures, no errors, no sideways scrolling), and the phone pictures looked at. Link heights were measured on a touch screen at 375px. Two rows were too short to press: a chip under *Applied* (20px) and a question under *Where to find* (18px, packed). They are 34px and 39px now, in a touch-only rule. The jump links, the tiles and *Figures* were already 40px or more. Not looked at: a tablet width, and a narrower phone.
- Sweep 2, speed: done. A reader measured every tab, six reports, the workbook and the charges page on a copy: 16 to 44 queries and 0.06 to 0.26 seconds a page, but Money at 99 queries and 0.38 seconds and the workbook at 0.56. No page asks the database more as its lists grow, no query hides in a template, both scripts have `defer`, and a redraw adds no listener. Fixed: the list of buildings, services or kinds behind a chart's links is read once a page and not once a chart, and a tab's menus are built once and not twice. Left alone, with why, under *Left alone*. Not measured again after the fix, since signing in to measure writes a session row to the copy; the tests that hold the query counts pass.
- Sweep 3, structure: done. A reader checked every caller of what recent changes may have left unused. Fixed, with nothing a reader of the pages sees changed: Overview's load still asked what its first chart counts and splits by, which is fixed at events by kind since Explore took the rest, so five branches that never ran are gone; an import kept only for one test is gone; "is this menu off its first choice" was written five times and is `Select.is_set`; the year 1990 stood twice with no name and is `EARLIEST`. Checked and still used: `YEARS`, every context key the page passes, every analytics style.
- Sweep 4, documentation: done. A reader checked every statement in the reference page, the two help pages, the app's `CLAUDE.md`, the bar's paragraph of `DESIGN.md` and the docstrings and comments of the code the filters work touched, against the code. 18 were stale, all from the last week's changes: the help page still put *Count*, *Split by* and *Service value* on Overview, named a category menu *Service*, and left Explore out of the list of tabs; the reference page said *Per* is a term or a year where it has months too, put `SPLITS` in the wrong file and called Events the one narrowed report; six docstrings and comments spoke of the first Overview chart, an *Up to* menu or `?years=`. All are corrected. Not read line by line: `workbook.py`, `what_if.py`, `payments.py`, `charges.py`, `timing.py`, `models.py` and most of `reports.py`. The docs were not built.
- Sweep 5, security and permissions: done. A reader tried every route, page, CSV and POST as eight kinds of reader on a copy, with every change rolled back, and read the new code for what it could let out. Nothing critical, high or medium. Two low findings are fixed with a test, and one question is left for the maintainer. The details are in the private file.
- Sweep 6, everything else: done. A reader tried the Years filter in 22 ways, compared every linked list of events with the bar, cell or tile that leads to it under eight narrowings of the page, and read the forms, the script and the new tests. The years, the forms and the script held. Seven mismatches were in the links added the same day, and are fixed below. 5,876 tests, the same one failing.

## Summary

- **Covered:** the `analytics` app, its templates, script, styles and docs, in all six sweeps. 19 pages photographed, every tab and six reports measured, every route tried as eight kinds of reader.
- **Found:** nothing critical or high. The worst were links that listed more events than the figure that led to them, in three cases, all in code one day old. Two low security findings, in the private file.
- **Tests:** 5,876 before and after, with only the one that always fails on Windows.
- **Not checked:** MySQL, the docs build, a real phone, a tablet width, the workbook opened in a spreadsheet, and the speed after sweep 2's fix.

## Before merging

Nothing to migrate, install or set. People will notice: a service's bar has no link on a page already narrowed to a service, *The typical event* has no links, and Money's *SGA-funded, not charged* tile goes to the chart below it and not to a report.

## Questions

1. **A tile of service value leads to a list whose values leave the rental fee out.** The tile adds LNL's fee on sub-rentals unless *Without rental fee* is picked, and the Events report, like every report, never has it. So the list's total is lower than the tile on a year with sub-rentals. Choices: (a) leave it and say so, (b) let the Events report take the fee, (c) no link while the fee is in. Recommended: (a), since the help page already says reports never have the fee, and (b) breaks the rule that reports agree with each other. Done meanwhile: (a), and the reference page says it. **Answered 2026-12-31:** the totals have to agree, so (c): the tile has a link only *Without rental fee* (`charts.value_leads`). Built.
2. **Overview's foot still explains Full price, Charged and Crew-hours,** which only Explore counts now. Choices: (a) leave them, (b) move them to Explore's foot only. Recommended: (b). Left as it is, since it changes what a page says. **Answered 2026-12-31:** (b). Built.
3. One more question is in the private file.

## Fixed

- Sweep 1 (1980b63c): a chip under *Applied* and a question under *Where to find* are tall enough to press on a touch screen.
- Sweep 2 (e78b061a): the list behind a chart's links is read once a page; a tab's menus are built once.
- Sweep 3 (ec8a1386): Overview's load lost five branches that never ran; `Select.is_set`; `EARLIEST`.
- Sweep 4 (e611dff2): 18 stale statements in the help page, the reference page and the code's comments.
- Sweep 5 (87d3875b): two low security findings, each with a test.
- Sweep 6: a service's bar has no link on a page narrowed to a service or to one thing booked, where the link listed more events than the bar counted. A name two buildings or two service categories share has no link, where it led to one of them. *The typical event* has no links, since it leaves out events with nothing priced. Money's *SGA-funded, not charged* tile leads to the chart under it, where it opened a report that ignored how the page was narrowed. `?upto=` this fiscal year draws no warning. A setting that isn't a choice (`?fee=`) draws one. Two tests that could not fail were made to test something or removed, and the test of the value tile no longer compares a figure with itself less zero.

## Left alone

- **Money reads the price lists three times and asks a few queries for each year** (99 queries). The repeats are inside finance's functions, which analytics must call and not copy. About a tenth of a second.
- **The services list is read up to four times on Services,** and the equipment types twice on Money. One small query each.
- **Resting the pointer on a tab draws that tab on the server,** so the click is instant. One at a time, not on a saving connection.
- **A report's wide table scrolls sideways on a phone.** It is the shared report table.
- **`selects()` that returns nothing on five tabs,** and the `counting` argument of Overview's still-to-come: tidier gone, but the docs and a test name the six things a tab has.
- **The few places `deep-review-2026-12-27-2` changed,** so the two merge cleanly.
