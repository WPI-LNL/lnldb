# LNLDB

The internal database and website of Lens and Lights (LNL), WPI's student lighting and sound club: event requests from intake to billing, crew, meetings, equipment, members, and the club's books. Django 5.2 LTS, server-rendered templates, Bootstrap 5.3.9 with Bootstrap Icons. MySQL (MariaDB 10.5) in production, SQLite locally. CI runs Python 3.12 (what the server runs) and 3.14 on Linux.

`PRODUCT.md` says who uses it and the product principles, and `DESIGN.md` what the site looks like and why: what each color means, the type scale, the shared pieces. Read both before any UI or UX work, and update `DESIGN.md` in the same change when a design rule changes.

## Where things are

- One Django app per area: `events`, `finance`, `meetings`, `members`, `access` (card access), `accounts`, `projection`, `inventory`, `devices`, `emails`, `pdfs`, `slack`, `api` (public, read-only endpoints for the club's website). `spotify` and `pages` are only empty shells holding the migrations that drop their tables, until production has applied them. `data` holds what the whole site shares (navigation, search, template tags, front-end tests). `helpers` holds mixins, widgets and test helpers.
- Templates are in `site_tmpl/`, not inside the apps. Static files are in `static/`; third-party libraries are self-hosted in `static/vendor/`, never a CDN.
- Docs are Sphinx in `docs/`: `docs/develop/` for developers (start with `architecture.rst`, then `contribute.rst` and `front-end.rst`), `docs/reference/<app>.rst` for how each app works, `docs/help/` for users. When you change how something works, update its reference page in the same change.
- `docs/develop/architecture.rst` is the map: what each app holds, the URL layout, the two permission layers (Django's global permissions and the object rules in `*/perms.py`, joined by `data.backends.PermissionShimBackend`), and how the apps depend on each other.
- Every module starts with a docstring saying what it holds. Read the top of a file before the rest of it.

## Running it

- `manage.py` **forces** `DJANGO_SETTINGS_MODULE=lnldb.settings`, so setting the environment variable does nothing. To point a command at a scratch database, pass `--settings=<module>` on the command line, and before any migrate or seed, print `connection.settings_dict['NAME']` with the same command line to check which file you are about to change.
- Tests: `python manage.py test <app> --parallel 16`, plus `--keepdb` to skip the minute of migrations on later runs (delete `default.sqlite3` after switching to a branch with fewer or different migrations). Parallel runs need `tblib` installed, or one failing test crashes the whole run with `cannot pickle 'traceback' object`.
- On Windows, a few tests in `emails`, `slack`, `pdfs` and `accounts` always fail (date formats, path separators, WeasyPrint). Compare against a clean checkout before blaming your change.
- For data to develop on (fixtures, public event names, or a production copy and the scripts in `tools/devdata/`), see `docs/develop/dev-data.rst`.
- **Checking your work:** `tools/checks/check_page.py` photographs pages in light and dark mode at desktop and phone width, and `tools/checks/check_migration.py` takes a migration forward and back on an empty database, a copy of real rows and MySQL. Both work on a copy and refuse anything else, so use them instead of setting up your own. The `check-page`, `check-migration` and `next-phase` skills in `.claude/skills/` say when and how, and `ui-pass` brings new or merged pages in line with the UI rules. A new shared skill also needs a line in `.gitignore`, which keeps the rest of `.claude/` out.
- WeasyPrint needs cairo and pango, which most Windows machines don't have. Tests mock `write_weasyprint_pdf`. CI is the only place real WeasyPrint runs.

## Rules

- **Never edit a migration that has been committed.** People run these branches against their own databases and migrate as soon as a commit lands, and Django will not re-run an edited migration. Add a new migration instead. Before touching a migration file, check `git log -- <file>`.
- **Changing seeded reference data takes two changes:** edit the seed so new installs are right, and add a data migration that brings existing databases into line. A green test suite says nothing about this, because tests always build a fresh database.
- **Every migration must work on MySQL and roll back.** Test it both ways on a copy before calling it done.
- **Menus come only from `data/navigation.py`.** Give a new page's menu entry the same permission the page itself checks. The rule: the tab row owns navigation, and the page header owns the actions on that page.
- **Every members' page extends `base_admin.html` and fills in its blocks** (`page_title`, `page_back`, `page_sub`, `page_actions`, then `page`). Never write a page header or override `content`. Colors are `--lnl-*` tokens and type sizes are `--lnl-fs-*`, defined only in `static/css/lnl-theme.css`. Use the shared pieces in `docs/develop/front-end.rst` before writing a class. The tests fail on a written color, a px font size and a hand-made header.
- **Bootstrap 5 only.** `data/tests/test_front_end.py` fails if Bootstrap 3 or 4 markup or a CDN link comes back. Every page has to work in both light and dark mode; see `docs/develop/front-end.rst`.
- **Event Production is blue and Projection is purple, everywhere.** An event is Projection's when it is a film (its kind), never because of a booked service. One switch (`lnl-partition`), one mark for a Projection row (`lnl-row-projection`, a thin purple bar at its left, never a filled row) and one tag. Every list of events or money carries the bar. Purple means nothing else. The bar is the maintainer's choice, so don't remove it because a design checker flags side bars. The rules are in `DESIGN.md`, "The two sides"; the classes and the `projection_marks` tags are in `docs/develop/front-end.rst`.
- **`requirements.txt` and `requirements_server.txt` are generated.** Never edit them by hand. Change the lists in `requirements/` and regenerate both with `uv pip compile`; the commands and the rules are under "Dependencies" in `docs/develop/contribute.rst`. Only a package our own code imports goes in the lists.
- **Don't copy Django's admin templates into `site_tmpl/admin/`.** Copies stop following Django upgrades; 39 stale ones crashed the admin on Django 5.2. The only override is `site_tmpl/admin/base_site.html` (LNL's name and colors); change the admin through `ModelAdmin` options or that file.
- **No real data in anything public.** Screenshots, fixtures, PR text and docs use invented names and figures. The repository is public.
- **Removed features stay removed:** the old equipment inventory, MDM and software inventory, password rotation, the Snipe checkout pages, Slack message reports, the Messages page (SMS, announcements), Workshops (the models, the officer pages and the public `/workshops/` page), Spotify song requests, the custom public pages and onboarding screens written in the admin (the `pages` app; the public pages live on the static website now), the API's token flow (token request and fetch, registered applications, the crew attendance endpoint), the old event search (`/db/oldsearch`), the `acct` app, the "events starting or ending now" email, everything RT, and card readers and the keys and seals on key rings (kept in the club's wiki). The workorder wizard's old back end was removed too; the wizard will be rebuilt with the events overhaul. `inventory/api.py` (the Snipe-IT client) is kept on purpose, so checkout can be rebuilt on it.
- **No hardcoded vocabularies.** Lists people may want to change (categories, sources, codes, rules, colors) are models editable in the Django admin, seeded by a migration, not constants in code. A change to them should never need a code push.
- **Hard to get wrong, never impossible.** Make the common mistake hard to make by accident (a warning, a confirmation, a default), but leave a deliberate way through for the unusual case. Finance's checks are the model for this.
- **django-reversion:** a model saved through a view must be registered (`@reversion.register`), or the save fails with `RegistrationError`. A page that reads history must cope with versions saved before a schema change, which raise `RevertError`.
- **Changing the events models** (fields, relations, primary keys, pricing, migrations 0017 or 0019) affects finance's money records. Read `docs/plans/events-overhaul-dependencies.md` first.
- Areas have their own CLAUDE.md with rules that apply only there: `events/`, `finance/`, `accounts/`, `members/`, `meetings/` and `data/`. Read it before working in that area.
- **Comments and docs are in the maintainer's plain style:** lead with what the code does or why, plain words, no em dashes or ` -- ` to join clauses. Docstrings say what something is for and any rule it keeps, not its name again. Mark unused code as unused rather than describing it as live. `docs/plans/documentation.md` has the full rule.
- **American English everywhere:** color, gray, canceled, license, organization, behavior, -ize. That covers pages, emails, PDFs, docs, comments and code names. A few stored names keep their British spelling and are never renamed: the status value `cancelled` and the fields and names that mirror it (`cancelled_reason`, `cancelled_on`, `States.CANCELLED`, `event.cancelled`), `FundSource.behaviour` and what is named after it, `QuickLink.colour`, the books file `service_colours.csv`, and anything in a committed migration. What people or Workday type is still understood in either spelling (the button color "grey", Workday's "cost centre").

## How work is done

- **Agents never commit, push, or open or merge a pull request unless the developer asks for that step.** Finish with the uncommitted diff and a proposed commit message.
- Large changes get a plan in `docs/plans/<feature>.md` (see `docs/plans/README.md`): the goal, the decisions made and why, phases, and a Progress section. Build one phase at a time, then stop for review. Keep the plan's decisions and progress current as you go: it is how the next person, or the next agent session, picks up the work.
- Branches come off `dev`, and pull requests go back into `dev`. `master` is production and only receives `dev`.
- Commit messages: one long descriptive subject line, a blank line, then one line per bullet or paragraph. No hard wrapping.

## Gotchas for agents

- In Git Bash, heredocs mangle backslashes and apostrophes, for example `\b` in a regex becomes a backspace character. Write scripts and any code containing regexes with the file-writing tool, not a heredoc.
- `sed -i` in Git Bash rewrites CRLF files as LF. Edit those files with the editor tool or Python.
- `django-reversion`'s middleware wraps every POST in one revision, so nested `create_revision()` blocks merge, and a revision keeps only one version of each row. Don't rely on history for step-by-step changes inside one request.
- The docs build (`docs/conf.py`) crashes on a relation declared on an abstract model. Put foreign keys on the concrete models.
- A headless browser for checking pages must run with its own profile (`--headless=new --user-data-dir=<scratch dir>`), otherwise it opens in the developer's own browser.
