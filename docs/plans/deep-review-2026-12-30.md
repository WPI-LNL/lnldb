# Deep review of analytics (2026-12-30)

Status: **under way.** A six-sweep review of the analytics code only, asked for by the maintainer after the filters were gone over: the `analytics` app, its templates, `analytics.js`, its styles and its docs.

On `analytics-fixes` itself, as the third and fourth reviews were on their branches, with a commit after each sweep. Compared with `claudes-plan`. Not pushed.

Security findings are in `deep-review-2026-12-30-private.md`, which git does not track.

`deep-review-2026-12-27-2` is not merged yet and changed five analytics files in small ways (a placeholder, the print header's name, one button's place, two lines of `reports.py` and `analytics.js`). Those places were left as they are here, so the two don't conflict.

## Progress

- Baseline (322a4a90): 5,876 tests, with only the one that always fails on Windows (`accounts`, path separators) and 9 skipped. `flake8` on the app has two old notes in the tests (a blank line each) and nothing else.
- Sweep 1, UI: done. All 19 analytics pages were photographed at desktop and phone width in light and dark mode (76 pictures, no errors, no sideways scrolling), and the phone pictures looked at. Link heights were measured on a touch screen at 375px. Two rows were too short to press: a chip under *Applied* (20px) and a question under *Where to find* (18px, packed). They are 34px and 39px now, in a touch-only rule. The jump links, the tiles and *Figures* were already 40px or more. Not looked at: a tablet width, and a narrower phone.
- Sweep 2, speed: done. A reader measured every tab, six reports, the workbook and the charges page on a copy: 16 to 44 queries and 0.06 to 0.26 seconds a page, but Money at 99 queries and 0.38 seconds and the workbook at 0.56. No page asks the database more as its lists grow, no query hides in a template, both scripts have `defer`, and a redraw adds no listener. Fixed: the list of buildings, services or kinds behind a chart's links is read once a page and not once a chart, and a tab's menus are built once and not twice. Left alone, with why, under *Left alone*. Not measured again after the fix, since signing in to measure writes a session row to the copy; the tests that hold the query counts pass.
- Sweep 3, structure: done. A reader checked every caller of what recent changes may have left unused. Fixed, with nothing a reader of the pages sees changed: Overview's load still asked what its first chart counts and splits by, which is fixed at events by kind since Explore took the rest, so five branches that never ran are gone; an import kept only for one test is gone; "is this menu off its first choice" was written five times and is `Select.is_set`; the year 1990 stood twice with no name and is `EARLIEST`. Checked and still used: `YEARS`, every context key the page passes, every analytics style.
