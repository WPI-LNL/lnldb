# Moving lnldb to Bootstrap 5

Written 2026-12-08 on branch `bootstrap-update`. Status: **done**, committed as 9906ef6 and the commits around it, plus dark mode. It is merged into `claudes-plan` with finance, so the order D13 set no longer matters.

## Progress (2026-12-09): finished

The user answered "go with your suggestions for all of your questions" (D3, D4, D6, D7, D10, D11, D12, D13 confirmed; public pages stay a straight port; color mode remembered per browser only). Built on top of the 12-08 work:

- **Phase 6:** Semantic UI and `django-semanticui-forms` gone.
  - `base_centered.html` + `static/css/centered.css` replace `base_semanticui.html`; `form_centered.html` replaces `form_semanticui.html`; `onboarding.html`, `scope_request.html` rebuilt; `500.html` stands alone (only `bootstrap.min.css`, no context, tested).
  - Five forms rewritten from semanticui `Meta.layout` to crispy helpers: onboarding user info, contact info and SMS (`pages/forms.py`), ticket and RT token (`rt/forms.py`), `UserPreferencesForm` (accordion folds, `Switch`, checkbox lists instead of multi-selects).
  - `lnl_button_class` filter maps the stored Semantic color names (yellow, green...) to Bootstrap buttons.
  - Migrations: `pages/0007_onboardingscreen_bootstrap_icons` (stored Font Awesome icons → Bootstrap Icons) and `pages/0008_page_bootstrap5` (CMS page bodies: jumbotron, FA icons, text-left/right, custom-control, btn-large). Both tested both ways on a copy; 0008's round trip is exact. **The user applies them.**
- **Phase 7:**
  - Deleted: old Bootstrap/jQuery/jQuery UI/picker/flexMenu/less files and zips, glyphicon fonts, datepicker locales, jQuery UI 1.10 images, the Semantic UI static files, `base_pages.html`, the `eventform/` and `projectionwizard/` wizards, `wizard_finished.html`, `form_crispy_bulk_projection_entries.html`, `js_extras_select.tmpl`, the three `js_date*pick*` stubs and their 25 includes, `recruitment.html` with its view/URL/test comments, and four more dead templates found on the way: `status_page.html`, `form_master.html`, `form_master_cbv.html`, `my.html` (all unrendered and loading template libraries that no longer exist).
  - jQuery Migrate removed after a full capture logged zero `JQMIGRATE` warnings.
  - Docs: `docs/develop/front-end.rst` (new), `docs/help/accounts/dark-mode.rst` (new), finance reference's page-layout section updated (classes, icon names, dark tokens).
  - Finance sample screenshots regenerated (28, light mode pinned in `demo_mw.py`).
  - Guard test `data/tests/test_front_end.py`: 10 tests (templates, Python strings, table-row colors, data attributes, CDNs, base templates, Semantic layouts, stray CSS comments, 500 page).
- **Visual review of every page** (216 pairs at 1400px, a set at 390px) found and fixed: `hide` (PDF Select was always showing), `hidden-print` (46, now `d-print-none`), table row colors (35, now `table-*`), breadcrumbs, the Older/Newer pager (`lnl-pager`), horizontal-form labels, faint checkboxes, `.row` stretching children (MDM device list, pay page), `col-3 form-inline` in projection forms, a broken comment in `lnl-theme.css` that dropped the card-title rule, a stray BS4 badge, solid-vs-outline icons on public pages.
- **Not done, by design:** rebase onto master and open the PR once finance has merged (D13).

## Progress (2026-12-08)

The user said "proceed with the plan", added **dark mode**, and asked for as much as possible without their input, then a clear set of questions. Built so far, all uncommitted on `bootstrap-update`:

- **Phase 0:** a baseline of 222 pages × 2 widths. The scratch harness lived in a scratch folder outside the repo: `audit_settings.py`, `serve.sh`, `build_pages.py`, `capture.py`, `compare.py`, `sidebyside.py`, `flows.py`, `bs5_convert.py`; it was not kept.
- **Phase 1:**
  - `static/vendor/`: Bootstrap 5.3.9, Bootstrap Icons 1.13.2, jQuery **3.8.0** (jQuery 4.1 exists; stayed on 3.x), Migrate 3.6.0, jQuery UI 1.14.2.
  - `partials/_vendor_assets.html` (`public=True` for the public pages), `static/css/lnl-theme.css`, `static/js/lnl.js`.
  - `base.html`, both navbars, `local_styles.css`.
  - crispy-bootstrap5 **2026.3**, the last release that supports Django 4.2; `django-bootstrap3` is gone.
  - Native date and time widgets (`helpers/widgets.py`, made the defaults in `data/apps.py`); `AJAX_SELECT_BOOTSTRAP = False`.
- **Phase 2:**
  - Scripted conversion of 126 templates.
  - Icons on models are now `icon` attributes, plus a new migration, `inventory/0003_equipmentstatus_icon` (tested both ways on a copy; **the user must apply it**).
  - Python class strings converted.
  - Finance's `autocomplete_media` workaround removed; its tests were rewritten.
