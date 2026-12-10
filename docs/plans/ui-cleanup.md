# LNLDB UI cleanup: one look across the whole app, based on finance

Branch: `claudes-plan` (from `django-5.2`, which already holds `finance`, `bootstrap-update`, `ui-overhaul` and `remove-workshops`). Mode: Operate (public pages: Read). Brief agreed 2026-12-09. Status: **done**, commits 8cad6e4, ce539bf, 2e31b1e, a04c649, 0a0eece, f15682a and the phase 7 commit.

## What was asked
Clean up the UI and UX of the whole app so every part looks and works the same: fonts, spacing, colours, and the higher-level patterns. A cleanup, not an overhaul: the layout and navigation from parts 1 and 2 of the overhaul stay. The user likes finance's look, so finance is the base: everything else moves towards it, without copying it wholesale.

## Decisions (user, 2026-12-09)
- **Finance is the reference look.** Its tokens, type scale, button rules, panels and table heads become the site's. Finance keeps what only finance needs (parentheses for money out, its filter bar, its wording rules, the `fin-x` row remover, burndown bars).
- **One date and time format:** `Sun, Jun 9, 2019 · 1:00 PM`. Weekday where the day matters (events, meetings, schedules); left out for record timestamps (submitted, updated, history), which read `Jun 9, 2019 · 11:24 AM`.
- **Scope:** every logged-in page, plus login and error pages, public pages and client pages (workorders, bills). Emails and PDFs are out, except where a shared date format reaches them.
- **Branch:** `claudes-plan`. Every branch the user named (and `master`, `dillan-fixes`, `dillan-fucking-around`) was already contained in `django-5.2`; nothing to merge. `print-in-colour` (one commit, df8d8a0) was built on Bootstrap 3's stylesheet, which the port deleted, so it can't merge; its intent (print in colour, at desktop layout) is rebuilt on Bootstrap 5 in phase 1.
- **Type size:** finance's 13px body everywhere in the logged-in app.

