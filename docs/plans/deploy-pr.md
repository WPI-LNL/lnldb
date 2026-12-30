# Draft: the pull request from `claudes-plan` into `master`

Not opened yet: opening it, even as a draft, emails the repository's watchers. Open it when `deploy.md` says the branch is ready (stage 2, "CI on this branch"). Bring the numbers up to date first: `git rev-list --count origin/master..origin/claudes-plan`, `git diff --shortstat origin/master origin/claudes-plan`, and the test count of the last whole run.

---

**Title:** The events overhaul, finance, analytics and the new site, from `claudes-plan` into production

## What this is

Everything built on `claudes-plan` since August 2026, in one deploy: a new site on Bootstrap 5 with dark mode, the events overhaul (kinds, one status, programs and groups, crew, check-in), the Treasurer's books (the `finance` app), `analytics`, card access and temp IDs, radios and the lockbox, term meetings, crew chief calls, GBM slides, calendar invites for crew, and Django 5.2 with every package brought up to date.

756 commits, 1,675 files. Most of the line count is tests, docs and the migrations collapsed into a few for each app.

`docs/plans/whats-new.md` lists everything it adds, changes and removes, in short, area by area. That page is the summary of this pull request; it is not repeated here.

## How to review it

Nobody can read a diff this size line by line, and it doesn't need to be. Each part was built from a plan in `docs/plans/`, one phase at a time, and reviewed when it was built (`docs/plans/README.md`, under Done). Since then it has had five whole-code reviews, two bug and security sweeps, a speed pass, a design review and a readability review.

What is worth a reviewer's time:

1. **Try it.** `README.md`, "Set it up": `migrate` and `devdata` give a database with an account for each role. Go through the site as an officer, a crew chief, a member and a client.
2. **The migrations.** 28 to apply after `master`, collapsed from nearly 300 (`docs/plans/dev-data.md`, phase 3): a tables, a rows and a drops migration per app. They were checked against a dump of production: forward, backward, and on MariaDB 10.5.
3. **The deploy.** `docs/develop/deploy.rst`, "The first release of finance and the events overhaul": every step, with what the rehearsal on a server like production printed.
4. **One area you know,** from its page in `docs/reference/` and the plan behind it.

## What was tested

- The whole suite, about 5,800 tests, on SQLite (Python 3.12 and 3.14) and on MariaDB 10.5, in CI and on a Mac.
- The release rehearsed on 2026-12-29 on a VM set up like production (RHEL 8 family, Apache with Passenger, Python 3.12, MariaDB 10.5.29), from a copy of production: about 15 minutes of commands, then the checks by hand (Microsoft sign-in, PDFs on the server's Pango, WPI IDs from the directory, private uploads, the admin and history, `/crew`, the calendar feed) and the finance books import.
- PDFs drawn by the real WeasyPrint and looked over.
- Every menu page opened on a copy of the database with no server error.

## What changes for people

- **Members:** a new look and menus; Home shows their own work; Preferences in one table; crew chief calls and *Crew wanted*; calendar invites for their crew calls.
- **Officers:** finance and analytics are new; card access, temp IDs, keys and radios move onto the site; meeting notices can be scheduled; letters and lists are edited in the admin, not in code.
- **Clients:** the workorder wizard is gone, until a client request form comes back after the deploy.

## Removed

Spotify song requests, the custom pages and onboarding screens written in the admin (the public pages live on the static website, all but `/films/`), Workshops, the old equipment inventory, MDM and software inventory, password rotation, the Snipe checkout pages, Slack message reports, the Messages page, the API's token flow, the old event search, the `acct` app, RT, the workorder wizard and its PDFs. `CLAUDE.md`, "Removed features stay removed", has the full list.

## The deploy

`docs/develop/deploy.rst` has every command, and `docs/plans/deploy.md` what has to be true first and what comes after. On the day, roughly:

1. Close the site and back up the database.
2. Make production's database full Unicode (22 of its tables are `latin1`).
3. Check out `master`, make a new virtual environment, `migrate`, `load_reference`, then the clean-up.
4. Static files, then move the private files out of the public folder.
5. Open the site, run the one-time commands, and add the cron line for `run_scheduled_jobs`.

The way back is the backup, the previous environment and the previous commit ("Undoing the first release").

The server needs one new cron line and new settings in `.env` (`SLACK_SIGNING_SECRET`, `SENTRY_DSN`, `PRIVATE_MEDIA_ROOT`); `README.md`, "On the server", has the outline.

## Issues this closes

GitHub closes an issue on the merge only when its number follows its own keyword, so the line below repeats "closes" for each. 64 issues: those `ui-overhaul-2.md` lists (checked against the code 2026-12-21), and those checked against the code 2026-12-29.

Closes #1036, closes #1034, closes #1020, closes #1016, closes #1011, closes #1010, closes #1009, closes #1007, closes #1006, closes #1004, closes #1002, closes #1001, closes #995, closes #994, closes #987, closes #986, closes #985, closes #984, closes #983, closes #980, closes #978, closes #976, closes #974, closes #973, closes #972, closes #968, closes #965, closes #938, closes #937, closes #916, closes #904, closes #890, closes #888, closes #874, closes #873, closes #865, closes #858, closes #849, closes #818, closes #805, closes #766, closes #758, closes #754, closes #744, closes #741, closes #738, closes #732, closes #724, closes #721, closes #719, closes #707, closes #666, closes #630, closes #612, closes #605, closes #602, closes #598, closes #582, closes #555, closes #527, closes #426, closes #398, closes #384, closes #329.

To close by hand, not through this pull request:

- #1033 (all events only go back to 2016): fixed, but check on production after the deploy that the oldest events can be reached.
- #108 (worktags checked) and #863 (TechSync named on the site): already true before this branch, or only in production's rows. Check and close with a comment.
- #182 (the client request email): the request form was removed, so the email no longer exists. Reopen it with the form.

Partly done, to leave open with a comment on what is left:

- #804 (event tables): the columns and phone rows are done; editing in the table and *Needs a chief* covering accepted events are not.
- #1015 and #956 (radio IDs): several radios per member, exports and LNL's own radios are done; a radio still sends its owner's one MDC.
- #966 (calendar view): filters by status; not by place or by whether it has happened.
- #796 (terms on events and calendars): on every calendar and in the event list's filter; the event's own page doesn't say its term.
- #763 (alumni and crew chief emails): nothing filters alumni out, but the miss was never reproduced.
- #669 (task list and statuses): the statuses are done; there is no task list.
- #601 (office hours calendar): on the members' calendar and in the API; no feed of their own.
- #354 (public list): it shows services; its calendar isn't collapsed.
- #283 (emails at set times): the scheduled jobs do it; the yearly officer change reminder has no job.

Still open, not built: #1046 (email through a relay, after the deploy), #808, #957, #1022, #1012, #979, #946 (the client request form, after the deploy), #797, #726, #725, #399, #396, #385, #323. #548 and #287 (more feeds, private feeds) were decided against in `calendar-feed.md`: close them as not planned.

## Open pull requests this makes out of date

Check each against the branch before closing it with a comment: #1045 (finance, which is here), #1029, #932, #1018 and #1049 (packages, all newer here), #926 (Spotify, removed), #1038 (bulk meetings; term meetings does this), #992 (crew chief positions), #999 (canceled events shown apart) and #954 (links as event resources).
