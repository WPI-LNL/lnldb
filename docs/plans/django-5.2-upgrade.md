# Django 5.2 LTS and dependency upgrade

Status: Phases 1 to 4 and 5a built, reviewed by the maintainer 2026-12-16. Phase 4 is checked by the first CI run and the deploy; 5b (the server on RHEL 9) waits until after the deploy.

## Goal

Move the site from Django 4.2.13 to the Django 5.2 LTS series, bring every other dependency up to date, and leave the dependency list in a state where the next upgrade is one command.

Django 4.2 stopped getting security fixes in April 2026. Django 5.2 is the current long-term release and gets them until April 2028.

## What was asked

Upgrade Django to 5.2 LTS, upgrade all other dependencies, and look at pull request 1029 ("Upgrade dependencies"), which did part of this against `master` in July 2026.

## What the trial found (2026-12-09)

Before writing this plan, the unmodified code on `ui-overhaul` was run in a scratch environment outside the repository: Python 3.12, Django 5.2.20, and the newest release of every package the code imports. Nothing in the repository was changed.

- **Everything installs together.** 118 packages resolve with no conflicts, against 140 pins today.
- **The site starts.** `manage.py check` reports no issues.
- **No new migrations.** `makemigrations --check` finds nothing, and the migration plan is identical to today's. Neither Django 5.2 nor the newer packages (reversion, polymorphic, mptt, debug toolbar) add a migration. This is what makes rolling back simple.
- **Every admin add and edit page crashes.** `site_tmpl/admin/includes/fieldset.html` uses the `length_is` filter, which Django 5.1 removed. See "Admin templates" below.
- **The same set also resolves and starts on Python 3.14.** Only two packages change version (django-hijack 3.8.1, Sphinx 9.2.0). The suite was not run on 3.14.
- **The full suite: 2,525 tests, 13 fail.** Seven are the ones that always fail on Windows (four `pdfs` tests that need real WeasyPrint, two `slack` date formats, one `accounts` path separator). Six are caused by the upgrade:
  - Four `finance` admin tests (`test_admin`, `test_odd_data`): the `length_is` crash.
  - `accounts.tests.AccountsTestCase.test_user_add_view`: `UserAddForm` calls `clean_password2`, which Django 5.1 removed.
  - `finance.tests.test_frrf.PDFTests.test_the_breakdown_then_each_receipt_in_number_order`: the page where the first receipt was expected held something else. This is a real fault, not a test quirk, and it belongs to Phase 3. (Phase 3 found the cause: pypdf 7, not the layout. See Progress.)