- **Phase 3:** tabs, dropdowns, pagination, modals, input groups, accordions and checkboxes, by hand or by script.
  - `form-inline` became `lnl-form-inline`, `has-error` became `lnl-has-error`, and `div.checkbox` became `lnl-check` (small classes in `lnl-theme.css`).
  - Selects use `form-select` (finance's `_style_widgets` too); the field-wrapper lookups in finance's JavaScript use `.mb-3`.
  - Fixed the `{% ifequal %}` that made the equipment pages 500.
- **Phase 4:** a click-through of 28 checks, all passing; jQuery never loads twice (it did on 111 pages before); pages with console errors went from 393 to 62, all of them already there or caused by the local setup.
- **Phase 5:** the public pages run on Bootstrap 5 with light components and without lnldb's own theme. The live `assets/css/main.css` is now a custom non-Bootstrap "LNL Design System", so matching it is cleanup work.
- **Dark mode:**
  - A light / dark / match-my-device switch in both navbars, kept in `localStorage`, set before paint.
  - Dark `--fin-*` tokens and `--fin-surface` in `finance.css`.
  - Third-party widgets: jQuery UI, EasyMDE, FullCalendar.
  - Charts follow the mode (`lnlThemeCharts`, `charts.js`).
  - Inline colors replaced with Bootstrap variables.
- **Phase 7, part:** `data/tests/test_front_end.py`, a guard that scans for Bootstrap 3/4 classes, old `data-` attributes and CDN copies.
- **Tests:** full suite 2,526 tests, only the 9 known machine-specific failures.
- **Not done yet:**
  - Phase 6 (waits on D3).
  - Deleting dead files (waits on D12).
  - Removing jQuery Migrate.
  - The docs.
  - A full page-by-page visual review: about 15 key pages were checked by eye; the rest only by the automated checks.

Bugs found along the way:
- `MeetingForm` saves only the date of a meeting's time; it did before too, and was left as it was.
- A `devices` migration is pending on the branch (`makemigrations --check`); it isn't from this work.
- `mdm:edit` 500s already.
- Google Analytics uses the retired Universal Analytics script.

This is the plan for the first job: get every page of lnldb onto one current front-end stack. The second job, cleaning up the UI and UX, comes after it and is out of scope here, apart from a list of things noticed along the way (at the end).

The rule for this job is **a straight port**. Every page should do exactly what it does today and keep its layout. It will look somewhat different, because Bootstrap 5's defaults differ (corners, colors, focus rings, spacing), and that's accepted. What is *not* accepted: anything that stops working, moves to a different place, or becomes hard to read. Redesigning waits for the cleanup, once there is a single modern base to design on.

---

## 1. Decisions

The ones marked **(confirm)** are my recommendation and need your yes or no. The rest are already settled, by you or by the facts.

| # | Decision | Choice | Why |
|---|---|---|---|
| D1 | Target version | **Bootstrap 5.3.9**, the latest stable. Not 6.0 (alpha 1 since Oct 2026). | An alpha isn't something to build on. Going from 5.3 to 6 should be a much smaller step later, and nothing here makes it harder. |
| D2 | Icons | **Bootstrap Icons** (MIT, ~2,000 icons, self-hosted font). Glyphicons and both Font Awesome versions go. | You left this to me. Glyphicons make up the app's real icon set (612 uses in 79 files). Font Awesome covers only 24 icons, all on public pages, and the main app never loads it. Bootstrap Icons is made by the Bootstrap team, has a close match for every glyphicon in use (the table in section 4), and is one small font file with no account or kit. |
| D3 | Semantic UI pages | **Convert them to Bootstrap 5** and remove Semantic UI and `django-semanticui-forms`. **(confirm)** | See section 3. |
| D4 | Where libraries come from | **Self-host everything** under `static/vendor/<lib>-<version>/`. Drop the `AIRPLANE_MODE` CDN branch for these files. **(confirm)** | `AIRPLANE_MODE = True` is hard-coded in settings, so production *already* serves the local copies and the CDN branch is dead code. One code path, works offline, nothing to keep in step. |
| D5 | Build step | **None.** Use the compiled `bootstrap.min.css`, plus a small `static/css/lnl-theme.css` that adjusts Bootstrap's CSS variables. | The server has no Node or Sass pipeline. Bootstrap 5.3 exposes enough through CSS variables for this job. |
| D6 | Text density during the port | **Keep Bootstrap 3's 14px base** (`--bs-body-font-size: .875rem`, and BS3's line height) in `lnl-theme.css`. **(confirm)** | Bootstrap 5 defaults to 16px, which would reflow every table and form in the app. Finance's type scale (13px body, etc.) was tuned against 14px. The cleanup can change it on purpose. |
| D7 | `btn-default` (174 uses) | **`btn-outline-secondary`**. **(confirm)** | It's the closest Bootstrap 5 match at rest: white with a gray border, which is what finance's standard calls the "default white" button. Hover differs (solid gray). The alternative, `btn-light`, loses the border. |
| D8 | Date and time pickers | **Native browser inputs** (`type="date"`, `type="time"`). The three Bootstrap 3 picker plugins go. | Finance already uses native date inputs (9 forms). The plugins are Bootstrap-3-era, and jQuery UI also defines `$.fn.datepicker`, which clashes. Native inputs submit ISO values that Django already parses. |
| D9 | jQuery | **Keep it, upgraded to 3.7.1.** jQuery Migrate runs during the port and is removed at the end. jQuery UI goes to 1.14. | The app's own JavaScript (about 1,850 lines in `static/js`, plus inline scripts) is jQuery code, and ajax-select needs jQuery UI's autocomplete. Bootstrap 5 still offers its jQuery interface (`$(...).modal('show')`) when jQuery is on the page, so those calls keep working. |
| D10 | Navbar overflow plugin (flexMenu) | **Remove it.** The navbar collapses to the hamburger menu below 1200px (`navbar-expand-xl`). **(confirm)** | flexMenu writes Bootstrap 3 menu markup and already fails on every finance page ("flexMenu is not a function"). The admin nav has 7 dropdowns, which fit at 1200px and up. How the nav should work is a question for the cleanup. |
| D11 | Icon names held in models and data | Rename the `glyphicon` attribute to `icon` (15 model classes) with Bootstrap Icons names. Inventory's `EquipmentStatus.glyphicon` is a **database column**: **a new migration** renames it to `icon` and converts the four stored values. **(confirm)** | A template filter could translate old names at render time, but that keeps Glyphicons names alive forever, and anyone adding a status in admin would have to know a dead icon set. The migration is reversible, and no committed migration is edited. |
| D12 | Dead files | **Delete** them (list in Phase 7). **(confirm)** | `base_pages.html` is referenced nowhere. It's a third Bootstrap version (3.1.1) and the only user of the carousel CSS. Leaving dead Bootstrap files around invites the next person to copy from them. |
| D13 | Order against the finance merge | The port is built on `bootstrap-update`, which today is the same commit as `finance`. **It lands after finance merges to master**, as its own PR. | The port touches 55 finance templates, `finance.css` and `finance_extras.py`. Any review fix on finance gets rebased into this branch. Doing it the other way round would mean porting finance twice. |
| D15 | Dark mode | **Added by the user, 2026-12-08.** Bootstrap 5.3's `data-bs-theme`, with a switch for Light / Dark / Match my device in the navbar, remembered per browser. Public pages stay light. | Built. Whether to also save the choice on the user's account is an open question. |
| D16 | The old workorder and projection wizards (`eventform/`, `projectionwizard/`, `wizard_finished.html`, `form_crispy_bulk_projection_entries.html`, `js_extras_select.tmpl`) | Unreachable: no view renders them and their URLs are commented out. Converted by the script only; **deleting them waits on D12.** | Found 2026-12-08. |
| D14 | Not in scope | Emails, PDFs, Django admin, the Sphinx docs theme, `recruitment.html` | None of them load Bootstrap from this app. Emails and PDFs have their own inline CSS. `recruitment.html` loads its CSS from `/recruitment/` outside this repo, and its URL is commented out. |

