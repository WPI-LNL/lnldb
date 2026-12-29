# Deploy: from `claudes-plan` to production

Branch: `claudes-plan`. Status: **not ready to deploy. The features are built, and what is left is below, in the order to do it (gone over against the code 2026-12-27).** `docs/develop/deploy.rst` has the commands for the server and for the day. This page has what has to be true first, and what comes after. Security steps are in `deploy-private.md`, which git ignores: ask the maintainer for it, and don't deploy without it.

## The goal
Everything on `claudes-plan` (the events overhaul, crew, terms, calendars, term meetings, finance and the rest) reaches production in one deploy, tested first on a server like production's, with a written list of what has to be done by hand on the day.

## Decisions (maintainer, 2026-12-16)
- **Four stages, in order.** Polish `claudes-plan` until it is stable; test it on a development server with the full stack; deploy to production (the database site and the club's static website together); then close issues and clean up.
- **The development server matches production**: RHEL 8, Apache httpd with Passenger, Python 3.12, MariaDB, with SSO, email and the static website. Moving to RHEL 9, a newer Python or WeasyPrint is out of scope until after the deploy (`docs/develop/deploy.rst` says how production runs).
- **The migrations are collapsed once before the deploy**, into a set that goes from what production runs (`master`) to the final `claudes-plan`. Built 2026-12-29 (`dev-data.md`, phase 3), waiting for review. From here the rule stands again that a committed migration is never edited.
- **Reference data comes out of migrations.** Seeds move to fixtures or a load command, so a migration only changes the schema (and moves rows production already has). Since 2026-12-25 the seeds stay where they are until the fixtures are designed (`maintainer-answers.md`): what they look like, how they are filled and how sensitive data is kept apart. Nobody has decided that, so ask. This replaces the part of `dev-data.md` that put groups and their permissions in migrations; that plan is rewritten when this starts.
- **Two sets of development data**: a sanitized one for any developer, and an unsanitized one for exec only. Dillan may have started on this; ask before planning it.
- **Statuses say Paid by the latest bill** (changed 2026-12-24, `maintainer-answers.md`; until then, when any bill was paid). Finance's own pages always went by the latest bill (`calendars.md`, Follow-ups).
- **No role-specific permissions.** Permissions go on the Officer group; there are no per-officer groups such as Treasurer.

## Where it stands (2026-12-27)
- `claudes-plan` has everything on `master` and over 600 commits more, with 293 new migrations.
- The last whole test run was on Windows and SQLite, 2026-12-28: 5,766 tests, with only the failures that machine always has. The whole suite last ran on MariaDB 10.5 on 2026-12-28, on a Mac, when the CI job for it was added: every test passes there now.
- CI runs by itself only for `master` and a pull request into it, to save Actions minutes (the maintainer, 2026-12-28). On any other branch someone presses *Run workflow*. Its first run on `claudes-plan` passed, 2026-12-28, all three jobs.
- Nothing has been tried on a server. The backup and restore were rehearsed on a laptop.
- Five deep reviews, two bug sweeps, a speed pass and a design review are done. Nearly every question they asked is answered. What is left is under *For the other developer* in `maintainer-answers.md`.
- The packages in the lock have the fixes for GitHub's alerts, which are about `master`, but for docutils, which only building the docs uses.

## 1. Finish the code
- [x] **Merge `cc-interest`** (crew chief calls and GBM slides). Merged 2026-12-27, and Phase 6 built on `claudes-plan` 2026-12-28. On 2026-12-27 it was 134 commits behind and conflicted in nine files. Merge `claudes-plan` into it first and often. Its migrations, `events` 0097 to 0105, use numbers `claudes-plan` has too, up to 0109. Nobody edits those that are committed: a merge migration joins the two lines, and the collapse tidies it.
- [x] **Check that it replaces the work done by hand:** the crew chief interest form in Qualtrics, and the weekly event slides. The maintainer says it does (2026-12-28).
- [x] **Calendar invites for crew come before the deploy.** Questions answered and all five phases built 2026-12-28 (`crew-invites.md`). Run `clear_old_call_times` on the day (its Phase 1).
- [x] **No more features** from 2026-12-28, when the maintainer put the freeze on, after the readability review. Until the deploy, `claudes-plan` takes fixes, clean-up and docs only.
- [x] **One review of what is new** since the fourth deep review and the design review: `cc-interest`, the analytics work of 2026-12-27 and the statements. The rest has been gone over. Use the `ui-pass` skill for the pages. The fifth deep review went over all three on 2026-12-27, and its questions wait for the maintainer (`deep-review-2026-12-27.md`). That leaves what was built 2026-12-28: `crew-posting`, `group-tabs`, `crew-invites` and the notifications clean-up. Their bug review is `f1f44104`; the UI pass and a permission check are under way. Done 2026-12-28: the UI pass and permission check are `c545c013`.
- [x] **Clean up what is left** (the maintainer's list, 2026-12-27): Done 2026-12-28 (`cd268631`), but the words of emails and Slack, which step 5 goes over with the officers.
  - [x] Notifications: how the settings work across the site, done 2026-12-28 (2a8a35c2). The words in emails and Slack are still to go over.
  - [x] The wording on *Open positions*, now the *Crew wanted* tab.
  - [x] Onboarding.
  - ~~Workorder PDFs~~: removed on 2026-12-27.
- [x] **Test events that belong together:** programs, groups and an event's occurrences. Tests added in `ccfbdedf`, and the maintainer tried them on the site (2026-12-28).
- [x] **A last look at the pages and the permissions,** only for what is new since the last ones. Done 2026-12-28: a mechanical sweep opened 846 pages on a copy with no server error, and the UI pass checked the permissions of what was new.
- [ ] **Dillan looks over** *Profit and loss* and *Balance sheet* (`analytics-before-snipe.md`), the two statements added 2026-12-27 (the maintainer, 2026-12-28). The rest of finance was built by the former Treasurer and the Treasurer has used it for months. Services at $0 on the FY27 list are meant to be free (the maintainer, 2026-12-28).
- [ ] **Review the plans under *Waiting for review*** in `README.md`, or say they are done.
- [ ] **Answer what holds the deploy up** under *For the other developer* in `maintainer-answers.md`: development data (9). CI on MariaDB (5) is set up. Slack's upload method (3) is settled: the unused upload code was removed. The others can wait.
- [x] **Open these in a browser** (`maintainer-answers.md`): multi-bill charges, *Keys* and *Radio checkout*, *Billing*, and the meeting form. The maintainer did, 2026-12-28: they look fine.

## 2. Run the checks that have never run
- [ ] **CI on this branch:** the maintainer asks for the pull request into `master` when ready, after the migrations are collapsed (2026-12-28). Until then CI runs on `claudes-plan` only when pressed.
- [x] **CI on MariaDB 10.5** (decided 2026-12-17), beside SQLite, in `.github/workflows/django-ci.yml`. Set up 2026-12-28: a job of its own on Python 3.12, for `master` like the SQLite one. The 31 tests that failed only on MySQL were fixed first, and one of them was a real difference: the API answered a too-big event id with nothing on MySQL, not a 400. Its first run on GitHub, on `claudes-plan` by hand, passed 2026-12-28.
- [x] **Look at two bills drawn by the real WeasyPrint:** one that is SGA-funded, and one from 2025 with a discount. Drawn on a Mac with WeasyPrint 52.5 from a copy of the database and looked over by the maintainer 2026-12-28: the rows, totals, font and page break are right.

## 3. Settle the data and the migrations
After the code has stopped changing, in this order.
- [x] **Reference data out of migrations, and the fixtures** (2026-12-29): each app's `reference.json` and `load_reference`, `devdata` for invented records, and the exec copy from `tools/devdata/exec_copy.py` (`dev-data.md`).
- [x] **Collapse the migrations** (2026-12-29): a tables, a rows and a drops migration per app, checked against the baseline of production's dump and merged into `claudes-plan` (`dev-data.md`, phase 3). From here a committed migration is never edited again.
- [ ] **Take a new copy of production** for the rehearsals once the code is done (the maintainer, 2026-12-28). The one on hand is from 2026-12-28.
- [ ] **Rehearse the finance books import** on the server (done on a Mac, 2026-12-29: 2,394 rows on the exec copy, `dev-data.md`) on a MariaDB copy of production that has been migrated (`finance-books-transfer.md`, "The move"). The books are on the Treasurer's laptop, which runs an old commit. Production's bills stay, so the import leaves the file's billing out (decided 2026-12-17; the `--take-billing` option was deleted 2026-12-28). The move itself is after the deploy.

## 4. Rehearse on a server like production
Rehearsed on the development VM on 2026-12-29 (`dev-data.md`, phase 6), but for the way back. `docs/develop/deploy.rst`, "The first release", now gives every step with what that run gave, and "Rehearsing on the VM" how the VM was set up.
- [x] Set the server up like production: SSO, email, cron, the static website and private files. (2026-12-29: the VM moved from MySQL 8 to MariaDB 10.5.29, its database made `latin1` as production's.)
- [x] Do the whole of "The first release of finance and the events overhaul" in `docs/develop/deploy.rst` on it, from a copy of production, and time it. Correct the page as you go. (2026-12-29: about 15 minutes of commands. It found production's `latin1` database, empty stylesheets from `collectstatic`, `private_files` failing from the command line, the backup's `umask` hiding the new static folders from Apache, and uploads no row points at; all fixed or written in.)
- [ ] Put the backup back once, on the server, so the way back is known to work there. "Undoing the first release" in `deploy.rst` has the steps, the private files' way back included; the VM is left as the release left it, with its backup, for this.
- [x] Do every check under "Checks after a release" in `docs/develop/deploy.rst`. (2026-12-29, but the meeting notice and Slack message, since the VM sends neither, and the API's ETag.)
- [ ] Check that production's `http` site doesn't serve the app while the `https` one is closed: on the VM it answered 403.
- [ ] Record the web server's upload size limit in `docs/develop/deploy.rst`: the books import page should say it (`finance-books-transfer.md`, Phase 2).
- [ ] **Test the WPI IDs from Entra** (decided 2026-12-19; `docs/reference/accounts.rst`, "WPI IDs"):
  1. The Graph app may read `employeeId`: find a person who has no account yet in a people picker (an attendance or client picker). The account it makes should have their WPI ID. Blank means the app lacks `User.Read.All`, so ask ITS.
  2. A first login fills it: have someone with no account on the dev server log in through Microsoft (or delete a test account of your own in the admin first), and check their new account has their WPI ID. Only a new account is looked up; later logins never ask the directory.
  3. A lookup that fails doesn't stop a login: set `GRAPH_API_SECRET` to something wrong, restart, and have someone with no account log in. The login works, the ID stays blank and the error is in the log. Put the secret back.
  4. The import (on the VM, 2026-12-29: 1,212 filled, 42 doubtful, 2,599 not in the directory, saved): run `python manage.py import_wpi_ids` on the server and read what it lists: the matches (username and directory address), the doubtful ones and why, the IDs already on another account, and the accounts whose username is only a directory nickname (a sign the people pickers made second accounts). Fix what needs fixing by hand, then run it with `--save` and check a few profiles. Use `--replace` only if the IDs that differ look like junk.
  5. A card swipe at check-in finds someone whose ID came from the import.
- [ ] Go through the site as an officer, a crew chief, a member and a client.

## 5. Settle with people
- [ ] **Mark the films for `projection_cleanup`** before the day: its list from the VM (195 events, `~/events-to-mark.csv` there), an `x` in the move column of each real film (`deploy.rst`, first release, before the day, 5).
- [ ] **Find the private file for `load_analytics_choices`**: it is on the machine the analytics work was done on, not the maintainer's Mac.
None of this needs code first, so it can start now.
- [ ] **Review and update the words of every email** with the officers they belong to, using the preview under People, *Emails* (`emails.md`, Follow-ups; decided 2026-12-17 to settle before the deploy). Phase 1 changed the look, not the words. The letters' words (`emails/letters.py`) can also be changed by their officers on the site after the deploy; any other email's new words go into its template, so they ship with the release.
- [ ] **Which visibility each event kind and subtype should have** (`calendar-feed.md`, question 3): ask the officers. The feed itself was decided and built 2026-12-18 (one `feed.ics` as on production, members' events); it follows whatever visibility is set.
- [ ] **Review that members' events belong on the calendar feed** (`calendar-feed.md`, C2, added 2026-12-18): `feed.ics` has no sign-in, so anyone with the address can read the events marked for members, as on production. Decide with the officers that this is fine, or keep the feed to Public events.
- [ ] **Check what each group may do, on the dev server** (bug sweep 2, decided 2026-12-18): list every group in the admin with its permissions and members, and compare with what each should hold. The membership groups and Officer are the base; each role group (AVP, AHP, ATD and the like) should hold less than Officer, and a group left from testing goes. The profile page lets anyone who changes memberships tick any group, so a group that holds too much is one tick away.
- [ ] **Say who types in the yearly spending targets** (`analytics-before-snipe.md`).
- [ ] **Say who holds each officer position** that is told about temp ID requests, in the admin. On the copy nobody does, and then nobody hears of a request.
- [ ] **Tell people what will change.** `whats-new.md` has everything in short. The *Before merging* lists in `deep-review-2026-12-21-2.md` (6), `deep-review-2026-12-24.md` (5) and `deep-review-2026-12-24-2.md` (6) say what they will notice.

## 6. The week before
- [ ] **Save the onboarding screens written in production's admin** (added 2026-12-21): migration `pages.0007_remove_pages` drops them and their records when this branch is deployed (`dead-code-cleanup.md`, Phase 6). Copy any screen's words worth keeping to the wiki, or into the onboarding wizard (`accounts/onboarding.py`), before the deploy.
- [ ] **Compare the server's `lnldb/settings.py` with the one in the repository** (2026-12-26). Since the collapse, *Club details* comes from `data/reference.json` with the repository's addresses, and the server's settings no longer reach it. If anyone has changed one on the server (`EMAIL_TARGET_T` and the like), type it into *Club details* in the admin after the load. Nobody is sure whether any was changed. If that file sets `CACHES`, add the `tries` and `slides` caches from the repository's to it.
- [ ] **The static website:** its `claudes-plan` branch is ready to merge, and it has the pages the old addresses and the letters lead to (`docs/develop/deploy.rst`, "Before the day"), `/pricing/` first. It goes live with the deploy.
- [ ] **On the server:** `SENTRY_DSN` and `SLACK_SIGNING_SECRET` are in `.env`, `SECRET_KEY` is one the site will start with ("Settings a server must have"), and the account cron runs as can write to `runtime/` or `JOBS_LOCK_DIR` is set.
- [ ] **Fix Sentry** (2026-12-28): it hasn't reported anything for a while. Find out why (the project, its key, `SENTRY_DSN`), and decide what a report may carry before turning it back on.
- [ ] The security steps in `deploy-private.md`, which git ignores: the maintainer and the other developer each have a copy.
- [ ] Pick a quiet day and tell people. Migrating alone took four to seven minutes on a laptop, and the site is closed for it.

## 7. The day
Follow "The first release of finance and the events overhaul" in `docs/develop/deploy.rst`, then "Checks after a release". They have the backup, the private files, the commands to run once (`load_terms`, `import_wpi_ids`, `close_finished_events`, `clear_old_call_times`, `projection_cleanup` and `load_analytics_choices`), and the scheduled jobs' line, last. Besides those:
- [ ] Merge `claudes-plan` into `master`.
- [ ] After the migrations, run `python manage.py buildwatson meetings.Meeting` once.
- [ ] In the admin, look at what the migrations filled in by name, and pick what they didn't find: *Group roles* and *Membership settings* (from `accounts/reference.json`), the *Purpose* of each category (`events` 0022) and PIT level (`projection` 0009), and the positions on *Home sections* (from `data/reference.json`).
- [ ] Compare finance's report totals with the rehearsal's.
- [ ] `projection_cleanup` moves only the events a person marks as movies. Some, such as a movie on the quad, are Events on purpose (`projection-by-kind.md`).

## 8. After the deploy
- [ ] **Ask the Treasurer about the old unpaid bills** (rehearsal, 2026-12-29): `close_finished_events` leaves open the event bills from 2019 to 2022 with nothing received against them, so they stay on the Billing page as reviewed. Were they paid outside the books, or never? Close or write off each.
- [ ] **The 29 rows whose files production lost** (18 event files, 10 meeting files from 2023, a `test.txt`; `private_files check` lists them): delete the rows, or leave them pointing at nothing.
- [ ] **The uploads no row points at**, moved to `/home/lnl/orphaned_uploads` on the day: keep or delete.
- [ ] **Delete the copies of production on the VM** once the rehearsals are over: `/var/lib/mysql-8.0-aside`, the dumps and `before-release.sql`, and `~/orphaned_uploads`.
- [ ] **Move the finance books in** from the Treasurer's laptop, as rehearsed.
- [ ] **Set the card reminder** (bug sweep 2, decided 2026-12-18): *Remind about cards after (days)* in Temp ID settings starts blank, which means never, so nobody is reminded to bring a physical temp card back until it is set. Set it when the cards are entered.
- [x] **The training types' placeholder descriptions and the leftover `test` group** go with `clean_production` on the day (`dev-data.md`, phase 5).
- [ ] **Merge the rooms and extras that share a name** in the admin, which `clean_production` lists at its end: two rooms *Alden Memorial Hall* and two *Rental* in the building named *None*, two *SL 305* in Salisbury Labs (one for events, one for meetings) and two *Truss-mounted Projector* extras (one hidden). Merging moves the events and meetings of one row onto the other (decided 2026-12-29: by hand, not by the command).
- [ ] **Set up analytics** (`event-analytics.md`, built 2026-12-24), while sorting the clients:
  1. `load_terms` and `load_analytics_choices` ran on the day.
  2. Put the club's own client in the category *LNL itself*, on its page. It is in the student organization one, from its fund. No migration does it: the maintainer chose to do it by hand (2026-12-26).
  3. Delete the private file `load_analytics_choices` read from the server.
  4. Give the test, joke and worksheet events named in the private addendum a kind that doesn't count.
  5. In the admin, *Analytics*: what buying each equipment type would cost, for *Buy or rent*, and any milestones.
  6. *Analytics*, *Money*, *What charges were for*, and *Reports*, *To check*.
- [ ] **Fix one seeded word in the admin** (bug sweep 2, decided 2026-12-18): the Software spend category's description still reads "Licences"; change it to "Licenses". The seed itself is put right when the hardcoded seeds come out of the migrations.
- [ ] Close the GitHub issues the work fixed (the list is in `ui-overhaul-2.md`, with #968 and #805 added 2026-12-16; check #1033 on production first). #808 stays open.
- [ ] **Email through a WPI Exchange SMTP relay** (#1046, decided 2026-12-16; after the deploy so it holds nothing up). Microsoft is retiring the username and password login production sends with (`smtp.office365.com`). Ask ITS's IAM team for an Exchange SMTP relay for the server's static IP; LNLDB then needs no code change, only `EMAIL_URL` pointed at the relay (`lnldb/settings.py` already reads it). Snipe and Vaultwarden on the same server use the same login and can move to the relay too. Record the setting in `docs/develop/deploy.rst`.
- [ ] Dead code, third-party leftovers (`dead-code-cleanup.md`, Phase 4, decided 2026-12-16 for after the deploy): django-watson and `rest_framework.authtoken`, with `migrate watson zero` and `migrate authtoken zero` on production before the apps leave `INSTALLED_APPS`.
- [ ] **Sort the clients** (decided 2026-12-16: on production, by hand, only archiving and recategorizing; no merging). In the admin's client list (*Clients* > *Clients*), filter by category or archived, set each row's category from its drop-down and press *Save* once for the page, and archive with the *Archive* action on the ticked rows.
- [ ] **Empty the clients' phone numbers that are only "("** (dozens on the local copy, left by an old input mask; decided 2026-12-17), while sorting them.
- [ ] **Delete the mailing list at the wrong address, `lnlnews@wpi.edu`** ("LNL News", decided 2026-12-17). Old code made it as the crew list's default, with no dash; the real list is LNL General Body, `lnl-news@wpi.edu`. Notices sent to it keep it from being deleted, so in `python manage.py shell` first move them to the real list: `real = TargetEmailList.objects.get(email='lnl-news@wpi.edu')`, then `MeetingAnnounce.objects.filter(email_to__email='lnlnews@wpi.edu').update(email_to=real)` and the same for `CCNoticeSend`, then `TargetEmailList.objects.filter(email='lnlnews@wpi.edu').delete()` (all from `meetings.models`). Check in the admin's mailing lists that LNL General Body is the one ticked *Default* (`emails.md`, E21).
- [ ] Give the AHP group the film showing permissions (`view_filmshowing`, `add_filmshowing`, `change_filmshowing`, `delete_filmshowing`) in the admin (`films.md`, F11 and F30). `view_filmshowing` is the one that opens the tab and a film showing's page; without it every save ends on a refusal.
- [ ] Remove the books transfer (`finance-books-transfer.md`, "a one-time move, then removed"): its code, pages, command, tests, docs, and `BooksTransfer` by a new migration.
- [ ] Delete the files left in the media folders that no row points at, left behind by older code: `private_files orphans` lists them; look through the list, then delete.
- [ ] Change the two purple quick link tiles on Home (Exec SharePoint and Slack) to another color in the admin (*Home and the website* > *Quick links*): purple is Projection's alone (`bug-sweep-2.md`, question 17, decided 2026-12-18; no code change).
- [ ] Set the Rental kind's default location to *[NOT LISTED]* in the admin (*Events* > *Event kinds*, *Default location*), so a rental's form starts with a location (decided 2026-12-17; no code change). Pick it by name: its number differs between databases.
- [ ] Delete the old remote branches and close the stale pull requests (Dependabot, pyup, the old feature branches), and deal with the Dependabot alerts.
- [ ] Dead code: delete the empty `spotify` and `pages` apps once production has migrated (`dead-code-cleanup.md`, phases 3 and 7).
- [ ] Settle where branches come from after the deploy. It isn't decided.
- [ ] Delete the commands that ran once and their tests: `close_finished_events` (`events-overhaul.md`, M12), `clear_old_call_times` (`crew-invites.md`, Phase 1), `projection_cleanup` and `clean_production` (`dev-data.md`, phase 5).

## Long-term projects, after the deploy
Slack integration (including the old TODO to add new active members to the active channel, `accounts/views.py`), Snipe-IT integration, prices, wear and depreciation worked out from the gear in it (`pricing.md`, which lists everything that waits), SharePoint integration, the event intake forms, quoting on the web, moving to PostgreSQL, moving to RHEL 9 with a newer Python and WeasyPrint (and the rest of the PDFs onto WeasyPrint), LNLDB as the sign-in for Snipe-IT, the wiki and Vaultwarden, email alias management, an MCP server for LNLDB, and TF tickets. Event series (`event-series.md`) stays parked.

## Progress
- 2026-12-16: written from the maintainer's road map.
- 2026-12-16: fixed from the review of open items: the carrier's help text and two finance help texts with ` -- ` (`accounts.0020`, `finance.0015`, words only, no SQL either way); the flaky `test_the_confirmation_reports_what_will_be_skipped` (the stale-upload purge tests purged the shared store as if hours had passed, taking other tests' uploads; they now have a store of their own; 0 failures in 6 parallel runs); the Slack TODO in `accounts/views.py` points here. The multi-bill's *Rental* charge is *Sub-rental*, with its fee box, check and help (`finance.0015`, words only). The list of matches under a picker is drawn like the site's other menus, and its names, dark gray in dark mode before, read in both.
- 2026-12-17: Stage 1 as first planned was done: the review of built work, the permission pass, the bug sweep, the emails and every migration of the time (137) on MariaDB. What it found is in git history and `bug-sweep.md`.
- 2026-12-27: gone over against the code and written again as one list in order. The steps for the day are only in `docs/develop/deploy.rst` now, where some had been in both and at different times.
- 2026-12-27: matched to the maintainer's to-do list: the cleanup that was in no plan is under 1, and `whats-new.md` lists what the branch has.
- 2026-12-28: brought up to date: `cc-interest` merged, crew invites built, notifications settings done, and the other developer's workorder branch noted.
