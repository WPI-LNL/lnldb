# LNLDB
[![Django CI](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml/badge.svg)](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml) [![Coverage Status](https://coveralls.io/repos/WPI-LNL/lnldb/badge.svg?branch=master&service=github)](https://coveralls.io/github/WPI-LNL/lnldb?branch=master) [![Documentation](https://readthedocs.org/projects/lnldb/badge/?version=latest&style=flat)](https://lnldb.readthedocs.io/en/latest/)

LNLDB is the internal database and website of Lens and Lights (LNL), WPI's student lighting and sound club. It takes event requests and follows each event through crew, reports and billing. It also holds meetings, trainings, members, laptops and the Treasurer's books.

It runs on Python 3.12 and Django 5.2 LTS, and CI also tests it on Python 3.14. Production uses MySQL (MariaDB); your own copy uses a SQLite file, so you don't need a database server.

## What's in it

Each area of the site is its own Django app:

| App | What it holds |
|---|---|
| `events` | Events, clients, services and prices, crew, crew chief calls, hours, check-in, crew chief reports, GBM slides, surveys, calendars and Home |
| `finance` | The Treasurer's books: bills, the Workday import, funds, SGA funding requests and budgets, encumbrances, balances and reports |
| `analytics` | Charts and reports for officers of what LNL did, read from events and finance, and what charges on events were for |
| `accounts` | People, Preferences, officer positions, member lists, radios and login |
| `members` | Trainings only (see the note below the table) |
| `access` | Card access: who holds which level and until when, temp IDs and cards, and the lockbox's key rings |
| `meetings` | Meetings, attendance, minutes, meeting notices and crew lists |
| `projection` | Projectionists, their licenses, and film showings |
| `emails`, `pdfs`, `slack` | Sending emails, drawing PDFs (quotes, bills) and posting to Slack |
| `api` | Public, read-only data for the club's website |
| `devices` | Shared laptop passwords and who looked them up |
| `data`, `helpers` | What the whole site shares: menus, search, template tags, scheduled jobs, file storage, test helpers |

Despite its name, `members` holds only trainings: training types, sessions and each person's record. Everything else about members (the `User` model, profiles, member lists, groups) is in `accounts`. The name stays because Django stores it in the table names, the permissions (`members.view_training`) and the committed migrations.

`inventory` only keeps a Snipe-IT client, so equipment checkout can be rebuilt on it. `spotify` and `pages` are empty and stay until production drops their tables. Templates are in `site_tmpl/` and static files in `static/`, not inside the apps.

`docs/develop/architecture.rst` is the full map: how the apps depend on each other, the URL layout and who is allowed to do what.

## Set it up

Every command below runs from the top of the repository and works the same on Windows, macOS and Linux, except where a step says otherwise.

### 1. Install the tools

You need Git, Python 3.12 and [uv](https://docs.astral.sh/uv/). uv installs the Python packages at exactly the versions CI tests.

- **Windows:** `winget install astral-sh.uv`
- **macOS and Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh`

uv can also install Python for you: `uv python install 3.12`.

### 2. Get the code

```
git clone https://github.com/WPI-LNL/lnldb.git
cd lnldb
```

### 3. Install the packages

This makes a virtual environment in `.venv`, so nothing goes into your system's Python.

```
uv venv --python 3.12
uv pip sync requirements.txt
```

Run `uv pip sync requirements.txt` again whenever a pull changes `requirements.txt`. It installs what is new and removes what the project no longer uses.

Then activate it. Do this in every new terminal before running anything else:

- **Windows:** `.venv\Scripts\activate`
- **macOS and Linux:** `source .venv/bin/activate`

### 4. Build the database

```
python manage.py migrate
python manage.py devdata
```

- `migrate` makes the database at `runtime/lnldb.db` and applies every migration.
- `devdata` adds the club's lists (`load_reference`: the groups and their permissions, rooms, services, kinds, categories, meeting types, officer positions, finance's categories, funds and rules, WPI's terms and the rest, from each app's `reference.json`), then invented people, clients, events, meetings, trainings and books to try the pages on. It prints the accounts you can sign in as, one for each role, and their shared password. Run it again after every `migrate`: it only adds what is missing.

### 5. Run it

```
python manage.py runserver
```

Open http://localhost:8000/db/ and log in. The members' side is under `/db/`. The page at `/` is a 404 on purpose, because the club's public pages are a separate static site.

## Data to develop on

Many pages can't be judged with nothing in them. There are three levels of data, and the lowest one that answers your question is the one to use:

1. **The setup above.** The club's lists and invented records of every kind, with an account for each role.
2. **Real event names.** `python manage.py devdata --public-events` also brings in names, dates and locations from the live site's public API. It needs no account, and everything it imports is already public.
3. **A copy of production.** For a migration rehearsal or a question only real data can answer, ask the Webmaster. The scripts that load it are in `tools/devdata/`.

`docs/develop/dev-data.rst` has the details for each.

Never put real data anywhere public. Screenshots, tests, pull requests and docs use invented names and figures, because the repository is public.

## Settings

Nothing is needed to run it on your own machine. Keys and server settings aren't in the repository: they come from environment variables or a `.env` file at the top of the repository, and `lnldb/local_settings.py`, if you make one, runs last and can change anything.

| Setting | What it turns on |
|---|---|
| `DATABASE_URL` | A database other than the local SQLite file, e.g. `mysql://user:password@host/lnldb` |
| `SECRET_KEY`, `DEBUG` | Required on the server; the defaults are only safe locally |
| `ALLOWED_HOSTS` | Another address than `lnl.wpi.edu` |
| `EMAIL_URL` | Sending real email. Without it, or one of the older `WPI_SMTP_USERNAME`, `SENDGRID_USERNAME` and `MAILGUN_SMTP_LOGIN`, emails print in the terminal |
| `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET` | Posting to Slack and taking Slack's requests |
| `GRAPH_API_*` | Finding WPI people by name in people pickers |
| `SAML2_ENABLED` | Logging in with a WPI account |
| `AWS_*` | Keeping uploads in S3 instead of `runtime/media/` |

`lnldb/settings.py` lists every setting.

## Tests

```
python manage.py test --parallel 16 --keepdb
```

- New code comes with tests. GitHub runs the whole suite only for `master` and pull requests into it, so run it yourself first.
- Add an app name (`python manage.py test finance ...`) to run one app's tests.
- `--keepdb` keeps the test database in `default.sqlite3` so later runs skip about a minute of migrations. Delete that file after switching to a branch with fewer or different migrations.
- On Windows, one test always fails, in `accounts` (path separators), and the tests that read a PDF WeasyPrint drew are skipped. Compare against a clean checkout before blaming your change.

### PDFs and WeasyPrint

Every PDF (bills, quotes, invoices and SGA's report forms) is drawn by WeasyPrint, which uv installs with the rest. It also needs the Cairo, Pango and GDK-PixBuf libraries from your system. We are held at WeasyPrint 52.5, so follow these steps rather than the newest WeasyPrint docs (the [52.5 install page](https://doc.courtbouillon.org/weasyprint/v52.5/install.html) has the rest).

- **macOS:** `brew install cairo pango gdk-pixbuf libffi`. If it then says "Cannot load default config file", run `brew uninstall fontconfig` and `brew install fontconfig`.
- **Ubuntu and Debian:** `sudo apt-get install libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf2.0-0 libffi-dev shared-mime-info`
- **Fedora:** `sudo dnf install cairo pango gdk-pixbuf2 libffi-devel`
- **Arch:** `sudo pacman -S cairo pango gdk-pixbuf2 libffi`
- **Windows:** WeasyPrint finds the libraries through GTK, which must be 64-bit like your Python (`python --version --version` says which).
  1. Install the GTK3 runtime with the `gtk3-runtime-...-ts-win64.exe` installer from [GTK for Windows Runtime Environment Installer](https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer/releases). Or, in MSYS2, run `pacman -S mingw-w64-x86_64-gtk3`.
  2. Put its `bin` folder at the **front** of your `PATH`: `C:\Program Files\GTK3-Runtime Win64\bin` for the installer, or `C:\msys64\mingw64\bin` for MSYS2. The installer's own checkbox adds it at the end, where an older GTK that another program put on `PATH` wins.
  3. Open a new terminal. If WeasyPrint still says `dlopen() failed to load a library: cairo`, run `where libcairo-2.dll`: the first line must be the folder from step 2.

Check that it works, with your virtual environment active:

```
python -c "from weasyprint import HTML; HTML(string='<p>LNL</p>').write_pdf('check.pdf'); print('WeasyPrint works')"
```

Without these libraries the test suite still passes: nearly all the tests mock the PDF writer, and the few that read a drawn PDF are skipped. You just can't open a PDF locally. Don't switch a PDF to another engine to get round that. CI is the one place real PDFs are sure to be drawn.

### Checking pages and migrations

The test suite can't say whether a page looks right or whether a migration is safe on a database that already has rows. Two scripts in `tools/checks/` cover that, and both work on a copy of your database:

- `check_page.py` photographs pages in light and dark mode at desktop and phone width, and reports errors and broken layout.
- `check_migration.py` takes new migrations forward and back on an empty database, a copy of yours and MySQL.

"Checking pages and migrations" in `docs/develop/contribute.rst` has the commands.

## Read the docs locally

The docs are Sphinx pages in `docs/`, also published at [lnldb.readthedocs.io](https://lnldb.readthedocs.io/en/latest/). To read your own copy, build it, then serve the built folder:

```
python -m sphinx -M html docs docs/_build
python -m http.server 8100 --directory docs/_build/html
```

Then open http://localhost:8100. The server only shows the last build, so after editing a doc, build again and refresh. The built folder isn't committed.

- `docs/develop/` is for developers: start with `architecture.rst`, then `contribute.rst` and `front-end.rst`.
- `docs/reference/` explains how each app works.
- `docs/help/` is the user guide for members and officers.

## Making a change

`docs/develop/contribute.rst` has the full rules. The ones that catch people most:

- **Branches:** branch from `claudes-plan` and open the pull request into it. `master` is production, and gets `claudes-plan` in one deploy.
- **Migrations:** never edit a migration that has been committed, because people migrate their own databases as soon as a commit lands. Add a new one. Every migration has to work on MySQL and roll back.
- **Reference data:** the club's lists (categories, groups and the like) are in each app's `reference.json`, never in a migration. A new row goes in the file; changing a row production already has also takes a rows migration, since the load never overwrites.
- **Sample data:** a new model gets invented rows in its app's `devdata.py` in the same change, and a new required field a value there; `data/tests/test_devdata.py` fails until it has them. Never a real person, client, event or figure.
- **Packages:** `requirements.txt` and `requirements_server.txt` are generated. Change the lists in `requirements/` and regenerate both; "Dependencies" in `contribute.rst` has the commands.
- **Pages:** read `PRODUCT.md` and `DESIGN.md` first. Every page has to work in light and dark mode, and menus come only from `data/navigation.py`.
- **Docs:** when you change how something works, update its page in `docs/reference/` in the same change.
- **Removed features stay removed.** `CLAUDE.md` lists them.

Large changes get a plan in `docs/plans/` first (see `docs/plans/README.md`).

### Working with an AI agent

`CLAUDE.md` holds the instructions for any AI agent, and `AGENTS.md` points other agents to it. Every app but `inventory`, `helpers` and the empty ones has its own `CLAUDE.md`. Claude Code also gets skills from `.claude/skills/`: `check-page`, `check-migration`, `ui-pass` and `next-phase`.

## On the server

- `docs/develop/deploy.rst` covers how to deploy, what the server needs and what to check by hand afterwards.
- `python manage.py collectstatic` copies static files to the web server's folder.
- `python manage.py run_scheduled_jobs` runs every 15 minutes and sends the site's timed emails and reminders. `--list` shows each job and when it last ran.
- WPI login (django-saml2-auth) needs the Linux packages `xmlsec1` and `xmlsec1-openssl`.

## Questions

Ask in #db-devel on Slack or email the Webmaster at lnl-w@wpi.edu.