---

## 2. What's there today

### Four front-end stacks

| Base template | Loads | Pages |
|---|---|---|
| `site_tmpl/base.html` | Bootstrap **3.3.4** + `bootstrap-theme.css`, jQuery **1.10.2**, jQuery UI **1.10.2**, Chart.js 2.4, flexMenu, bootstrap-datepicker, bootstrap-timepicker | The whole members' app. `base_admin.html` (90 templates directly, including `finance/base_finance.html` with 35 more, and the two `base_wo` wizards) plus 8 more (home, password reset, SSO pages) |
| `site_tmpl/base_static.html` | Bootstrap **4.0.0** CSS with **4.1.3** JS, Font Awesome 5.6.3, jQuery 3.4.1, jQuery UI 1.12.1, bootstrap-datepicker | Public side: login, pay, crew check-in, maintenance, phone verification, CMS pages (`static_page.html`, has a carousel), workshops, `form_crispy_static` |
| `site_tmpl/base_error.html` | Bootstrap **4.0.0**, Font Awesome 5.6.3 | 403, 404, 405 |
| `site_tmpl/base_semanticui.html` | **Semantic UI** + `django-semanticui-forms` | 500 page, `form_semanticui.html` (support ticket, RT account link, notification preferences), `onboarding.html` (welcome, onboarding screens, onboarding wizard, Spotify QR) |
| `site_tmpl/base_pages.html` | Bootstrap **3.1.1** | **Nothing**: unreferenced |

`status_page.html` also loads `bootstrap-admin.css`, which is **Bootstrap 2.1.1**, on top of Bootstrap 3.

### The second jQuery

Any form with an ajax-select field outputs `{{ form.media }}`, and because `AJAX_SELECT_BOOTSTRAP = True`, that loads jQuery 3.7.1, jQuery UI 1.13.2 and Django admin's jQuery **on top of** the page's jQuery 1.10. `$` is then replaced by a fresh jQuery with none of the page's plugins. This is the likely source of the three console errors seen on every finance page (jQuery undefined, `flexMenu is not a function`, `dismissAddAnotherPopup`). Phase 1 removes it by setting `AJAX_SELECT_BOOTSTRAP = False`, so ajax-select uses the page's own jQuery and jQuery UI.

### Python packages

- `django-crispy-forms 2.3` + `crispy-bootstrap3 2024.1`: 12 Python files with `FormHelper` layouts, using TabHolder/Tab (29), AccordionGroup (22), FormActions (74), PrependedText, InlineRadios, InlineCheckboxes. `crispy-bootstrap5` has all of them.
  - Two templates include crispy's internal Bootstrap 3 templates directly: `formset_crispy_generic.html` and `formset_grid.html` (`bootstrap3/field.html`, `errors.html`, `inputs.html`).
  - Horizontal forms set `form_class = "form-horizontal"` with `label_class`/`field_class` (accounts, devices).
  - `data/forms.py` has a custom `DynamicFieldContainer` that renders with the template pack.
- `django-bootstrap3 24.3`: **not used**. Three templates `{% load bootstrap3 %}` and then use none of its tags.
- `django-semanticui-forms 1.6.5`: `{% render_form %}` in the two Semantic UI templates, and two radio widget templates in `site_tmpl/semantic_ui/` used by `pages/forms.py`.
- `django-ajax-selects` (editable install in `src/`): see "The second jQuery" above.

### Bootstrap 3 markup to change

Counts are across `site_tmpl`, our own `static/js` and Python (vendored files excluded).

| Pattern | Files | Uses | Kind of change |
|---|---|---|---|
| `glyphicon` | 79 | 612 | Mechanical (icon map) |
| `data-toggle` / `data-target` / `data-dismiss` | 159 | 502 | Mechanical, with one exception (below) |
| `panel*` | 58 | 379 | Mostly mechanical, then checked |
| `form-group` / `control-label` / `help-block` / `form-horizontal` | 48 | 177 | Mixed |
| `btn-default` | 62 | 174 | Mechanical |
| `text-left` / `text-right` | 23 | 47 | Mechanical |
| `class="... hidden"` | 34 | 50 | Mechanical (`d-none`) |
| `pull-left` / `pull-right` | 20 | 37 | Mechanical |
| `tab-pane` + nav tabs and pills (`li.active`) | 6 + 11 | 33 + 24 | By hand |
| `form-inline` (removed in Bootstrap 5) | 19 | 28 | By hand |
| `well` | 16 | 26 | Mostly mechanical |
| `label label-*` (now badges) | 12 | 25 | Mechanical |
| `jumbotron` (removed in Bootstrap 5) | 18 | 22 | Mechanical utility replacement |
| `class="close"` | 16 | 21 | By hand (`btn-close` has no `&times;` content) |
| `input-lg` / `input-sm` | 8 | 21 | Mechanical |
| `caret` | 10 | 16 | Delete (Bootstrap 5 draws it) |
| `btn-block` | 7 | 15 | Mechanical (`w-100`) |
| `table-condensed` | 12 | 13 | Mechanical (`table-sm`) |
| Navbar parts (`navbar-header`, `-toggle`, `-right`, `-inverse`) | 3 | 16 | By hand (two nav templates) |
| Modals | 11 | – | By hand (header order, close button) |
| `.radio` / `.checkbox` divs | 6 | 7 | By hand |
| Pagination | 6 | 8 | By hand (`page-item`/`page-link`) |
| `col-xs-*`, column offset/push/pull | 6 | 13 | Mechanical |
| Accordions (`panel-group`/`panel-collapse`) | 2 | 5 | By hand |
| `input-group-btn` | 3 | 3 | By hand |
| `sr-only` | 3 | 3 | Mechanical (`visually-hidden`) |