- **Everything else passed unchanged**, including the code that leans on django-polymorphic, django-reversion, django-mptt, django-multiselectfield and the abandoned packages.
- **What the trial could not see:** real WeasyPrint output (it is stubbed on the Windows development machine), MariaDB, anything that only shows in a browser (the admin's look, the log out links, the lookup boxes), and the outside services.

## Decisions

- **Django stays on the 5.2 series.** The hand-written list says `Django>=5.2,<5.3`, so a routine re-lock picks up 5.2 patch releases and never 6.x. Today that is 5.2.20. The next LTS is 6.2 (April 2027). Django 6.0 also needs MariaDB 10.6, and production runs 10.5, which is the oldest version Django 5.2 accepts.
- **Python stays 3.12 for the Django upgrade, then moves to 3.14 as its own phase.** The server runs 3.12 and the club is open to moving. Changing Django and Python in one release would make a failure hard to attribute, and the trial shows nothing in this upgrade needs a newer Python. On 3.12 two packages sit one release behind their newest: Sphinx 9.1.1 (9.2 needs 3.13) and django-hijack 3.7.9 (3.8 needs 3.14).
- **Pull request 1029 is ported, not merged.** It targets `master`, from before the Bootstrap 5 port and the Spotify removal, so it conflicts in `requirements.txt` and edits code that no longer exists. Four of its fixes are redone here and credited in the commit message: the optional-password form (`validate_passwords` replaces `clean_password2`), the `STORAGES` setting, the WeasyPrint URL fetcher class, and `cache.clear()` in the calendar feed test. Not ported: its Spotify edit (the code is gone), its logging edits (commented-out experiments), and its pins (older than today's). The developer closes 1029 as superseded once this lands.
- **Pins become short hand-written lists plus a generated lock.** Today `requirements.txt` is one `pip freeze`: what the site needs, test tools, docs tools and leftovers, all at the same level. New layout:
  - `requirements/base.in`: what the site imports. `requirements/server.in`: base plus `mysqlclient`. `requirements/dev.in`: base plus test tools, the debug toolbar, flake8 and docs tools.
  - `uv pip compile` turns these into the fully pinned `requirements.txt` (from `dev.in`) and `requirements_server.txt` (from `server.in`). The file names stay, so the server's install step, CI, Read the Docs and the README keep working.
  - The server stops installing Sphinx, test tools and the debug toolbar. For that, `settings.py` loads `debug_toolbar` only when it is installed and `DEBUG` is on.
  - The lock is compiled with `--universal` so one file serves Linux (server, CI) and Windows (developers).
- **Packages nothing imports are removed**, after checking the server's own settings for the four marked below.
- **Small abandoned packages are replaced; larger ones are kept and recorded as debts.** The developer's choice. See the tables.
- **No change to how the site looks or behaves is intended.** Where a newer package changes output (PDFs, admin pages, forms), the phase compares before and after.
- **Work happens on a new branch off `ui-overhaul`**, since that is where the Bootstrap 5 port and the dead-code removals live. It goes to `dev` after them.

## The packages

Versions on the right are today's newest for Python 3.12. The lock decides the exact numbers when each phase is built.

### Move together with Django (Phase 2)

Most of these now require Django 5.2, so they cannot move earlier.

| Package | Now | Target | Note |
|---|---|---|---|
| Django | 4.2.13 | 5.2.20 | |
| django-polymorphic | 3.1.0 | 4.11.7 | Events are polymorphic and finance reads them. Highest risk. Supports 4.2 as well, so it is bumped alone first. |
| django-reversion | 5.1.0 | 6.5.2 | No new migration. Check the history pages against versions saved before the upgrade. |
| django-mptt | 0.16.0 | 0.22.0 | Finance's category trees. |
| djangorestframework | 3.15.2 | 3.18.3 | |
| drf-spectacular | 0.28.0 | 0.30.0 | |
| django-crispy-forms / crispy-bootstrap5 | 2.3 / 2026.3 | 2.7 / 2026.9 | Nearly every form. Compare rendered forms. |
| django-debug-toolbar | 4.4.6 | 9.0.0 | Developers only. Adds no table unless its database store is turned on. |
| django-hijack | 3.7.1 | 3.7.9 | `HIJACK_ALLOW_GET_REQUESTS` and `SHOW_HIJACKUSER_IN_ADMIN` are no longer read by hijack 3; remove them. |
| django-formtools | 2.5.1 | 2.7 | |
| django-ical (+ django-recurrence) | 1.9.2 (1.11.1) | 1.10.0 (1.15.1) | |
| django-extensions | 3.2.3 | 4.1 | |
| django-environ | 0.11.2 | 0.14.0 | |
| django-permission2 | 2.1.0 | 2.2.0 | |
| django-multiselectfield | 0.1.13 | 1.0.1 | Named in four `accounts` migrations. |
| django-storages | 1.14.4 | 1.14.6 | |
| grafana-django-saml2-auth | 3.18.1 | django-saml2-auth-community 3.23.0 | The package was renamed and the old name is marked inactive. Same module, `django_saml2_auth`. Login is tested by hand, see Risks. |
| msal, PyJWT, pysaml2, pyOpenSSL, cryptography | 1.31.1, 2.10.1, 7.5.0, 24.3.0, 44.0.0 | 1.40.0, 2.15.1, 7.5.5, 26.5.1, 51.0.1 | Moved here from Phase 3: the SAML package needs PyJWT 2.13+, which needs a newer msal, and pysaml2 7.5.5 needs pyOpenSSL 26. They are the login stack, so they move with it. |
| django-ajax-selects | a commit on a personal fork (3.0.2) | 3.0.3 from PyPI | The fork's fix (a crash when `django.jQuery` is undefined) was merged upstream and released in 3.0.3. Check the lookup boxes in a browser after switching. |
| model-bakery, factory_boy | 1.20.0, 3.3.1 | 1.25.0, 3.3.3 | Tests only. |
| whitenoise, mysqlclient | 6.8.2, 2.2.6 | 6.12.0, 2.3.2 | |

### Not tied to Django (Phase 3)

| Package | Now | Target | Note |
|---|---|---|---|
| weasyprint | 52.5 | **held at 52.5** | Newer versions need Pango 1.44; RHEL 8 stops at 1.42.4 and the server is not moving to RHEL 9 yet. Decision (2026-12-09): hold it in `constraints.txt` with that reason, and lift the hold when the server moves to RHEL 9. Phase 3 checks, on Linux with real Pango, that 52.5 still draws both invoices with the newer Pillow, tinycss2, cssselect2 and html5lib, and caps any that break it. It draws the 2025-style event invoice and quote (events on the new discount system) and the multi-bill invoice; every other PDF uses xhtml2pdf. |
| xhtml2pdf | 0.2.16 | 0.2.29 | Every other PDF, including the Budget Report Form and the Funding Request Report Form. No longer pulls in pyHanko. |
| reportlab | 4.2.5 | 5.1.3 | Major version. Used directly by `finance/frrf.py`. |
| pypdf | 5.1.0 | 7.3.1 | Two major versions. |
| pillow | 11.0.0 | 13.0.0 | |
| icalendar | 6.1.0 | 7.3.3 | Major version. `events/cal.py` and the calendar feeds. |
| slack_sdk, requests, boto3 | 3.34.0, 2.32.3, 1.35.90 | 3.50.0, 2.34.2, 1.44.21 | They talk to outside services, so tests mock them. Checked by hand after deploy. (msal moved in Phase 2.) |
| RapidFuzz, openpyxl | 3.11.0, 3.1.5 | 3.14.7, 3.1.5 | |
| Sphinx, sphinx-rtd-theme, sphinx-issues | 8.1.3, 3.0.2, 5.0.0 | 9.1.1, 3.1.0, 6.0.0 | Build the docs and read the warnings. |
| coverage, coveralls, Faker | 7.6.10, 4.0.1, 33.1.0 | 7.18.0, 4.1.0, 40.69.0 | |

### Replaced (Phase 1)

| Package | Why | Replacement |
|---|---|---|
| raven | Sentry's old client, last released in 2018 | `sentry-sdk`, reading the same `SENTRY_DSN`. `raven.fetch_git_sha` (the build number in the footer and in asset URLs) becomes a few lines of our own. |
| PyPDF2 | Deprecated in favour of pypdf | Nothing. Its only users, `pdfs/overlay.py` and `pdfs/utils.py`, have no callers and call names PyPDF2 3 already removed. Delete both files. |
| six | Python 2 compatibility | Plain Python 3 in the twelve files that import it. |
| django-test-without-migrations | Last released in 2017; only adds a `--nomigrations` flag nothing uses | Nothing. |

### Removed: nothing imports them (Phase 1)

`django-nose`, `nose`, `pep8`, `mechanize`, `Paste`, `docopt`, `line_profiler`, `dealer`, `django-compressor` (with `rcssmin`, `rjsmin`), `django-uuidfield`, `jsmin`, `app-version`, `Markdown`, `qrcode` (Spotify's), `pytz`, the `setuptools` pin, and the two git-fork installs `django-natural-duration` and `tolerance`. `django-lineage` is in `INSTALLED_APPS` but no template loads its tags; it leaves both.

Many other pins (`pyHanko`, `oscrypto`, `uritools`, `python-bidi` and so on) were only ever dependencies of dependencies. They are not listed by hand any more; the lock includes them only if something still needs them.

`redis` and `gunicorn` were removed too, after the server check (see Progress): nothing in the repository used them, there is no `local_settings.py`, and Passenger serves the site. `whitenoise`, `django-storages` and `boto3` are switched on by environment variables and stay, though production uses none of them today.

### Kept, though abandoned or slow-moving (debts)

All of these load and pass on Django 5.2 today. Each has a way out if it stops working.

| Package | Last release | Used for | Way out |
|---|---|---|---|
| django-jchart | 2017 | The four survey charts (`events/charts.py`) | Draw them with the site's own chart code, as finance does. |
| django-multiupload | 2021 | Meeting attachments (`meetings/forms.py`) | A multiple-file field of our own; Django's docs give the pattern. |
| ldap3 | 2021 | WPI directory lookups (`accounts/ldap.py`) | It already warns about a name `pyasn1` plans to remove. Watch for a release, or pin `pyasn1`. |
| django-watson | 2023 | Nothing; it only re-indexes on save | Already scheduled to go in `dead-code-cleanup.md` Phase 4. |
| django-markdown-deux, django-easymde | 2023, 2024 | Markdown rendering and the editor | Small and stable; replace only if they break. |

## Admin templates

`site_tmpl/admin/` held 39 copies of Django's admin templates. On 5.2 they sat in front of the newer stock templates.

The plan first counted 25 of them as "customised by LNL", by comparing them with Django 4.2. Building Phase 2 showed that was wrong: compared with Django 3.2, 4.0 and 4.1, nearly all of them are untouched copies of an older Django (the `length_is` crash in `includes/fieldset.html` was stock Django 3.2). LNL's own edits come down to three: the site name "LNLDB", a black header, and grey breadcrumbs and table captions.

**Decision (Phase 2):** delete all 39 copies and keep one small `site_tmpl/admin/base_site.html`, built from Django 5.2's, that carries those three edits. The admin now follows Django upgrades by itself, including its own dark mode, which was checked in both themes.

`base.html` also logs out with a plain link. Django 5.0 only logs out on a POST, so that link would return "method not allowed". The same goes for the Log out links in `site_tmpl/admin.nav.html` and `site_tmpl/my.nav.html` whenever SAML login is off (local development; production logs out through SAML, which still accepts a link). All three become small POST forms styled as links.

## Other code changes Django 5.x forces

| Where | Change | Since |
|---|---|---|
| `lnldb/settings.py` | `DEFAULT_FILE_STORAGE` is ignored; use `STORAGES`. **Silent failure:** with the old setting, a server using S3 would quietly save uploads to local disk instead. | 5.1 |
| `accounts/forms.py` | `UserAddForm.clean_password2` no longer exists upstream; override `validate_passwords`. | 5.1 |
| `site_tmpl/admin/includes/fieldset.html` | `length_is` filter removed. | 5.1 |
| Log out links (three templates) | Logging out needs a POST. | 5.0 |
| `lnldb/settings.py` | `USE_L10N` is ignored; remove it, with the dead hijack settings and the duplicate context processor. | 5.0 |
| `site_tmpl/workorder.html` | A bare `{{ formset }}` now renders as divs, not a table. Nothing used the template after the wizard removal, so Phase 2 deleted it. | 5.0 |
| `finance/models.py` | `CheckConstraint(check=...)` becomes `condition=...` (twelve places). A warning on 5.2, an error on 6.0. The committed migrations keep `check=`; that is a job for the 6.x upgrade. | 5.1 |
| `accounts`, `api`, `events`, `meetings` `__init__.py` | `default_app_config` has been ignored since 4.1; remove the four lines. | tidy |
| `pdfs/views.py` | WeasyPrint's function-style `url_fetcher` gives way to a `URLFetcher` class. | WeasyPrint 68 |

The first, fourth, fifth and eighth also work on Django 4.2, so they go in Phase 1, before the version changes.

## To check on the server before Phase 2

None of this is in the repository, and each item changes what the plan must do.

1. `.env`: is `AWS_ACCESS_KEY_ID` set (uploads on S3)? Is `SENTRY_DSN` set? `USE_WHITENOISE`? `SAML2_ENABLED`?
2. `local_settings.py`, if there is one: any cache, session or storage settings, and anything that imports a package this plan removes.
3. How the site is served. `passenger_wsgi.py` still points at a Python 3.6 path; correct it or delete it if it is unused.
4. The Pango version (`pango-view --version`). WeasyPrint 70 needs 1.44 or newer.
5. The MariaDB version, to confirm it is still 10.5 or newer.

## Phases

One phase at a time, then stop for review. Every phase ends with the full suite (`python manage.py test --parallel 16`) compared against a clean checkout, because seven tests always fail on Windows.

1. **Clean the list, on Django 4.2, with no version changes.** New `requirements/` lists and the uv-generated locks, held to today's versions with a constraints file so only the removals show. Remove the unused packages. Replace raven, PyPDF2, six and django-test-without-migrations. Make the changes that already work on 4.2 (`STORAGES`, POST log out, settings tidy, `default_app_config`). Delete stale service files (`.travis.yml`, `.pyup.yml`, `.landscape.yml`, `bin/pre_compile`). Document the re-lock command in `docs/develop/contribute.rst`. Tests must match the baseline exactly.
2. **Django 5.2 and the packages tied to it.** django-polymorphic first, alone, still on 4.2. Then Django and the rest of the first table. Port the remaining 1029 fixes. Rebuild the admin templates. Fix what the tests show. Run once with `-W error::DeprecationWarning` scoped to our own code and clear what it reports. Then rehearse on a MariaDB 10.5 copy of production: `migrate --plan` shows nothing to apply, and a click-through of events, finance, the admin, history pages, search, log in and log out.
3. **Everything not tied to Django.** The PDF libraries first and separately: render each PDF the site makes (invoice, multi-bill, quote, Budget Report Form, Funding Request Report Form, the projection and event PDFs) from invented data before and after, on Linux, and compare page count, extracted text and a side-by-side image. Then icalendar (compare a feed before and after), the service clients, the docs build and the test tools. The phase ends with every remaining hold lifted from `requirements/constraints.txt` and both locks recompiled with `--upgrade`, so the packages we only get indirectly (urllib3, lxml, certifi and the rest) move too. After it, `constraints.txt` holds only deliberate holds, each with its reason. Expected exceptions: Django stays on 5.2.x; WeasyPrint waits on the server's Pango; Sphinx and django-hijack sit one release behind until Phase 5; the abandoned packages in the debts table have no newer release. (After Phase 2, 64 of the 129 locked packages were behind their newest release, all of them Phase 3's.)
4. **CI, docs and deploy.** CI installs with uv from the lock, runs the suite in parallel, moves to current `actions/checkout` and `actions/setup-python`, and loses the dead `rt/api.py` omit. Turn on Dependabot for the three `.in` files if the developer wants it. Update `README.md`, `docs/develop/index.rst` (still says Django 2.2) and the reference pages for anything that changed. Write the deploy steps: install from `requirements_server.txt`, `collectstatic`, `migrate` (expected to do nothing), restart, the by-hand checks in Risks. Rolling back is the old lock and the old code.
5. **Python 3.14**, after the Django release has been live without trouble. Split in two (decision of 2026-12-09, see Progress): **5a**, the code works on 3.14 and CI tests 3.12 and 3.14 side by side; **5b**, the server, Read the Docs and the lock move to 3.14 when the server moves to RHEL 9, since RHEL 8's packages stop at Python 3.12. For 5b: raise `--python-version` in the two re-lock commands (and contribute.rst) to 3.14, so the lock drops its 3.12 branches; set `.readthedocs.yaml` to 3.14; build the server's environment from Python 3.14 as in `docs/develop/deploy.rst`; drop 3.12 from the CI matrix; update README, CLAUDE.md and the deploy page. Re-lock for 3.14, run the suite on it, move CI, Read the Docs and the server together, update the README.

## Risks

- **Things tests cannot see.** SAML login, LDAP lookups, Microsoft Graph, Slack and S3 are all mocked or switched off in tests. After deploy, by hand: log in and out through Microsoft, add a user by directory lookup, send a meeting notice, post to Slack's testing channel, upload and open an attachment.
- **PDFs change shape quietly.** WeasyPrint 52 to 70 and ReportLab 4 to 5 can move text without failing a test, and most tests mock WeasyPrint. Hence the before-and-after comparison in Phase 3. If invoices cannot be matched, WeasyPrint stays pinned and is recorded as a debt.
- **Polymorphic events.** A change in how django-polymorphic builds queries would show up in event lists and in finance's event figures. Compare finance's report totals on the production copy before and after.
- **History.** Versions saved by django-reversion 5 must still open under 6. A page that reads history already has to cope with `RevertError`; check a few old records anyway.
- **The dead-code plan.** Its Phase 3 (delete the `spotify` shell) and Phase 4 (watson, `authtoken`) are independent of this one. django-watson passed the trial on 5.2, so neither plan has to wait for the other.

## Progress

- 2026-12-09: trial run and plan written. The developer chose: target Python 3.12 now and move Python afterwards, port pull request 1029's fixes instead of merging it, short lists with a generated lock, and replace only the small abandoned packages. Trial result: 6 tests fail because of the upgrade (listed above), and no migration is needed. Plan committed as ce18573 on the new branch `django-5.2`, off `ui-overhaul`.
- 2026-12-09: Phase 1 built. `requirements/` holds `base.in`, `server.in`, `dev.in` and `constraints.txt`; `requirements.txt` and `requirements_server.txt` are now generated by `uv pip compile --universal --python-version 3.12`. Every version is unchanged (checked package by package against the old file); the server lock drops the docs, test and debug-toolbar packages. Removed: the 23 unused or replaced packages, six (twelve files), `pdfs/overlay.py` and `pdfs/utils.py`, the `default_app_config` lines, `USE_L10N`, the dead hijack settings, the duplicate context processor, `S3_USE_SIGV4`, `.travis.yml`, `.pyup.yml`, `.landscape.yml`, `bin/pre_compile`. Sentry now goes through `sentry-sdk` (same `SENTRY_DSN`; reports unhandled errors with the user, and anything logged at ERROR); the build number comes from `lnldb/release.py`, which reads `.git` without git and has its own tests. `STORAGES` replaces `DEFAULT_FILE_STORAGE`. The debug toolbar loads only where it is installed and `DEBUG` is on. The three log out links are POST forms, checked in light and dark mode, with a test. `gunicorn` and `redis` stay in `server.in` until the server is checked. Both locks install into clean Python 3.12 environments and pass `manage.py check`; full suite on the new lock: 2,525 tests, only the 7 Windows-only failures, the same as before.
- 2026-12-09: server checks answered. `AWS_ACCESS_KEY_ID` not set (uploads are on local disk), `SENTRY_DSN` set but the Sentry account is probably lapsed (no reports for a long time), `USE_WHITENOISE` not set, `SAML2_ENABLED` true. No `local_settings.py`. Served by Apache httpd on RHEL 8. MariaDB 10.5.29. **Pango 1.42.3, older than the 1.44 WeasyPrint 53 and later need**, so WeasyPrint 70 cannot run on the server as it is; the WeasyPrint row in the Phase 3 table needs a decision.
- 2026-12-09: how the site is served. httpd's `mod_passenger` (Passenger 6.0.26) runs `passenger_wsgi.py` with `PassengerPython` set to the server's virtualenv, which is already Python 3.12. No gunicorn process runs; the `ProxyPass` lines in the httpd config belong to other sites on the same machine. On the server `redis` was installed only for `spotipy`, which went with Spotify. Removed `gunicorn` and `redis` from `server.in` and `constraints.txt`, and the dead `python3.6` path from `passenger_wsgi.py`. The server's environment still holds removed packages such as `spotipy`, so the deploy in Phase 4 builds a fresh virtualenv from `requirements_server.txt` instead of installing over the old one. Restart is `touch tmp/restart.txt`.
- 2026-12-09: the developer confirmed production runs MariaDB (`SELECT VERSION()`); the `mysql://` in `DATABASE_URL` only names Django's MySQL backend, which serves both.
- 2026-12-09: Phase 2 built. django-polymorphic 4.11.7 went first, alone, on Django 4.2: full suite unchanged, no migration. Then Django 5.2.20 and the rest of the Phase 2 table, plus the login stack (msal, PyJWT, pysaml2, pyOpenSSL, cryptography, see the table). `grafana-django-saml2-auth` is now `django-saml2-auth-community`; django-ajax-selects comes from PyPI (3.0.3) instead of a fork. Code: `CheckConstraint(check=...)` is `condition=` in `finance/models.py` (no migration; the committed migrations keep `check=`); `UserAddForm` lost its `clean_password2` override, since Django's own `validate_passwords` already allows both boxes empty; the 39 admin template copies became one `base_site.html` (see Admin templates); `site_tmpl/workorder.html` deleted; the two event admins use reversion's history template, with tests (`events/tests/test_admin.py`). PR 1029's `cache.clear()` was already in the calendar test; its WeasyPrint fetcher belongs to Phase 3. CLAUDE.md, PRODUCT.md and README say Django 5.2, and CLAUDE.md forbids copying admin templates again.
- Phase 2 tests: full suite on Django 5.2, with `DeprecationWarning` from our own code turned into errors, 2,534 tests, only the 7 Windows-only failures.
- Phase 2 rehearsal, on a fresh copy of the production dump in local MariaDB 10.5.29: this branch's migrations applied on Django 4.2 in 15 s; on Django 5.2 `migrate --plan` had nothing to do and `check` passed. 413 pages (every page without an id, a sample of events, clients, people and meetings, and every admin list, edit and history page) were loaded as a superuser on 4.2 and again on 5.2 and compared. Statuses matched except the three event History pages, which crashed on 5.2: django-polymorphic's child admin chose Django's own history template, which cannot read reversion's list (on 4.2 it had shown empty rows through LNL's old copy). Fixed as above and re-checked on the copy. Outside the admin, only four pages' text differed: the order of crew names on the event list (the query leaves it unordered) and the generation timestamp in the three calendar feeds. Every finance page's text was identical, so finance's figures did not move. Old saved versions that cannot be previewed (their related rows are gone) fail the same way on 4.2 and 5.2; one version page that crashed on 4.2 opens on 5.2. Calendar feeds and the JSON event lists take 20 to 50 s on real data on both versions, which is not new.
- 2026-12-09: WeasyPrint decision. RHEL 8's newest Pango is 1.42.4 and the server is not moving to RHEL 9 yet, so WeasyPrint stays at 52.5 (Ben Feinberg pinned it there in August 2025, two days after adding it, almost certainly for the same reason). The alternative, moving the two invoices to xhtml2pdf, was not chosen. Only `write_weasyprint_pdf` uses it: the 2025-style event invoice and quote, and finance's multi-bill invoice, which shares that stylesheet.
- 2026-12-09: WeasyPrint 52.5 checked against the Phase 3 libraries, before building Phase 3. Two scratch environments, one from today's lock and one from a candidate Phase 3 lock (everything upgraded, only WeasyPrint held: Pillow 11 to 13, tinycss2 1.4 to 1.5.1, cssselect2 0.8 to 0.10.1, lxml 5 to 6 and the rest), drew four invoices from invented data: a short and a long 2025-style event invoice, a multi-bill with three event invoices attached, and a 40-event multi-bill. All 10 pages had identical text and identical pixels at 144 dpi. The `@font-face` step was checked separately: in both, WeasyPrint read the same four Helvetica Neue rules and loaded the same four font files. Limits: this ran on Windows with conda-forge's Pango 1.58.3, because its Pango 1.42 build for Windows lacks the FreeType backend WeasyPrint needs; that Pango's newer Fontconfig rejects the font rules WeasyPrint 52.5 writes, so the pages fell back to Noto Sans in both runs. The comparison is still fair, since only the Python libraries differed between the runs. The server's own Pango 1.42 is checked by opening a 2025-style invoice and a multi-bill after deploy (Phase 4). The kit (render script, comparison script, `run.sh` for Linux) is kept outside the repository.
- 2026-12-09: Phase 3 built. `requirements/constraints.txt` now holds only `weasyprint==52.5`, with its reason; both locks were recompiled with `--upgrade`, so every package that can move did (127 packages in the development lock, 86 on the server). The server lock loses pyHanko and what came with it (qrcode, python-bidi, oscrypto, uritools, tzlocal, asn1crypto), since xhtml2pdf 0.2.29 no longer needs them. Still behind, each because another package caps it and not by our choice: docutils 0.22 (Sphinx 9.1 wants under 0.23), xmlschema 2 and elementpath 4 (pysaml2), python-dateutil 2.9 (botocore). Sphinx is 9.1.1 and django-hijack 3.7.9 on Python 3.12; the lock already names 9.2.0 and 3.8.1 for 3.14 (Phase 5).
- Phase 3 found one real fault: pypdf 7 refuses to change a page that does not belong to a `PdfWriter`, and `finance/frrf.py` drew PDF receipts from pages read straight from a `PdfReader`. Because `receipt_pages` catches every failure, every PDF receipt in the Funding Request and Budget Report Forms silently became a "could not be included" page; this was the trial's failing FRRF test, not a pagination change. Fixed by copying the pages into a writer (`PdfWriter(clone_from=...)`), with two new tests (a two-page PDF receipt, and one saved sideways) that pass on both the old and new libraries. finance/CLAUDE.md notes it. The docs build needed two fixes for Sphinx 9 in `docs/conf.py`: it now hands Django's base `Model` (no `_meta`) to our autodoc hook, and the theme path line is no longer needed. `language = 'en'` silences a warning; the one warning left is the theme's deprecated `analytics_id`, kept so Google Analytics keeps working.
- Phase 3 checks. Full suite with `DeprecationWarning` from our own code as errors and real WeasyPrint: 2,536 tests, only the Windows-only failures. PDFs: 27 documents made by xhtml2pdf (from the test suite's own data) re-drawn on the old and new libraries have the same pages and words; xhtml2pdf 0.2.29 sets lines slightly tighter. The finance forms with PDF receipts, after the fix, have the same page counts and text as before, and the receipt pages are pixel-identical. WeasyPrint as in the entry above. On the production copy, every page from the Phase 2 rehearsal was loaded with the Phase 2 libraries and again with Phase 3's: the same 18 pages answer non-200 in both (expected: missing files, removed pages), 352 pages have identical text, and no admin page changed. The projection PDF differs only in ReportLab's credit line; the event list only in its unordered crew names. The three calendar feeds hold the same 3,388 events; twelve descriptions that held a stray carriage return are now written correctly (icalendar 6 wrote a raw `\r`, icalendar 7 a `\n`). A first timing suggested `feed.ics` had become far slower; measured again side by side it makes the same 32,614 queries in about the same time on both (105 s against 115 s), so the slow run was the machine being busy. The feeds are slow on real data because `cal_desc` makes several queries per event, which is not new (a follow-up, not part of this plan). Docs: both Sphinx versions build all 123 pages; 121 have identical text, and the other two differ only in how Sphinx 9 prints enum signatures and two type hints.
- 2026-12-09: Phase 3 committed as bb8deb9. The local `.venv` was rebuilt on Python 3.12 from the new lock (the developer's choice); the full suite there gives the same 7 Windows-only failures.
- 2026-12-09: Phase 4 built, except what needs GitHub or the server. CI (`.github/workflows/django-ci.yml`): `actions/checkout@v7` and `actions/setup-python@v7` (from v2), uv through `astral-sh/setup-uv@v10.4.2` (it publishes no floating major tag), `uv pip sync --system requirements.txt` so CI tests exactly the lock, and `manage.py test --parallel` under coverage. Coverage's settings moved to a new `.coveragerc` (parallel data files, `concurrency = multiprocessing`, the old omit list without the dead `rt/api.py` and `src/*`), because the test worker processes read only that file; checked locally that the workers' coverage is collected and combined. The coveralls finishing job uses `uvx`, since Ubuntu 24.04's own Python refuses `pip install`. Not run yet: there is no Linux machine here, so the first real run is the push. Dependabot (the developer's choice): GitHub Actions only, monthly, against `dev`; Python packages stay a deliberate re-lock. Docs: README's install section now uses uv and Python 3.12 and says that Django will not start without Cairo and Pango (WeasyPrint is imported when the site loads); `docs/develop/index.rst` no longer says Django 2.2; contribute.rst says how to install the lock. New page `docs/develop/deploy.rst`: what the server needs, a routine release, a release with a fresh virtual environment (old one moved aside at the same path so `PassengerPython` does not change, and moved back to roll back), and the checks by hand. Every server package except mysqlclient has a wheel for RHEL 8's glibc 2.28 (checked against PyPI); mysqlclient 2.3.2 is built from source, as 2.2.6 was. Read the Docs needs no change: its builds already run on Python 3.12 and have succeeded.
- Left for Phase 4 to finish: push the branch and read the first CI run (real WeasyPrint on Linux, the parallel suite, coveralls); then the deploy itself with `docs/develop/deploy.rst`, and the checks by hand, including the two WeasyPrint invoices on the server's Pango 1.42.
- 2026-12-09: Phase 4 committed as 39e398a; the developer pushed `django-5.2` to GitHub. No CI run yet: the workflow runs for pushes to `master` and `dev` and for pull requests into them, and GitHub has no `dev` branch, so the first run comes with a pull request.
- 2026-12-09: Phase 5a built, at the developer's request before the Django release is live. Python 3.14.7, from the same lock (it already names Sphinx 9.2.0 and django-hijack 3.8.1 for 3.14). One fault: from Python 3.14 a `functools.partial` stored on a class binds like a method, and `helpers.util.curry_class` returned one, which the views store as `formset.form`; every such formset (crew chiefs, services, hours, attachments, extras: ten places) passed the formset to the form as its `event`. `curry_class` now returns a subclass with the arguments filled in, which behaves the same on every version; `helpers/tests.py` covers it (two of its tests fail on 3.14 without the fix). With that, the full suite on 3.14 matches 3.12: 2,540 tests, only the 7 Windows-only failures. No deprecation warning on 3.14 points at our code except Django 6 notices: `check=` in two committed finance migrations (left alone, they are committed) and one `format_html()` with no arguments in `finance/templatetags/finance_extras.py`, now `mark_safe`. Real WeasyPrint 52.5 on 3.14 (the Phase 3 kit) draws the four invoices with the same text and pixels as on 3.12, and the `pdfs` and FRRF tests pass with it. The docs build on 3.14 (Sphinx 9.2): 124 pages, the same one warning. Coverage collects from the parallel test processes on 3.14. No installed package imports a module Python 3.13 removed, except in unreachable or guarded code (msal's Python 2 branch, cffi's guarded distutils shim).
- 2026-12-09: the developer chose to keep the server on Python 3.12 until it moves to RHEL 9 (3.12 has security fixes until October 2028, and Django 5.2 supports it), and to have CI test both 3.12 and 3.14 until then (`fail-fast: false`, so one failing does not cancel the other). That is 5b above. Linux's new default way of starting worker processes on 3.14 (forkserver) is first exercised by CI.
