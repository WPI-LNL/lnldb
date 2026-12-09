# Dead code cleanup

Status: Phases 1 and 2 built, waiting for review. Phase 3 waits for production to apply Phase 2's migrations.

## Goal

Remove apps and code that nobody uses any more, so the codebase only holds what the club runs. This follows the 2026-12-09 removals listed in the root CLAUDE.md under "Removed features stay removed".

## What was asked

The developer asked what every app is for and which are dead, and chose to remove:

- **Spotify** (song requests at events). It was barely used: 24 sessions in total, mostly 2022 to 2023. The last request came in November 2024, and the one session since then got none. Its tests mock the Spotify API, so nothing shows it still works live.
- **The workorder wizard back end**: three views in `data/views.py` whose URLs have been commented out since December 2024. The wizard will be rebuilt with the events overhaul. Until then, the old code goes.
- **The `acct` app**: its models were deleted in 2016. One live part remains: its `ready()` replaces the user search adapter that `accounts` registers, adding name, group, owned events and organizations to what search matches.
- **The Heroku files** (`Procfile`, `app.json`) and the **old event search** (`/db/oldsearch`), which the site-wide search has replaced.
- **The token half of the API** (after the investigation below).
- **django-watson**, as a later phase (nothing searches through it any more, but it still re-indexes on every save).

## Decisions

- **`acct`'s search adapter moves into `accounts`** before `acct` goes, so user search matches the same fields as before.
- **`acct` leaves `INSTALLED_APPS` with no migration.** Its migrations only ever created and then deleted tables, so it has no tables left. Its rows in `django_migrations` stay behind, and they do no harm.
- **Spotify comes out in two steps**, because it is a whole app with tables:
  1. A migration in `spotify` deletes its models (dropping the tables). The same change removes every use of the app: the event page's Apps tab (Spotify was its only applet), the API endpoints and tests, its views and templates, `spotipy`, its settings, and the docs.
  2. Once production has migrated, the `spotify` package and its `INSTALLED_APPS` entry go.
  Removing the app before its tables are dropped would leave orphaned tables. Production would also keep `spotify` rows in `django_migrations` with no app behind them.
- **The API keeps only its public, read-only endpoints** (officers, office hours, events, notifications, sitemap). The token request and fetch pages, `TokenRequest`, `data.Extension` (registered applications), the crew attendance write endpoint, the SMS opt-in form those pages used, and the `CRYPTO_KEY` and `TFV_CODE_EXPIRES` settings go.
- **`rest_framework.authtoken` stays installed for now**, with `TokenAuthentication` in the REST framework defaults. Its table is third-party and empty in production, and removing the app would leave it orphaned. It goes in Phase 4 with watson, which has the same problem.
- **Permissions of the removed models stay in production's database.** Django leaves stale permissions and content types behind on purpose; `manage.py remove_stale_contenttypes` clears them if anyone wants to. The group fixture (`fixtures/groups.json`) no longer grants them.
- **The workorder wizard help page** (`docs/help/clients/workorder-wizard.rst`) stays for now. The rebuild will replace it, so a new help page isn't needed now.

## The `api` app (investigated in Phase 1)

It has two halves:

- **Public, read-only:** officers, office hours, events, website notifications and the sitemap, with no login. Nothing in this repo calls them. Their wording ("notifications for the website", sitemap links) points to the club's public website, which lives outside this repo. Unless the webmaster confirms otherwise, assume they are in use.
- **Token-authenticated:** the token request and fetch pages, the crew attendance write endpoint, and the Spotify endpoints. In the production copy they are dead: no API tokens exist, no `data.Extension` (registered application) exists, and the only token request dates from January 2022. Without an Extension, the token flow cannot hand out a token at all.

## Phases

1. **Small removals:** the workorder wizard views, `acct` (adapter moved to `accounts`), the Heroku files and the old event search. Investigate `api` and report back.
2. **Spotify, step 1, and the API's token half:** migrations dropping the tables (`spotify.0002`, `api.0008`, `data.0010`), and every reference removed. The `spotify` app stays installed, holding only its migrations.
3. **Spotify, step 2** (after production has applied `spotify.0002`): delete the `spotify` package and its `INSTALLED_APPS` entry.
4. **Third-party leftovers:** django-watson (registrations in `accounts`, `events` and `meetings`, its middleware, `site_tmpl/watson/`, the package) and `rest_framework.authtoken`. Both own tables, so this needs a plan for dropping them on production (for example `migrate watson zero` and `migrate authtoken zero` before the apps leave `INSTALLED_APPS`).

## Progress

- 2026-12-09: plan written. Phase 1 built: wizard views and `fuzzywuzzy` / `Levenshtein` removed, the `acct` adapter moved into `accounts` and `acct` deleted, `Procfile`, `app.json` and the old search removed. API investigation reported to the developer.
- 2026-12-09: Phase 2 built. The three migrations were applied, rolled back and applied again on a MariaDB 10.5 copy of production data. Full suite: 2,525 tests; the only failures are the 7 Windows-only ones (slack, pdfs, an accounts path test), which fail the same way on a clean checkout.