The `data-target` exception: `queue.js`, `po_review.js` and `split.js` read `data-target` for their own purposes, not Bootstrap's. So the conversion renames `data-target` only on an element that also has `data-toggle`, and lists any others for a person to look at.

By area:

| Area | Templates | Bootstrap 3 uses |
|---|---|---|
| Finance (`site_tmpl/finance/**`) | 55 | 641 |
| Top-level `site_tmpl/*.html` (events lists, forms, users, orgs, event page `uglydetail.html`, etc.) | 104 | 460 |
| Inventory, laptops, MDM, projection wizard, watson search, slack | 18 | ~97 |
| Event workorder wizard (`eventform/`) | 9 | 7, plus JavaScript that rewrites crispy's radio markup |

### JavaScript that depends on Bootstrap 3 or old jQuery

- **`base.html` inline script:** datepicker and timepicker init, flexMenu, and tab persistence via `a[data-toggle="tab"]` with `.tab('show')`.
- **`queue.js`:** `has-error`, `help-block`, `btn-default` toggling, and building a `glyphicon-alert` span. These are the Save-anyway check's error states.
- **`row_remove.js`:** builds `glyphicon-repeat` (Undo).
- **`eventform/*.html`, `mycrispy.html`, `form_crispy_bulk_projection_entries.html`:** turn crispy's `.radio-inline` markup into Bootstrap 3 `data-toggle="buttons"` groups with `.button('toggle')`/`.button('reset')`. Bootstrap 5 dropped `reset` and the button-group behavior, and crispy-bootstrap5 doesn't output `.radio-inline`. This is the client-facing workorder wizard, so it gets its own careful step.
- **`events_cal.html`, `events_public.html`:** `.modal("show")`. Still works through Bootstrap 5's jQuery interface; verify.
- **`refresh-event-pricelist.js`:** `.error(` was removed in jQuery 3 (`.fail(` replaces it).
- **Tooltips and popovers:** 3 files. Bootstrap 5 needs explicit initialization.

### Icons held in code and data

- **Model attributes:** `glyphicon = '...'` on 15 model classes (events, finance, meetings), drawn on the event page and in search results.
  - `finance` uses `'university'`, which isn't a glyphicon, so that icon draws nothing today.
- **`events/models.py`:** builds `"glyphicon glyphicon-fire"` and similar for the service icons.
- **`EquipmentStatus.glyphicon` column:** values `ok`, `wrench`, `trash`, `fire` in the current database.
- **`finance_extras.py`:** badge constants output `label label-* fin-tag`.
- **Other Python strings:** `helpers/form_text.py` (Bootstrap 2 markup: `help-block muted offset2`, `icon-chevron-up`), `events/widgets.py`, and `css_class='btn-default'` / `'well'` in `finance/billing_forms.py` and `emails/forms.py`.

### Custom CSS

- **`local_styles.css`** (345 lines, 11 Bootstrap 3 selectors), **`finance.css`** (1,502 lines, 10, all `.glyphicon` or `.help-block`) and **`survey.css`** (20 lines, 2): updated as part of the conversion.
- **`index-carousel.css`, `custom-carousel.css`:** unused.
- **`bootstrap-admin.css`:** Bootstrap 2.1.1, used only by `status_page.html`.

### Tests that assert Bootstrap 3 markup

- `finance/tests/test_checks.py` (`has-error`)
- `test_templatetags.py` and others asserting badge or label classes
- `test_ui_rules.py`, which already enforces finance's rules (row X, headers, colors) and gets updated for the new classes

The suite will show the rest.

---

## 3. The Semantic UI pages: convert them (recommendation)

**What's there:** 4 templates (about 150 lines), 2 radio widget templates and 7 views. They are the 500 page, the support ticket form, RT account linking, notification preferences, the new-member welcome, onboarding screens, the onboarding wizard, and the Spotify QR screen. They share a dark, full-screen, centered look (`inverted`).

**Why convert:**
1. **Semantic UI is abandoned.** Its last release was 2.4 in 2018; work continues only in the Fomantic UI fork. `django-semanticui-forms` hasn't been updated in years either. Keeping them means two unmaintained dependencies for eight screens.
2. **Two design systems mean doing the cleanup twice.** Every rule the UI cleanup settles (type, buttons, color) would have to be re-expressed in Semantic UI's vocabulary for these screens, or they stay the odd ones out.
3. **The conversion is small.** These are simple centered forms. Bootstrap 5.3's `data-bs-theme="dark"` plus a few utilities reproduce the dark full-screen look without custom CSS, and the forms render through crispy like the rest of the app.
4. **The 500 page should depend on as little as possible.** Today it pulls Semantic UI and its own jQuery from CDNs while the site is already failing. Django renders `500.html` without the usual context: `inverted` is never set there, and no context processor runs. The plan makes it a small standalone page that uses only the local Bootstrap file and works even if everything else is broken.

**What keeping them would cost:** nothing now. Eight screens that look like a different product, one more design system and two more dependencies for the cleanup to work around, and a 500 page that relies on third-party CDNs.

Converting is Phase 6, independent of the rest, so it can also be dropped or postponed without affecting anything else.

---

## 4. Reference maps

The Phase 2 script uses these. Anything not listed is done by hand in Phase 3.

### Classes (inside `class="..."` only, and in our JS and Python strings)