## Claude's calls (change any at review)
- **Type scale (finance's, plus one step):** 11 small capitals (table heads, field labels, tile labels), 12 captions, help text and buttons, 13 body text, tables and forms, 14 panel titles, 16 a section's title on the page (finance has no sections outside panels; Home and record pages do), 20 page titles, 19/22 figures in tiles. Public and client pages keep a 15px reading size with the same fonts and colours.
- **Colours:** finance's tokens become the site's (`--lnl-text`, `--lnl-muted`, `--lnl-faint`, surfaces, borders, accent, ok, warn, alert, projection), light and dark. The `--fin-*` names stay as aliases, so finance's 57 KB stylesheet keeps working untouched until phase 5. Text clears 4.5:1 in both modes. The navbar keeps LNL yellow.
- **Buttons by position:** 30px standard, 22px inside table rows, panel heads and alerts; no `btn-sm` chosen button by button. Blue for the one main action of a group, outline for others, link for quiet ones, red link for removing, solid red only on a final delete. One icon per meaning (finance's dictionary, extended: `person-plus` add a person, `box-arrow-up-right` external).
- **Empty values:** a grey dash for "nothing here" (today: "None", blank, a lone "(", empty headings). A section with nothing in it shows one plain line ("No events yet") or is left out, never a bare heading.
- **Labels:** sentence case everywhere ("Internal notes", "Name and location", "LNL contact", "Start date"). Model `verbose_name`s are not touched (that would make migrations); labels are fixed in forms and templates.
- **Cancel** is an outline button next to Save on every form, never an underlined link.

## Inventory (2026-12-09, measured)
165 templates. 145 inline `style=` attributes, 19 `<style>` blocks, font sizes in pt (8pt to 20pt) and em. Tables: 39 `fin-table`, 13 `lnl-table`, 25 plain `table`, 27 striped or bordered. Headings: 73 h1, 101 h2, 41 h3, 21 h4 used for the same roles. Dates in five formats. Survey charts drawn in colours that disappear on the dark background. Event detail tables indented differently from member and client ones. Event edit form full width, meeting form 64rem.

## Phases (one at a time, stop for review after each)
1. **Foundations, CSS only.** Site tokens and type scale in `lnl-theme.css`, built from finance's; `--fin-*` aliased to them; buttons by position; flat alerts; table heads in small capitals; one tag/status style; panels (`lnl-panel`, the shared version of `fin-panel`). Checked on every area's pages, light and dark, desktop and phone.
2. **Shared formats.** Dates and times through `lnldb/formats/en` and two template filters; empty values as a grey dash; Yes/No; sentence-case labels in forms and templates.
3. **Shared components.** One page-header partial (finance's `base_titled` draws it too); a facts list for key/value details (replacing the event detail table, member and client contact tables); stat tiles; all tables onto `lnl-table`; empty states; form width, form footer and Cancel; inline styles and `<style>` blocks moved into the stylesheet (except column widths and script-toggled values, finance's own rule).
4. **Area by area.** Home, Events (list, event page and its tabs, edit form, workorders, surveys), People (members, training, projectionists, MDC, Secretary), Meetings, Equipment, Search. Each page checked against the rules above.
5. **Finance onto the shared base.** Finance's header, panels, tables and buttons come from the shared classes; `finance.css` keeps only what is finance's own. `finance/tests/test_ui_rules.py` still passes.
6. **Login, error, public and client pages.** Same tokens, reading size, no `<style>` blocks.
7. **Rules written down and enforced.** `docs/develop/front-end.rst` gets the design rules (tokens, scale, buttons, icons, empty values, dates); `data/tests/test_front_end.py` checks the ones a test can (no `btn-sm` outside the known exception, no pt font sizes, no `<style>` in templates, no "None" printed for empty values in shared partials). Final pass: every known page, light and dark, desktop and phone.

## Boundaries
No change to navigation, page structure or what anything does. No model or migration changes. Finance's wording and figure rules unchanged. No real data in screenshots or docs.

## Progress
- 2026-12-09: survey done (scripted counts plus screenshots of 20 pages on a copy of the database); plan written; branch `claudes-plan` created.
- 2026-12-09, phase 1 built (CSS and docs only, no template changes):
  - `lnl-theme.css`: finance's colour tokens as `--lnl-*` (light and dark) plus chart colours; Bootstrap's body, muted, border and quiet-background variables pointed at them; type tokens `--lnl-fs-*` and 13px body; bare h1 to h6 inside `.content` on the scale (through `:where()`, so a titled heading such as `.fin-page-title` still wins); `.lnl-label` small capitals; tabular figures in tables; selection and `accent-color` from the palette.
  - Buttons sized by position: 30px, or 22px in table rows, list rows, card heads, section heads and alerts; `btn-sm`/`btn-lg` folded in. Flat alerts in the token tints (moved out of `finance.css`). Every `.table`: 5px 8px cells, column names in small capitals on a quiet band. Cards as finance's panels (3px corners, quiet head, no cap background). Corners 3px site-wide. Status labels, tags and Bootstrap badges in finance's tag shape. Page header gets finance's rule underneath. Font sizes in the theme moved onto the tokens.
  - `finance.css`: its colour blocks replaced by `--fin-*` aliases of the site tokens (same values, so finance looks the same); its alert rules removed (now site-wide).
  - `local_styles.css`: print in colour at desktop width scaled to 75%, bars, buttons and footer left off the paper (the intent of `print-in-colour`); dead rules removed (old search results with pt sizes, calendar widget colours, nav pair, jumbotron extras, flexfix, page-nav); unused coloured-card variants removed from the theme.
  - Docs: `docs/develop/front-end.rst` (what the theme holds, where colours live), `docs/reference/finance.rst` (where finance's colours now come from).
  - Checked: Home, event page, event edit, client, meeting form, surveys, finance dashboard in light and dark at 1400px, and phone width; finance unchanged. `data.tests.test_front_end` and `finance.tests.test_ui_rules` pass.
  - Committed as 8cad6e4. The user then asked for every remaining phase in one go, a commit after each, and for dead or unused CSS, HTML and code to be removed along the way (2026-12-09).
- 2026-12-09, phase 2 built (dates, empty values, wording):
  - `lnldb/formats/en/formats.py`: `Jun 9, 2019 · 1:00 PM` as the default date and time. `lnldb_tags`: `when`, `day`, `daterange` (and `format_range` for Python) for the weekday form, `or_dash` for the grey dash. `Event.datetime_nice` uses the same range (it was in UTC and US-numeric).
  - Page templates moved off nine other date formats (`P`'s "1 p.m.", `F j`, `N j`); the event list's dates are `when` (weekday, one line); the footer's "generated" stamp too. Emails and client PDFs keep theirs.
  - "None", "N/A", "True" and "False" on the event page, its files tab and billing notes, and the PIT schedule replaced by the dash, Yes or No; the files tab's "Link" button is an outline Download.
  - Sentence case: 108 headings, column names, labels, tabs and buttons in templates and 69 in Python form layouts (events, accounts, projection, pages). Names and abbreviations kept; finance's "SGA Funding" tab kept (the Treasurer's name). The event list's labels no longer pass through `|title`. Two tests updated for the new wording.
  - Docs: `docs/develop/front-end.rst` "Dates, times and empty values"; `finance/CLAUDE.md` says where the colours live now.
  - Checked: crawl of about 170 pages on the database copy finds no "None", "a.m./p.m." or month-with-dot dates left outside emails and PDFs; full suite only the 8 known Windows failures.
  - Committed as ce539bf.
- 2026-12-09, phase 3 built (shared components, dead code):
  - Dead templates removed (nothing renders them): `base_page.html`, `jumbotron.html`, `cats.html`, `kitty.html`, `ext_orgs.html`, `too_late.html`, `myeventfiles.html`, `form_crispy_cbv_helpers.html`, `formset_grid.html`, `formset_office_hour_updates.html`, `modals/pricelist.html`, `email_tmpl/`, `emails/meetingnotice.html`, the Snipe check-in/out receipt PDFs and Watson's result templates. Dead static files removed: unused favicon sizes, `Thumbs.db`, Bootstrap 3 glyphicon sprites, old GIFs, `bootstrap-formhelpers-phone.js`. Kept: `ccoffice.pdf` and `training_manual.pdf` (may be linked from outside). Dead CSS rules removed (`lnl-breadcrumb`, `lnl-pager-at`, `fin-topbar-nav`, `fin-field-sm/md`, Tippy).
  - The calendars: FullCalendar 6.1.22 self-hosted in `static/vendor/` (it, Popper and Tippy.js came from jsdelivr and unpkg); one partial (`partials/_calendar.html`) for both pages, event details in Bootstrap's tooltip, a key and Subscribe dialog as partials, status colours as tokens (`--lnl-cal-*`), FullCalendar's buttons as outline buttons. The internal calendar's own row of list buttons (a copy of the views row) is gone; its projection filter matches the list's.
  - `<style>` blocks out of the form templates, `form_crew_add.html`, the calendars and the event page's billing tab; the billing tab's tiles are the new shared `lnl-stat` tiles. 33 inline styles swapped for the utility class that says the same.
  - Tables: no stripes or borders; a header row moved into `<thead>` (24 tables); label/value tables are `lnl-facts-table` (event detail, member, client, bill payment form, secretary).
  - Buttons: `btn-sm`, `btn-lg` and `form-control-sm` out of page templates and Python forms (position decides size); fields are 30px like buttons; green, amber and stray red buttons recoloured by meaning (Add row, Complete, Yes!, Reset date, Impersonate, Revoke, Remove, Delete); Cancel is an outline button everywhere (`_form_cancel.html`, meeting form).
  - The event and approval forms and the projectionist form use the shared form width. The bill payment form (client page) rewritten on the shared header and facts table: it used made-up `<row>` and `<col-md-12>` tags.
  - Docs: `docs/develop/front-end.rst` "Shared pieces" and FullCalendar in the vendor table. Three tests followed the class names.
  - Checked: crawl shows no new errors (the quote PDFs fail locally for want of WeasyPrint, as before); calendar, bill payment, review and Home in light and dark.
  - Committed as 2e31b1e.
- 2026-12-09, phase 4 built (area by area; 25 pages screenshotted and checked):
  - Everywhere: `<code>` quiet as in finance (was Bootstrap pink, e.g. MDC radio names); pills' open item a dark pill like the views row (was blue); Bootstrap badges in page templates and forms are `lnl-tag`s by meaning; 24 page titles set in views in sentence case ("Review event for billing", "One-off charges").
  - Events: My workorders lost its all-cyan rows and bright badges (one table per client, outline buttons, an empty state); the billing review page's contact and clients are a facts table (a card sat inside an `<h2>`, a heading inside a `<table>`); the price breakdown marks services, subtotals and the total by weight and rules instead of green, amber, grey and blue bands, figures right-aligned, labels in sentence case; the event page's reports tab tidied (no `[Edit]` brackets or `<br><br>`), crew setup times with the weekday, an unclosed crew row closed.
  - Clients: a phone with no digits shows the dash (61 clients have a lone "(" saved by an old input mask; the data is left alone, `lnldb_tags.phone`); empty address, email and notes show the dash; Owner is a tag.
  - People: member page contact block (dash for empty values, Slack "Active" tag instead of green text); projectionists list marks a PIT with a check, not an "X" that read as "no"; expired rows use Bootstrap 5's class (`error` was Bootstrap 3).
  - Meetings: the page title is "Exec meeting" (the date is already under it), not "Exec Meeting on 2026-12-07".
  - Surveys: "at a glance" figures are stat tiles on the Surveys page and the event's Survey tab, coloured by class (`gpa_scale_class`) instead of inline `color: red`; "N/A" is the dash; charts in the site's chart colours. The unused `gpa_scale_emoji` filter removed.
  - Checked: all 25 pages in light mode at 1400px; full suite only the 7 known Windows failures.
  - Committed as a04c649.
- 2026-12-09, phase 5 built (finance onto the shared base):
  - `finance/base_titled.html` draws the site's `lnl-page-head` (title an `h1`, was an `h3`); 27 back links are `lnl-page-back`; finance's own header rules removed from `finance.css`, keeping only a code or tag beside a title and the quiet note.
  - `finance.css` no longer repeats the site theme: body, field and menu sizes, `code`, muted text, button sizing and the red link rule are the theme's; it keeps its small-capital labels, the compact button in a panel heading and the row X. Bootstrap's pale `text-warning` is the warning token site-wide (it made the dashboard's "Not settled" figure hard to read on white).
  - The badge filters give `lnl-tag` plus `fin-tag`, so the event page draws the same tag without `finance.css`; Bootstrap badge classes gone from finance's Python.
  - `btn-sm` and `form-control-sm` out of finance's templates (39), so `_billing_next_step.html`'s exception is gone and fields are 30px like buttons, as finance's rules say.
  - Docs: `docs/reference/finance.rst` (page header, button and field sizes, tags).
  - Checked: dashboard, ledger, queue, billing, balances, a funding request, an entry, a Workday line, Mark paid, a report, projects and the event's billing tab; full suite only the 7 known Windows failures.
  - Committed as 0a0eece.
- 2026-12-09, phase 6 built (login, error, public and client pages):
  - Decided while building: the pages framed like the public website (`base_static.html`, `base_error.html`) keep the public site's look from its own `assets/css/main.css`; what LNLDB adds moved into a new `static/css/public.css`, so none of them has a `<style>` block (only a database page's own `styles`). The 15px reading size from the plan was not needed: those pages already take the public site's type.
  - Login: style block and 15 inline styles gone, hidden parts use `hidden`, the SSO button has a label, the "remember" box's label points at it, "Forgot password?". Error pages, the check-in kiosk ("Check in", "Check out", "Open bulk check-in"), public database pages and the footer use classes.
  - The maintenance page's gears turn again (they asked for Font Awesome's `fa-spin`, gone since the Bootstrap 5 port), and stay still for reduced motion.
  - App-side leftovers: welcome page buttons (blue, then outline; no green or red), the access-request screen, signed-out and access-denied cards, onboarding widths, the laptop password box, the client survey's rating scale (no amber buttons), the last "Save Changes" inputs, finance's next-step partial, the Markdown help.
  - `_vendor_assets.html` no longer writes a `<style>` for public pages' icon sizes (in `public.css`).
  - Checked: every page template renders; login, welcome, maintenance and preferences screenshotted; full suite only the 7 known Windows failures. Images under `/assets/` (the public site's logos) only load where the public site is served, not on a dev machine.
  - Committed as f15682a.
- 2026-12-09, phase 7 built (rules enforced, final pass):
  - `data/tests/test_front_end.py` `DesignRuleTests`: no size classes, no green or amber buttons (the public login and 403 keep LNL yellow), tags not Bootstrap badges, no `<style>` blocks in page templates (finance's no-script fallback and a database page's own styles excepted), no point sizes, no literal None/True/False/N/A in table cells. The CDN check now also catches jsdelivr, unpkg and cdnjs (how FullCalendar and Tippy got in), and the Bootstrap 3 row-class check catches `error`.
  - The new test caught finance's Billing tab counts (Bootstrap pills): they are the shared `lnl-count`. The unused `.lnl-label` rule removed.
  - `docs/develop/front-end.rst`: count pills and the rule tests.
  - Checked: Home, the event list and page, a member, the finance dashboard and Billing, a meeting and a client in dark mode at 1400px; the event page and finance dashboard at phone size; full suite only the known Windows failures.
- Done. Not changed on purpose: model `verbose_name`s still in Title Case (office hours' "Start Time", notification names in Preferences) since changing them makes migrations; emails and client PDFs keep their own formats; the public-site frame keeps its look; finance's queue rows keep their coloured left edge (finance's own design).
  - Seen in phase 1, all handled in later phases: finance's "Not settled" figure in `--fin-warn-strong` yellow is faint on white (phase 5); `events_cal.html` loads Tippy.js from unpkg, a CDN (phase 4: replace with Bootstrap's tooltip); row-label tables (`th` in `tbody` without `scope`) still bold (phase 3 facts list); client history table has no `thead` (phase 3).
