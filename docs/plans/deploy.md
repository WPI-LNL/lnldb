# Deploy: from `claudes-plan` to production

Branch: `claudes-plan`. Status: **the road map, written 2026-12-16. Stage 1 is done: built work is reviewed (Films, the emails' new look and the bug sweep on 2026-12-17), the first permission pass is done, the past terms are loaded, and every migration since `master` runs on MariaDB. The books move's question is settled (2026-12-17: production keeps its bills, `finance-books-transfer.md`).** Each item that grows into real work gets its own plan and is linked from here.

## The goal
Everything on `claudes-plan` (the events overhaul, crew, terms, calendars, term meetings, finance and the rest) reaches production in one deploy, tested first on a server like production's, with a written list of what has to be done by hand on the day.

## Decisions (maintainer, 2026-12-16)
- **Four stages, in order.** Polish `claudes-plan` until it is stable; test it on a development server with the full stack; deploy to production (the database site and the club's static website together); then close issues and clean up.
- **The development server matches production**: RHEL 8, Apache httpd with Passenger, Python 3.12, MariaDB, with SSO, email and the static website. Moving to RHEL 9, a newer Python or WeasyPrint is out of scope until after the deploy (`docs/develop/deploy.rst` says how production runs).
- **The migrations are collapsed before the deploy**, into a set that goes from what production runs (`master`) to the final `claudes-plan`. Not yet: the code has to settle first. Until then the rule stands that a committed migration is never edited.
- **Reference data comes out of migrations.** Seeds move to fixtures or a load command, so a migration only changes the schema (and moves rows production already has). This replaces the part of `dev-data.md` that put groups and their permissions in migrations; that plan is rewritten when this starts.
- **Two sets of development data**: a sanitized one for any developer, and an unsanitized one for exec only. Dillan may have started on this; ask before planning it.
- **Statuses say Paid by the latest bill** (changed 2026-12-24, `maintainer-answers.md`; until then, when any bill was paid). Finance's own pages always went by the latest bill (`calendars.md`, Follow-ups).
- **No role-specific permissions.** Permissions go on the Officer group; there are no per-officer groups such as Treasurer.

## Stage 1: stable and polished (done 2026-12-17)
- Review what is built and waiting (`docs/plans/README.md`): done 2026-12-16 for projection-by-kind Phase 1, term meetings, terms, calendars, events-overhaul Phases 1 and 2, crew, shared pieces and documentation; the books transfer's billing question settled 2026-12-17 (production keeps its bills).
- An audit for permission problems and bugs across the site. Permissions, first pass done 2026-12-16 (3da99f58): every non-admin URL opened by GET and an empty POST as five kinds of people; the four gaps it found are fixed. Kept open on purpose (maintainer): the authorization list. The client picker takes `events.view_org` since 2026-12-25. Forms sent with real data, done 2026-12-17: the event form posted with every field changed, as a requester, a submitter, a client's member and owner, and a crew chief. Only the payer, *billed in bulk*, and the owner's requester and clients got through; they are officers' now (site-wide `edit_event_fund` and `adjust_event_owner`). Left as is: an autocomplete field sent a malformed value by hand errors instead of showing the form again. The bug sweep ran on 2026-12-16 and 17 with the prompt in `bug-sweep-prompt.md`; its fixes, and the answers to its questions, are in `bug-sweep.md`, reviewed 2026-12-17.
- Small leftovers: none left from the 2026-12-16 review (the help texts, the flaky import test and the autocomplete's dropdown were fixed).
- The meeting types menu and meetings on the public calendar (`calendars.md`, Phase 10, built 2026-12-16).
- The email refresh (`emails.md`): the new look, notices sent at a set time, and the letters officers edit on the site. All built and reviewed 2026-12-17, and all go out with the deploy.
- Every migration since `master` (137) checked on MariaDB 10.5 on 2026-12-17: an empty database goes forward, back and forward again. Rolling back `api.0008` recreates the removed token table with one extra check on `code` (Django 5.2 adds it), which is harmless. Rolling the whole branch back on real rows stops at finance's squashed 0004 (a removed `ProjectTag.code` can't come back as not null); a failed deploy restores the backup instead. Seven old migrations mix tables and rows, which the collapse before the deploy settles. Not yet run on a copy of production.

## Stage 2: on the development server
- Set the server up like production: SSO, email, cron, the static website, private files.
- Record the web server's upload size limit in `docs/develop/deploy.rst`: the books import page should say it (`finance-books-transfer.md`, Phase 2).
- **Test the WPI IDs from Entra** (decided 2026-12-19; `docs/reference/accounts.rst`, "WPI IDs"):
  1. The Graph app may read `employeeId`: find a person who has no account yet in a people picker (an attendance or client picker). The account it makes should have their WPI ID. Blank means the app lacks `User.Read.All`, so ask ITS.
  2. A first login fills it: have someone with no account on the dev server log in through Microsoft (or delete a test account of your own in the admin first), and check their new account has their WPI ID. Only a new account is looked up; later logins never ask the directory.
  3. A lookup that fails doesn't stop a login: set `GRAPH_API_SECRET` to something wrong, restart, and have someone with no account log in. The login works, the ID stays blank and the error is in the log. Put the secret back.
  4. The import: run `python manage.py import_wpi_ids` on the server and read what it lists: the matches (username and directory address), the doubtful ones and why, the IDs already on another account, and the accounts whose username is only a directory nickname (a sign the people pickers made second accounts). Fix what needs fixing by hand, then run it with `--save` and check a few profiles. Use `--replace` only if the IDs that differ look like junk.
  5. A card swipe at check-in finds someone whose ID came from the import.
- Test everything there. Out of this comes the list of what is edited or checked by hand on the day of the deploy (below).

## Before the deploy
These need working out; each may become a plan of its own.
- **Collapse the migrations** (see Decisions).
- **Reference data out of migrations, and the fixtures**: the sanitized and exec sets (see Decisions).
- **The past terms**: in `events/data/` since 2026-12-16 (A16 to E2-28, and 2027 to 2028's academic days), loaded by `manage.py load_terms`; run it on the dev server and on production. The first piece of reference data outside the migrations.
- **Event files move to the private folder**: `private_files copy`, `check` and `delete-public` (`docs/develop/deploy.rst`).
- **The cron job for the scheduled jobs** (`docs/develop/deploy.rst`).
- **The static website**: its `claudes-plan` branch merged.
- **Review and update the words of every email** with the officers they belong to, using the preview under People, *Emails* (`emails.md`, Follow-ups; decided 2026-12-17 to settle before the deploy). Phase 1 changed the look, not the words. The letters' words (`emails/letters.py`) can also be changed by their officers on the site after the deploy; any other email's new words go into its template, so they ship with the release.
- **The finance books come off the Treasurer's laptop**, which runs an old commit of `claudes-plan` and holds the club's ledger and Workday exports, one time, after the deploy (`finance-books-transfer.md`, "The move"). Decided 2026-12-17 with the Treasurer and Dillan: production's bills are the right ones and stay, so the import runs without `--take-billing`. Left before the deploy: the rehearsal on a MariaDB copy of production.
- **CI on MariaDB 10.5** (decided 2026-12-17): run the test suite on what production runs, beside SQLite. `.github/workflows/django-ci.yml` has the other checks.
- **The projection cleanup command**: written 2026-12-17 (`manage.py projection_cleanup`, `projection-by-kind.md`). It lists the events that aren't films but book a projection service, and moves only the ones the Head Projectionist marks. Run on production after the deploy (below).
- **Review that members' events belong on the calendar feed** (`calendar-feed.md`, C2, added 2026-12-18): `feed.ics` has no sign-in, so anyone with the address can read the events marked for members, as on production. Decide with the officers that this is fine, or keep the feed to Public events.
- **Which visibility each event kind and subtype should have** (`calendar-feed.md`, question 3): ask the officers. The feed itself was decided and built 2026-12-18 (one `feed.ics` as on production, members' events); it follows whatever visibility is set.
- **Check what each group may do, on the dev server** (bug sweep 2, decided 2026-12-18): list every group in the admin with its permissions and members, and compare with what each should hold. The membership groups and Officer are the base; each role group (AVP, AHP, ATD and the like) should hold less than Officer, and a group left from testing goes. The profile page lets anyone who changes memberships tick any group, so a group that holds too much is one tick away.
- **Save the onboarding screens written in production's admin** (added 2026-12-21): migration `pages.0009` drops them and their records when this branch is deployed (`dead-code-cleanup.md`, Phase 6). Copy any screen's words worth keeping to the wiki, or into the onboarding wizard (`accounts/onboarding.py`), before the deploy.
- **Compare the server's `lnldb/settings.py` with the one in the repository** (2026-12-26). Migration `data/0032` copies the club's addresses from it into *Club details*. If anyone has changed one on the server (`EMAIL_TARGET_T` and the like), keep that file's addresses in place until the migration has run, then check *Club details* in the admin. Nobody is sure whether any was changed.
- More, still to be listed.

## The day of the deploy (checked by hand)
Filled in during Stage 2. From the Django upgrade plan: log in and out through Microsoft, add a user by directory lookup, send a meeting notice, post to Slack's testing channel, upload and open an attachment, and compare finance's report totals before and after.

## After the deploy
- **Import the WPI IDs once** (decided 2026-12-19, from the directory 2026-12-20): on the server, `python manage.py import_wpi_ids`, read what it lists, then again with `--save` (as tested on the dev server, Stage 2). New accounts get theirs at their first login.
- **Set the card reminder** (bug sweep 2, decided 2026-12-18): *Remind about cards after (days)* in Temp ID settings starts blank, which means never, so nobody is reminded to bring a physical temp card back until it is set. Set it when the cards are entered.
- **Delete the leftover `test` group** in the admin, *Groups*, if production has one (bug sweep 2, decided 2026-12-18). Nobody should be in it.
- **Set up analytics** (`event-analytics.md`, built 2026-12-24), while sorting the clients:
  1. `manage.py load_terms`, if the past terms aren't in.
  2. Put the club's own client in the category *LNL itself*, on its page. It is in the student organization one, from its fund. No migration does it: the maintainer chose to do it by hand (2026-12-26).
  3. `manage.py load_analytics_choices <file> --dry-run`, then without it: the private file with clients' types and two charge rules. Delete the file from the server afterward.
  4. Give the test, joke and worksheet events named in the private addendum a kind that doesn't count.
  5. In the admin, *Analytics*: what buying each equipment type would cost, for *Buy or rent*, and any milestones.
  6. *Analytics*, *Money*, *What charges were for*, and *Reports*, *To check*.
- **Fix one seeded word in the admin** (bug sweep 2, decided 2026-12-18): the Software spend category's description still reads "Licences"; change it to "Licenses". The seed itself is put right when the hardcoded seeds come out of the migrations.
- Close the GitHub issues the work fixed (the list is in `ui-overhaul-2.md`, with #968 and #805 added 2026-12-16; check #1033 on production first). #808 stays open.
- **Email through a WPI Exchange SMTP relay** (#1046, decided 2026-12-16; after the deploy so it holds nothing up). Microsoft is retiring the username and password login production sends with (`smtp.office365.com`). Ask ITS's IAM team for an Exchange SMTP relay for the server's static IP; LNLDB then needs no code change, only `EMAIL_URL` pointed at the relay (`lnldb/settings.py` already reads it). Snipe and Vaultwarden on the same server use the same login and can move to the relay too. Record the setting in `docs/develop/deploy.rst`.
- Dead code, third-party leftovers (`dead-code-cleanup.md`, Phase 4, decided 2026-12-16 for after the deploy): django-watson and `rest_framework.authtoken`, with `migrate watson zero` and `migrate authtoken zero` on production before the apps leave `INSTALLED_APPS`.
- **Sort the clients** (decided 2026-12-16: on production, by hand, only archiving and recategorizing; no merging). In the admin's client list (*Events* > *Clients*), filter by category or archived, set each row's category from its drop-down and press *Save* once for the page, and archive with the *Archive* action on the ticked rows.
- **Empty the clients' phone numbers that are only "("** (dozens on the local copy, left by an old input mask; decided 2026-12-17), while sorting them.
- **Delete the mailing list at the wrong address, `lnlnews@wpi.edu`** ("LNL News", decided 2026-12-17). Old code made it as the crew list's default, with no dash; the real list is LNL General Body, `lnl-news@wpi.edu`. Notices sent to it keep it from being deleted, so in `python manage.py shell` first move them to the real list: `real = TargetEmailList.objects.get(email='lnl-news@wpi.edu')`, then `MeetingAnnounce.objects.filter(email_to__email='lnlnews@wpi.edu').update(email_to=real)` and the same for `CCNoticeSend`, then `TargetEmailList.objects.filter(email='lnlnews@wpi.edu').delete()` (all from `meetings.models`). Check in the admin's mailing lists that LNL General Body is the one ticked *Default* (`emails.md`, E21).
- **Run `close_finished_events --dry-run`, then without it** (`events-overhaul.md`, M12), and then delete the command and its test.
- Take `CCC_PASS` out of the server's `.env`: nothing reads it any more.
- Give the AHP group the film showing permissions (`view_filmshowing`, `add_filmshowing`, `change_filmshowing`, `delete_filmshowing`) in the admin (`films.md`, F11 and F30). `view_filmshowing` is the one that opens the tab and a film showing's page; without it every save ends on a refusal.
- Remove the books transfer (`finance-books-transfer.md`, "a one-time move, then removed"): its code, pages, command, tests, docs, and `BooksTransfer` by a new migration.
- Delete the files left in the media folders that no row points at, left behind by older code: `private_files orphans` lists them; look through the list, then delete.
- Move the events that book a projection service to the Film kind with `manage.py projection_cleanup list`, then `move` (the command's docstring says how), then delete the command and its test, only the ones a person marks as movies: some, such as a movie on the quad, are Events on purpose and stay Events (`projection-by-kind.md`, After the deploy). Until then they show as Event Production.
- Change the two purple quick link tiles on Home (Exec SharePoint and Slack) to another color in the admin (*Data* > *Quick links*): purple is Projection's alone (`bug-sweep-2.md`, question 17, decided 2026-12-18; no code change).
- Set the Rental kind's default location to *[NOT LISTED]* in the admin (*Events* > *Event kinds*, *Default location*), so a rental's form starts with a location (decided 2026-12-17; no code change). Pick it by name: its number differs between databases.
- Delete the old remote branches and close the stale pull requests (Dependabot, pyup, the old feature branches), and deal with the Dependabot alerts.
- Dead code: delete the empty `spotify` and `pages` apps once production has migrated (`dead-code-cleanup.md`, phases 3 and 7).
- Merge into `master` (the repository's main branch), and settle where branches come from (`CLAUDE.md` names `dev`, which GitHub does not have).

## Long-term projects, after the deploy
Slack integration (including the old TODO to add new active members to the active channel, `accounts/views.py`), Snipe-IT integration, prices, wear and depreciation worked out from the gear in it (`pricing.md`, which lists everything that waits), SharePoint integration, the event intake forms, quoting on the web, moving to PostgreSQL, and moving to RHEL 9 with a newer Python and WeasyPrint. Event series (`event-series.md`) stays parked.

## Progress
- 2026-12-16: written from the maintainer's road map.
- 2026-12-16: fixed from the review of open items: the carrier's help text and two finance help texts with ` -- ` (`accounts.0020`, `finance.0015`, words only, no SQL either way); the flaky `test_the_confirmation_reports_what_will_be_skipped` (the stale-upload purge tests purged the shared store as if hours had passed, taking other tests' uploads; they now have a store of their own; 0 failures in 6 parallel runs); the Slack TODO in `accounts/views.py` points here. The multi-bill's *Rental* charge is *Sub-rental*, with its fee box, check and help (`finance.0015`, words only). The list of matches under a picker is drawn like the site's other menus, and its names, dark gray in dark mode before, read in both.