| Bootstrap 3 | Bootstrap 5 |
|---|---|
| `btn-default` | `btn-outline-secondary` (D7) |
| `btn-xs` | `btn-sm` (finance sizes buttons itself; checked in 3c) |
| `btn-block` | `w-100` |
| `pull-left` / `pull-right` | `float-start` / `float-end` |
| `text-left` / `text-right` | `text-start` / `text-end` |
| `col-xs-N` | `col-N` |
| `col-{bp}-offset-N` | `offset-{bp}-N` |
| `col-{bp}-push/pull-N` | by hand (`order-*`) |
| `hidden` | `d-none` |
| `hidden-xs` and other `visible-*` | by hand (1 use) |
| `sr-only` | `visually-hidden` |
| `table-condensed` | `table-sm` |
| `img-responsive` / `img-circle` | `img-fluid` / `rounded-circle` |
| `input-lg` / `input-sm` | `form-control-lg` / `form-control-sm` |
| `label label-default` | `badge text-bg-secondary` |
| `label label-primary/success/info/warning/danger` | `badge text-bg-primary/success/info/warning/danger` |
| `badge` (BS3 pill) | `badge rounded-pill text-bg-secondary` |
| `help-block` | `form-text` |
| `control-label` | `form-label` (`col-form-label` in horizontal forms; by hand) |
| `form-group` | `mb-3` |
| `has-error` (+ child input) | `is-invalid` on the input + `invalid-feedback` (by hand) |
| `panel panel-default` | `card` |
| `panel-primary/success/info/warning/danger` | `card border-{c}` + header `text-bg-{c}` |
| `panel-heading` / `panel-body` / `panel-footer` | `card-header` / `card-body` / `card-footer` |
| `panel-title` | heading keeps its tag, gets `card-title mb-0` |
| `well` | `card card-body bg-body-tertiary` |
| `well-sm` / `well-lg` | add `p-2` / `p-4` |
| `jumbotron` | `p-5 mb-4 bg-body-tertiary rounded-3` |
| `<b class="caret"></b>` | removed |
| `li.divider` in dropdowns | `<li><hr class="dropdown-divider"></li>` |
| `navbar-default` / `navbar-inverse` | by hand in the two nav templates |

### Data attributes

`data-toggle`, `data-target` (only on elements that also have `data-toggle`), `data-dismiss`, `data-parent`, `data-ride`, `data-slide`, `data-slide-to`, `data-placement`, `data-content`, `data-trigger`, `data-container`, `data-spy` become `data-bs-*`. The same goes for attribute selectors in JavaScript (`[data-toggle="tab"]`).

### Icons

Glyphicons in use, then the model attributes, inventory statuses and Font Awesome:

| Old | Bootstrap Icons | Old | Bootstrap Icons |
|---|---|---|---|
| chevron-down / -up / -right | `chevron-down` / `-up` / `-right` | inbox | `inbox` |
| calendar | `calendar` | plus | `plus-lg` |
| alert | `exclamation-triangle` | file | `file-earmark` |
| exclamation-sign | `exclamation-circle` | bookmark | `bookmark` |
| lock | `lock` | download-alt | `download` |
| transfer | `arrow-left-right` | resize-small | `arrows-angle-contract` |
| print | `printer` | pencil | `pencil` |
| volume-up | `volume-up` | repeat | `arrow-clockwise` |
| remove | `x-lg` | fire | `fire` |
| film | `film` | tasks | `list-task` |
| tag / tags | `tag` / `tags` | search | `search` |
| scissors | `scissors` | question-sign | `question-circle` |
| piggy-bank | `piggy-bank` | paperclip | `paperclip` |
| ok-circle | `check-circle` | ok | `check-lg` |
| fast-forward | `fast-forward` | cloud-upload | `cloud-upload` |
| user | `person` | trash | `trash` |
| time | `clock` | th-list / th-large / th | `list-ul` / `grid` / `grid-3x3-gap` |
| signal | `bar-chart` | refresh | `arrow-clockwise` |
| option-horizontal | `three-dots` | off | `power` |
| minus | `dash-lg` | import | `box-arrow-in-down` |
| folder-open | `folder2-open` | flash | `lightning` |
| eye-open | `eye` | briefcase | `briefcase` |
| bullhorn | `megaphone` | comment | `chat` |
| education | `mortarboard` | list-alt | `card-list` |
| shopping-cart | `cart` | university (draws nothing today) | `bank` |
| wrench (inventory) | `wrench` | ok (inventory) | `check-circle` |
| FA cog | `gear` | FA envelope / envelope-o | `envelope-fill` / `envelope` |
| FA bars | `list` | FA check-circle / times-circle | `check-circle` / `x-circle` |
| FA exclamation-triangle | `exclamation-triangle-fill` | FA external-link-alt | `box-arrow-up-right` |
| FA arrow-circle-left | `arrow-left-circle` | FA money-bill-alt | `cash` |
| FA hammer / play | `hammer` / `play-fill` | FA sms / user-lock | `chat-text` / `person-lock` |
| FA brands: facebook, instagram, spotify, youtube, cc-paypal | `facebook`, `instagram`, `spotify`, `youtube`, `paypal` | | |

Finance's icon dictionary (plus, pencil, download-alt, file, print, cloud-upload, lock, bookmark, scissors, alert, time, calendar, piggy-bank, transfer; empty states inbox, search, ok-circle) maps one-to-one through this table. Its written form in the finance reference doc gets the new names.

One deliberate deviation is open: finance's **Undo** uses `repeat`. The straight port gives `arrow-clockwise` (same look). `arrow-counterclockwise` is the conventional undo icon; that's a cleanup choice.

---

## 5. Phases

Do one phase, then stop for review, as with finance. Commits only when you ask.

The app is visibly broken on this branch between Phase 1 and the end of Phase 3, because the base has moved and the pages haven't yet. That's expected and is why the branch doesn't merge until Phase 7. I considered a temporary "Bootstrap 3 compatibility" stylesheet to keep pages usable in between and rejected it: it's throwaway work, and the screenshots make it unnecessary.

Rough size: S = an hour or two of work, M = half a day, L = a day or more.

### Phase 0: Baseline (S). No repo changes.

**Goal:** a complete before-picture to compare against.

1. Copy `runtime/lnldb.db` to a scratch folder and set up the audit settings exactly as in the finance visual audit: scratch `audit_settings.py`, toolbar off, superuser middleware, port 8001, `--noreload`. **Always** pass `--settings=audit_settings`, and check `connection.settings_dict['NAME']` before anything writes.
2. **Page list:**
   - Walk `get_resolver()` for every GET-able named URL.
   - Fill URL arguments with real primary keys from the copy (first event, first org, first finance project, and so on). The few that can't be filled automatically go in a short hand-kept list.
   - Mark which pages are public, so they are captured logged out as well.
   - Expect roughly 250 to 300 pages.
3. **Capture** with Playwright (installed to a scratch folder, using the installed Chrome, headless), for every page at 1400×1000 and 390×844:
   - a full-page screenshot;
   - console errors and warnings;
   - failed requests (404 static files, CDN failures);
   - the HTTP status.
4. Record the known baseline JavaScript errors (the three on finance pages, and the home page's), so they aren't blamed on the port, and so the port can show they're gone.

**Done when:** the baseline set exists and I've reported the page count, any pages that already error, and the console-error count per page.

### Phase 1: Foundations (M)

**Goal:** the members' app runs on Bootstrap 5.3.9 with working navigation, forms rendered by crispy-bootstrap5, and native date pickers. Page bodies will still look broken.

1. **Vendor files** in `static/vendor/`, each with its license file:
   - `bootstrap-5.3.9/` (`bootstrap.min.css`, `bootstrap.bundle.min.js` with Popper, and the source maps)
   - `bootstrap-icons-1.x/` (CSS and font; latest 1.x at the time)
   - `jquery-3.7.1/`
   - `jquery-migrate-3.x/`
   - `jquery-ui-1.14.x/` (core, widget, autocomplete, accordion, plus its CSS)
2. **One shared asset include**, `site_tmpl/partials/_vendor_assets.html`, loaded by every base template (`base.html` now; `base_static` and `base_error` in Phase 5). Versions then live in one place.
3. **`static/css/lnl-theme.css`:** 14px base and Bootstrap 3 line height (D6), and nothing else for now. Order: Bootstrap → lnl-theme → `local_styles.css` → page CSS (`finance.css`).
4. **`base.html` head**, rewritten as one path:
   - Remove: the `AIRPLANE_MODE` branch, `bootstrap-theme.css`, the html5shim, the date and time picker files and their init, and flexMenu.
   - Tab persistence: rewritten for `data-bs-toggle`, with the same behavior (hash stored, restored on load and on the back button).
   - Message alerts become `alert-dismissible fade show` with `btn-close`.
   - Google Analytics: left untouched (see Out of scope).
5. **Navbars**, `admin.nav.html` (271 lines) and `my.nav.html`, rebuilt as Bootstrap 5 navbars:
   - `navbar-expand-xl`, dark (D10).
   - `nav-item`/`nav-link`, and `dropdown-item` on every menu link.
   - `{% ancestor %}`'s `active` moves onto the link.
   - The "Logged in as" text moves to the right with `ms-auto`.
6. **Settings and requirements:**
   - `INSTALLED_APPS`: `crispy_bootstrap3` becomes `crispy_bootstrap5`; remove `bootstrap3`.
   - `CRISPY_ALLOWED_TEMPLATE_PACKS` and `CRISPY_TEMPLATE_PACK` become `"bootstrap5"`.
   - `AJAX_SELECT_BOOTSTRAP = False`. Then check that ajax-select's script binds to the page's jQuery and that autocomplete works.
   - `requirements.txt` (and `requirements_server.txt` if it lists them): add `crispy-bootstrap5`, pinned to the current release that supports crispy-forms 2.3 and Django 4.2; remove `crispy-bootstrap3` and `django-bootstrap3`. Install into `.venv`.
   - Remove the three unused `{% load bootstrap3 %}` lines.
   - Point the two direct `bootstrap3/*.html` includes at `bootstrap5/`.
   - Horizontal forms: crispy-bootstrap5 handles them through `label_class`/`field_class`; drop the `form-horizontal` class.
7. **Native date and time inputs:**
   - One shared widget in `helpers/` (a `SplitDateTimeWidget` with `type="date"` and `type="time"` and ISO formats), used by every `SplitDateTimeField` in events, meetings, projection and devices.
   - `meetings` gets `DateInput(type="date")`.
   - Existing values must show in the inputs (formats `%Y-%m-%d` and `%H:%M`), and saving an untouched form must store exactly the same datetime. Tested.
8. Run the full test suite (`--parallel 16`) and list the failures. Expected: tests that assert Bootstrap 3 markup, fixed in Phase 2 or 3.

**Done when:**
- every page from Phase 0 returns the same HTTP status as before;
- the navbar's dropdowns and hamburger work at both widths;
- forms render and submit;
- date and time fields use native pickers, with round-trip tests;
- no jQuery is loaded twice on any page (checked by the capture script).

### Phase 2: Scripted conversion (M, mostly review)

**Goal:** every one-to-one change from section 4, made by a script and reviewed as one diff.

1. **Write `bs5_convert.py`** in a scratch folder, using the Write tool rather than a heredoc, because of the backslash issue. It:
   - reads and writes bytes, keeping CRLF or LF as each file has it (`base.html` and `queue.js` are CRLF, others LF), because `sed -i` would rewrite them;
   - changes only `class` attribute values, `data-*` attribute names, and string literals in an explicit list of JS and Python files;
   - never touches migrations, `emails/`, `email_tmpl/`, `pdf_templates/`, `docs/`, vendored static files, `recruitment.html` or `base_pages.html`;
   - runs as a dry run first and writes a report: the changes per file and per rule, and **everything it refused** (ambiguous cases such as `data-target` without `data-toggle`, `hidden-*`, push/pull, `has-error`). Those become Phase 3's checklist.
2. **Icons:**
   - `glyphicon glyphicon-x` and `fa* fa-x` become `bi bi-y` through the icon map. `aria-hidden` stays.
   - CSS selectors `.glyphicon` in `finance.css` and `local_styles.css` become `.bi`.
   - Template expressions `glyphicon glyphicon-{{ x.glyphicon }}` become `bi bi-{{ x.icon }}`.
   - The model attributes become `icon` with new names, and `events/models.py`'s service icon strings change too.
3. **Inventory migration:** one new migration, `inventory/00NN_equipmentstatus_icon`. It renames the field and converts the four values, and works in both directions. It's checked forwards and backwards on a scratch copy, never on `runtime/lnldb.db`; you apply it to your own database yourself.
4. **Python strings:**
   - `finance_extras.py` badge constants become `badge text-bg-* fin-tag`.
   - `billing_forms.py` and `emails/forms.py` `css_class` values change.
   - `helpers/form_text.py` Bootstrap 2 markup becomes `form-text` with `bi-chevron-up`.
   - `events/widgets.py` changes.
   - Tests asserting these strings are updated in the same step.
5. Run the full suite again.

**Done when:**
- no `glyphicon`, `fa-`, Bootstrap 3 `data-*` attributes or mapped class remains, except the refusals in the report;
- the suite is no worse than after Phase 1;
- you've reviewed the diff.

### Phase 3: Structural changes by hand (L), in three parts, each reviewed with before/after screenshots of its pages

The changes common to all three parts:
- Panels to cards: check the structure, flush tables inside cards (`table mb-0`), and colored headers.
- Nav tabs and pills: `nav-item`/`nav-link active`, and `tab-pane fade show active`.
- Dropdowns: `dropdown-item`.
- Modals: header order and `btn-close`.
- `input-group-btn` wrappers removed.
- `form-inline` becomes `row row-cols-auto g-2 align-items-center`.
- `.checkbox`/`.radio` become `form-check`.
- Pagination.
- Close buttons.
- `hidden-*`.
- The leftovers from the Phase 2 report.

**3a, shared and general app:**
- the shared form and formset templates (`form_*`, `formset_*`) and `modals/`;
- users and orgs pages, lists, meetings, training, laptops, MDM, inventory, the projection wizard, watson search results, slack and status;
- `status_page.html` drops Bootstrap 2.1.1 (`bootstrap-admin.css`).

**3b, events and the workorder wizard:**
- the event page (`uglydetail.html`, with its tabs and badges), events lists, calendar (its modal) and approval pages;
- the `eventform/` wizard, whose radio-to-button scripts are replaced by Bootstrap 5's `btn-check` button groups. Crispy renders those through a small custom radio template, so no JavaScript rewrites markup any more. The same goes for `mycrispy.html` and `form_crispy_bulk_projection_entries.html`.
- This part gets a full click-through: a workorder submitted end to end, compared field by field with one submitted on the baseline.

**3c, finance** (55 templates, 641 uses):
- Convert the templates and adjust `finance.css`.
- Then re-apply the **finance UI standard** to the result:
  - button sizes by position (30px standard, 22px in table rows, card headers and alerts);
  - color by meaning (primary blue for the main action, outline/white for others, link for quiet ones, red link to remove, solid red only on final delete);
  - the icon dictionary in Bootstrap Icons names;
  - the type scale;
  - `fin-tag` badges;
  - `_billing_next_step.html` keeps `btn-sm` (it renders on the event page without `finance.css`);
  - the event page's badge filters output `badge` plus `fin-tag`.
- Update `test_ui_rules.py` for the new class names, and keep it enforcing the same rules.
- Update the "Page layout" section of `docs/reference/finance.rst` where it names classes or icons.

**Done when:** each part's pages match their baseline in layout and content, with the differences listed and accepted by you, and the suite passes apart from the 9 known machine-specific failures.

### Phase 4: JavaScript and behavior (M)

1. **`queue.js`:**
   - The Save-anyway check marks fields with `is-invalid` and `invalid-feedback` instead of `has-error`/`help-block`, matching what crispy-bootstrap5 renders.
   - The import panel toggle swaps `btn-primary`/`btn-outline-secondary`.
   - The icon becomes `bi-exclamation-triangle`.
2. **`row_remove.js`:** the Undo icon changes.
3. **`refresh-event-pricelist.js`:** `.error(` becomes `.fail(`. Check the other jQuery calls flagged by Migrate.
4. **Tooltips and popovers:** a single initializer in the vendor include, for any `[data-bs-toggle="tooltip"]` or `[data-bs-toggle="popover"]`.
5. **Migrate warnings:** run the capture script with jQuery Migrate's warnings collected, and drive them to **zero** across all pages.
6. **Click-through flows** with Playwright on the database copy (section 6), recorded so they can be re-run in Phase 7.

**Done when:** no console errors or Migrate warnings on any page, including the three baseline finance errors, which should be gone because the second jQuery is; and every flow passes.

### Phase 5: Public side (S to M)

1. `base_static.html` and `base_error.html` use the shared vendor include: Bootstrap 5.3.9, Bootstrap Icons, jQuery 3.7.1. Remove the CDN copies of Bootstrap 4.0/4.1.3, Font Awesome 5.6.3, jQuery 3.4.1, jQuery UI 1.12.1 and the datepicker.
2. **Bootstrap 4 to 5 changes** in their 11 templates:
   - `ml-/mr-/pl-/pr-` become `ms-/me-/ps-/pe-`;
   - `float-left/right` and `text-left/right`;
   - `badge-*` becomes `text-bg-*`;
   - `form-group`;
   - `custom-select`/`custom-control` become `form-select`/`form-check`;
   - `sr-only`, `no-gutters`, `font-weight-*`;
   - `close`, `jumbotron`, `media`;
   - the CMS carousel in `static_page.html` (`carousel-item`, `data-bs-*`).
3. Font Awesome icons on login, pay, crew check-in and maintenance become Bootstrap Icons. Remove `email_tools.html`'s own Font Awesome link.
4. The login page gets a careful check, logged out, at both widths.

**Done when:** the public pages match their baseline, logged out, at both widths.

### Phase 6: Semantic UI pages to Bootstrap 5 (S), if D3 is confirmed

1. **`base_semanticui.html` goes.**
   - `form_semanticui.html` becomes `form_centered.html`: the same centered card, dark when `inverted`, form through crispy.
   - Views to repoint: support ticket and RT link (`rt/views.py`) and notification preferences (`accounts/views.py`).
2. **`onboarding.html`** is rebuilt on `base.html`'s assets with the same blocks and context: title, subtitle, icon or QR, action, next and skip buttons, `btn_color`, and the wizard steps.
   - Views to check: `pages/views.py` (screens, welcome, wizard) and `spotify/views.py` (QR).
   - `btn_color` values in use (e.g. `yellow`) are mapped to Bootstrap 5 button classes.
   - `OnboardingScreen` content from the database must still render: check the stored HTML for Semantic UI classes, and convert what's there or add a few styles.
3. **The `pages/forms.py` radio widget** moves to a Bootstrap 5 `btn-check` template. Delete `site_tmpl/semantic_ui/`.
4. **`500.html`** becomes standalone: no context variables, only the local Bootstrap file, works with nothing else running. Tested with `DEBUG=False` and a view that raises.
5. **Remove `semanticuiforms`** from `INSTALLED_APPS` and `django-semanticui-forms` from requirements.

**Done when:** all eight screens work and match their old content, and nothing loads Semantic UI.

### Phase 7: Remove the scaffolding and verify (S)

1. **Delete dead and replaced files:**
   - `site_tmpl/base_pages.html`, `site_tmpl/base_semanticui.html`, `site_tmpl/form_semanticui.html`
   - in `static/css/`: `bootstrap.css`, `.min.css`, `-theme.css` and `.map`, `bootstrap-responsive*.css`, `bootstrap-admin.css`, the datepicker and timepicker CSS (5 files), `index-carousel.css`, `custom-carousel.css`, `jquery-ui.css`
   - in `static/js/`: `bootstrap.js`, `.min.js`, the datepicker, timepicker and datetimepicker JS, `jquery.js`, `jquery-ui*.js`, `flexmenu.min.js`, `less-1.3.1.min.js`, and `bootstrap-formhelpers-phone.js` if unused
   - `static/bootstrap.zip`, `static/bootstrap-datetimepicker-0.0.8.zip`
   - `static/fonts/` glyphicon fonts
   - Every deletion is checked against a final grep and the capture's failed-request log first.
2. **Remove jQuery Migrate** from the vendor include.
3. **Add a guard test**, `helpers/tests/test_front_end.py`: a `SimpleTestCase` that scans `site_tmpl/` (minus emails, PDFs and `recruitment.html`), our `static/js` and our Python for banned tokens (`glyphicon`, `btn-default`, `panel-`, `data-toggle=`, `col-xs-`, `pull-left`, `label label-`, `well`, `help-block`, `semanticui`, `fa-`), and checks that no template loads a CDN copy of Bootstrap or jQuery. This keeps Bootstrap 3 from creeping back in, the same way `test_ui_rules.py` guards finance.
4. **Full suite** with `--parallel 16`, then a full capture pass at both widths. A final comparison sheet goes to you.
5. **Docs:**
   - regenerate the public finance sample screenshots with their existing scripts (invented data only);
   - check help pages that name an icon;
   - add a short "Front end" section to the developer docs: which library versions are vendored and where, `lnl-theme.css`, and how to upgrade Bootstrap next time.
6. **Merge readiness:** rebase onto master once finance has merged, re-run the suite and capture, then open the PR.

**Done when:** you've reviewed the final comparison and the PR is ready to open.

---

## 6. How it's checked

- **Screenshots:** every page, before (Phase 0) and after each phase, at 1400px and 390px, logged in as a superuser, with public pages logged out as well. Compared side by side, with a list of differences for you to accept or send back.
- **Console:** no errors, no failed requests, no Migrate warnings, and jQuery loaded once, on every page.
- **Click-throughs** (Playwright, on the database copy, re-runnable):
  - navbar dropdowns at desktop width, and the hamburger at mobile width;
  - dismissing a message;
  - tabs with the hash kept across reload and the back button (event page);
  - the workorder wizard end to end;
  - creating and editing an event with dates and times, saved values exactly as entered;
  - ajax-select autocomplete (adding crew);
  - the calendar event modal and the price-list modal;
  - finance:
    - queue: import panel fold, row More fold, settling a line, a Save-anyway check with the Why box, Re-run suggestions;
    - split page;
    - removing a row and undoing it;
    - budget/FR lines;
    - encumbrance page;
    - PO review;
    - billing pages;
    - dashboard charts;
  - inventory item status icon;
  - search results icons;
  - login, 403, 404 and 500;
  - the onboarding wizard and the ticket form.
- **Tests:** the full suite after every phase, with `tblib` installed so a failure reports instead of crashing the parallel run. The 9 known machine-specific failures are not counted. The new guard test from Phase 7.
- **Database safety:** only scratch copies, always `--settings=audit_settings`, the database name checked before any write. Your `runtime/lnldb.db` is never touched; you apply the one inventory migration yourself.

---

## 7. Risks

| Risk | What reduces it |
|---|---|
| Everything reflows because Bootstrap 5 is bigger and looser | D6 keeps 14px; screenshots at two widths after every phase |
| crispy-bootstrap5 outputs different wrappers (`mb-3`, `invalid-feedback`, `form-check`), breaking CSS and JS that target the old ones | Phase 4 covers `queue.js`; the scan covers selectors in our CSS and JS; the click-throughs cover the forms that matter |
| Native time inputs show blank for existing values in the wrong format | Explicit widget formats, and round-trip tests in Phase 1 |
| ajax-select stops working once it no longer brings its own jQuery | Checked in Phase 1 (autocomplete click-through) |
| The workorder wizard, used by clients, misbehaves | Its own part (3b) and an end-to-end submission compared with the baseline |
| Finance review fixes conflict with this branch | D13: finance merges first, then this branch is rebased; most conflicts would be in finance templates |
| Onboarding screen content in the database uses Semantic UI classes | Checked in Phase 6 before converting |
| An icon reads differently in Bootstrap Icons | The icon map is reviewed with the Phase 2 diff; finance's dictionary is checked in 3c |

---

## 8. Out of scope: noticed for the UI and UX cleanup

- Google Analytics uses the old Universal Analytics script, which stopped collecting data in July 2023. Remove it, or replace it if anyone wants analytics.
- Chart.js 2.4 (finance dashboard, `charts.js`) is old; upgrading to 4 is its own small job.
- Dark mode is cheap with Bootstrap 5.3 (`data-bs-theme`) once the port is done.
- Navigation: what goes in the navbar, and whether 7 dropdowns is right.
- The type scale and density for the whole app, not just finance; the 14px choice in D6 can be revisited.
- 231 inline `style="..."` attributes and 33 `<style>` blocks in templates.
- `recruitment.html`: its URL is disabled; delete it with `recruitment_page`, or bring it back.
- jQuery could eventually go entirely, since Bootstrap 5 doesn't need it.
- Finance's Undo icon (`arrow-clockwise` vs `arrow-counterclockwise`).

---

## 9. For your review

Questions for you:
1. **D3:** convert the Semantic UI pages (recommended)?
2. **D4:** self-host all front-end libraries and drop the CDN branch?
3. **D6:** keep 14px text during the port?
4. **D7:** `btn-default` to `btn-outline-secondary`?
5. **D10:** drop flexMenu and collapse the navbar below 1200px?
6. **D11:** rename inventory's `glyphicon` column to `icon` with a new migration?
7. **D12:** delete the dead files listed in Phase 7?
8. **D13:** land this after the finance merge?

Changes you make to this plan go into the decisions table, so the table stays the record.
