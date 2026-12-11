# Dev data: retire the fixture files

Branch: none yet (written on `claudes-plan`, 2026-12-10). Status: **plan only, nothing built**. Waiting for review.

## What was asked
The fixtures are out of date. Say how they work today, then plan how to update them so they stop falling behind and a new developer gets a usable site quickly. Plan only for now: no code until the maintainer says so.

Added the same day, the maintainer's idea: a Claude skill in the repo that pulls from production only the specific things we want, filtered. One set for the base environment and one of sanitized events.

## How it works today
A database gets its starting rows from six places, and none of them knows about the others.

1. **`fixtures/*.json`**, six Django fixture files. The README tells a new developer to run `migrate`, then `loaddata fixtures/*.json`, then `createsuperuser`. Nothing loads them automatically: not `migrate`, not the tests, not production. Rows are keyed by primary key.

   | File | Holds | Last changed |
   |---|---|---|
   | `groups.json` | 11 groups and their permissions | 2026-12-09 |
   | `locations.json` | 25 buildings, 321 rooms | 2023-10-13 |
   | `services.json` | 5 categories, 36 services | 2023-10-13 |
   | `meetings.json` | 5 meeting types | 2023-10-13 |
   | `officers.json` | 14 officer titles | 2023-10-13 |
   | `projection.json` | 9 PIT levels | 2023-10-13 |

2. **Seeds inside migrations.** `finance.0002` (spend categories, fund and revenue sources, partition codes, suggestion rules, the settings row), `data.0011` (five quick links) and `data.0012` (Home sections). These reach every database: new installs, test databases and production.
3. **Catch-up migrations**, `finance.0006` and `members.0008`. Each gives an existing Officer group the permissions that `groups.json` gives a new one, because the fixture never reaches a database that already exists.
4. **Two finance commands.** `seed_test_events` writes invented events for the event picker (it needs a user and the rooms fixture first). `import_real_events` pulls event names from the live site's public API, or from a full `dumpdata` export that it filters as it loads.
5. **A copy of production**, made with the webmaster and the scripts in `tools/devdata/`. For migration rehearsals and questions only real data answers. It starts from a full dump, which holds members' details, sessions, tokens and laptop passwords.
6. **Outside the repo**, a script that builds two years of invented books for the finance screenshots. It is the best sample data the project has, and no other developer can run it.

Tests use none of the fixtures. They build their own rows, with the factories in `events/tests/generators.py` or plain `objects.create`. The only test of the fixtures is `data/tests/test_fixtures.py`, which checks that each file loads. Three more tests read `groups.json` to check what Officers hold (`finance/tests/test_rollups.py`, `finance/tests/test_merge_review.py`, `members/tests.py`).

## What is wrong (measured 2026-12-10)
Measured on a new SQLite database (`migrate`, then every fixture), and compared read-only with a local copy of production.

- **Five of the six files have not changed since October 2023.** Only `groups.json` was kept up, because the finance and trainings work could not ship without it.
- **The lists are far behind production's.**

  | | Fixtures | Production |
  |---|---|---|
  | Groups | 11 | 17 |
  | Buildings, rooms | 25, 321 | 30, 359 |
  | Service categories | 5 | 8 |
  | Services | 36 (17 only for the pre-2019 event type) | 88 |
  | Price lists | 0 | 2 |
  | Extras, fees, discounts | 0, 0, 0 | 30, 4, 3 |
  | Meeting types | 5 | 14 |
  | Officer titles | 14 | 22 |
  | Training types | 0 | 9 |
  | Email lists for notices | 0 | 6 |

- **Whole areas have no rows at all.** Price lists, extras, fees and discounts (added in `events.0014`), training types, clients, events, meetings and every account but the superuser you make yourself. Most pages are empty, and you cannot judge a page with nothing on it.
- **The only account is a superuser**, who passes every permission check. Nobody sees the site as an Active member or a client does, so a permission mistake is first seen in production.
- **Load order hides rows.** `migrate` runs before `loaddata`, so a migration seed that looks for a fixture row finds nothing. On a new database the Exec SharePoint quick link is switched off (no Officer group yet) and there are no service colours (no categories yet). Both confirmed.
- **Loading twice is not safe.** `loaddata` overwrites rows by primary key and replaces a group's permissions, so it cannot be run on a database anyone has edited. That is why a fixture change never reaches an existing database, and why a new permission needs two changes (the fixture and a catch-up migration). No test notices when the second is forgotten.
- **Nothing notices drift.** A model can be added with no rows and every test passes. One permission that a page checks is held by no group: `data.change_quicklink`.
- **The README's command fails on Windows.** `loaddata fixtures/*.json` relies on the shell expanding the star. Passed through unexpanded, as PowerShell and cmd do, Django answers `No fixture named '*' found`.
- **Refreshing is hard, so nobody does it.** Getting production's lists means a full dump from the webmaster, a MariaDB to load it into, and a `dumpdata` that gets events wrong unless the polymorphic script is used. All that to copy some room names.

The cause under all of these: the files are a hand-kept copy of production's lists, loaded once. A hand-kept copy falls behind, and a file loaded once cannot catch up.

## The new shape
Each kind of row gets one source.

| Rows | Source | Committed? |
|---|---|---|
| Groups and their permissions | Migrations | Yes |
| The club's lists: rooms, services, prices, extras, fees, discounts, types and titles | Exported from production by a script with an allow-list, into one file | Yes, after a leak check and the maintainer's review |
| Accounts, clients, events in every state, crew, meetings, trainings, finance books | Invented, built by `devdata` through the models | Yes (it is code) |
| Real public events | Pulled live from the public API, which already decides what is public | No |
| Real-shaped events with stand-in clients and crew | The same export script, written to `runtime/` | Never |
| Everything, as it really is | A copy of production, as today | Never |

A new developer runs:

```
python manage.py migrate
python manage.py devdata
python manage.py runserver
```

No `createsuperuser` and no star for the shell to expand. `devdata` loads the committed lists, builds the invented records and ends by printing the sample logins.

A skill in the repo, `refresh-dev-data`, walks an agent through refreshing the lists and through making the sanitized events file. The filtering is done by the script. The skill only runs it, reads its report and stops for review.

## Decisions (user, 2026-12-10)
- **The lists hold real public names** (WPI rooms, LNL's service levels and list prices). Every person, client, event and money figure in the repository is invented. First answered as a hand-picked list, then changed to an export from production by rule, which is the maintainer's idea and gets the same result without anyone typing it.
- **Group permissions live in migrations.** One migration creates the groups on a database that lacks them, and each new permission is granted by one small migration. `groups.json` goes.
- **Real events come in two tiers.** Everyone gets what the public API already publishes, pulled live, with nothing committed. The fuller sanitized set, with stand-in clients and crew, services and bills, is written to `runtime/`, never committed, and handed on privately by whoever holds a production copy. Reason: stand-in names hide little. Anyone who knows who booked or ran a show on a given date can tell which stand-in is which, then read that stand-in's whole history, and a file committed to a public repository cannot be taken back.
- **A skill in the repo runs the refresh.**
- **Plan only for now.**

## Claude's calls (change any at review)

### The export
- **The filter is a script, and the skill is a wrapper around it.** `tools/devdata/export.py` holds the allow-list. A script gives the same answer every time, can be read in a pull request, can be run by the webmaster without Claude, and never puts real rows in front of a model. The same steps go in `dev-data.rst` for people, and `AGENTS.md` points other agents at them.
- **An allow-list of tables and columns, never a block-list.** What is not named is not read, so a new column or table is left out until someone adds it on purpose.
- **Base mode, the committed file.** Buildings and rooms, categories, services, price lists with their prices, extras, fees, discounts, meeting types, officer titles without their holders, PIT levels and training types. Row rules keep it to what is in use: services enabled for either event type, extras not marked as gone, rooms that are on the request form, available for meetings, hold equipment or had an event in the last three years. Left out on purpose: email lists (addresses), pages and onboarding screens (site content), quick links and Home sections (migrations seed them), groups (migrations), and every person and client.
- **Events mode, the local file.** Events of both generations with their dates, room, status, services and extras, bills with dates and amounts, crew, hours and attendance. Each real client becomes one stand-in of the same kind (student organization, department or outside) with an invented name and worktag. Each real person becomes one stand-in account that cannot log in. An event keeps its name only if the public API publishes it; otherwise it gets an invented one. Every free-text field, attachment, email address and phone number is dropped. It refuses to write outside `runtime/` unless told to.
- **It filters as it exports, so it can run on the server.** Only the filtered file then travels. For most needs this replaces handing a contributor the full dump. A migration rehearsal still needs the real thing.
- **It reads named columns only, with no imports from newer code,** so it runs on the code production has, which is older than `dev`.
- **It ends with a leak check.** Every string in the output is compared with the names, usernames, emails, phone numbers, client names and worktags in the database it read. Hits are listed for a person to accept one by one (a room and a client can share a word). Base mode refuses to finish with unaccepted hits.
- **No production password or server login goes in the repository or to an agent.** The export starts from a production copy, or the webmaster runs it on the server.
- **Natural keys, no primary keys.** The file names a room by building and name, a price by list and service. Loading finds each row before making it and never overwrites, so it is safe on a database with edits.
- **`.claude/` is not tracked today.** The skill's folder has to be let through, and `.gitignore` then keeps worktrees and local settings out for everyone.
- **One skill, two routines** (refresh the lists, make the events file). Easy to split into two if that reads better.

### The seed
- **The invented seed stays, because no export can replace it.** Production has no finance tables yet, real events are all in the past, real accounts cannot be handed out, and a page needs one row in every state far more than it needs six thousand rows.
- **Written with the ORM, not JSON.** A JSON file fails only when someone loads it. Code that builds rows through the models fails in the test suite the day a field changes. The committed lists are JSON, but the suite loads them through the models on every run, which gives the same protection.
- **Each app keeps its own part** in `<app>/devdata.py`. The command lives in `data/management/commands/devdata.py` and calls them in dependency order. Adding a model and its sample rows is then one change in one app.
- **Fixed names, moving dates.** Names and figures are the same on every machine, so two developers see the same site and screenshots can be repeated. Dates are counted from today, so there are always events next week, bills overdue and a meeting tomorrow. Static dates are why a 2023 fixture shows an empty Home page.
- **One sample account per role:** a superuser, an Officer, a Treasurer, an Active member, an Associate, an Alumni, an Away and an Inactive member, a projectionist and a client contact with no group. `@example.org` addresses, one shared password printed at the end.
- **Hard to run on the wrong database.** The developer's `runtime/lnldb.db` may be a production copy holding the Treasurer's working books. `devdata` refuses when `DEBUG` is off, and refuses a database that holds people or events it did not make unless told `--into-existing`. It prints the database it is about to change. It never deletes. To start over, make a new database file: `migrate` takes about half a minute.
- **Safe to run again.** Every row is found by a natural key (username, client name, event name) before it is made, so a second run adds only what is missing.
- **`devdata --public-events` calls `import_real_events`,** which stays where it is and keeps its marker, because `tools/devdata/move_finance_work.py` relinks events by it. Its `--file` mode, which filters a full dump while loading, gives way to the events file, which is filtered before it leaves the server.
- **`seed_test_events` is folded into `devdata` and removed.** The finance screenshot seed moves into the repo as `finance/devdata.py`.

### Groups
- **Categories, the General meeting type and PIT level P1 stay out of migrations**, though code looks them up by name. Tests make categories by name in about 80 places, the name is not unique, and `events/models.py` fetches them with `.get(name=...)`, so a seeded row beside a test's own would fail with two of one name. They come from the committed lists instead. Groups are different: their names are unique, and moving them removes the two-change rule.
- **The groups migration starts from today's `groups.json`,** plus `data.change_quicklink` for Officers. A group that already exists is left exactly as it is, so production is untouched. Production's groups hold grants for removed features and some groups of its own. Cleaning those is production's business and not part of this plan.
- **Rows that earlier seeds skipped are put right for new databases:** the groups migration attaches the Exec SharePoint link to Officers when it has just made the group, and `finance/devdata.py` makes the three service colours once the categories exist.

### Tests that keep it current
In `data/tests/test_devdata.py`:
- Running `devdata` twice makes no duplicates.
- Every model in our apps has at least one row afterwards, or is on a short list of exceptions with a reason each. A new model without sample rows fails.
- Every link in `data/navigation.py` opens for the sample Officer with the seeded rows on the page. Today's navigation test opens them on an empty database, so this one tests templates with data in them.
- The committed lists hold only the allow-listed models and fields, and no email address. A hand edit or a widened export that brings in people fails.
- The repository tracks no file carrying the events file's header.

## Phases (one at a time, stop for review after each)
1. **Groups in migrations.** A shared helper for migrations (`grant(apps, group, permissions)`): it makes the content type and permission rows when `migrate` has not made them yet, as `finance.0006` does by hand, adds to the group and never removes. An `accounts` migration that creates each missing group with the fixture's grants and does nothing going backward. Delete `groups.json`. The tests that read it check the database instead. The 19 `Group.objects.create(name=...)` calls in tests become get-or-create, and any test that counts on an Officer group with no permissions is found by running the suite. A new test: Officers hold every permission `data/navigation.py` names. Check forward and back on SQLite and MariaDB, on an empty database and on the production copy, where group permissions must be the same before and after. Docs: the two-change rule in `CLAUDE.md` (permissions drop out of it), `contribute.rst`, the groups section of `finance.rst`, `members.rst`.
2. **The lists, from production.** `tools/devdata/export.py` in base mode with its allow-list, row rules and leak check, run on the local production copy. The file it writes, reviewed by the maintainer before it is committed. The `devdata` command with its guards, loading that file and making the sample accounts and officer titles. The `refresh-dev-data` skill with its first routine. Delete the other five fixture files and `test_fixtures.py`. Rewrite the README's setup and the first section of `dev-data.rst`.
3. **Invented events.** `events/devdata.py`: clients of each kind, and events of both generations in every state (requested, approved, on today, awaiting review, closed, cancelled, billed, paid, multi-day, sensitive, test, projection), with crew chiefs, reports, hours and attachments.
4. **The rest of the site, and the tests.** `meetings` (past and coming meetings with attendance, a notice, invented email lists), `members` (sessions, valid, expired and revoked records), `projection` (projectionists, requests), `devices`, `pages`. The tests above. A rule in `contribute.rst` and `CLAUDE.md`: a new model comes with its sample rows.
5. **Finance books.** Bring the screenshot seed in as `finance/devdata.py`: funding requests and budget lines, Workday lines both settled and waiting in the queue, encumbrances and purchase orders, bills and a multi-bill, balance checkpoints, generated sample receipts. Remove `seed_test_events`. Update the finance docs that name it.
6. **Real events, two tiers.** `devdata --public-events`. The export's events mode, writing to `runtime/`, and `devdata --events-file` to load it. The skill's second routine. `dev-data.rst` gains the hand-on rules: the file is passed on privately, kept in `runtime/`, and never used for screenshots, tests or anything posted.

## Boundaries
- Production's data is not changed by any phase. The only migration is a no-op where the groups exist, and the export only reads.
- Tests keep building their own rows. `devdata` is not a test fixture, and no test other than its own depends on it.
- The production-copy route and the other scripts in `tools/devdata/` stay as they are.
- Nothing committed names a real person, client, event or money figure. Rooms, service levels and list prices are the only real names in the repository, and only ones already public.
- The events file is treated like a smaller dump: private, in `runtime/`, deleted when done. Stand-ins lower the stakes. They do not make it public.
- The events overhaul will change the events models. `events/devdata.py` and the export's events mode are rewritten with it, and the tests say so the day they break. The overhaul itself needs data to develop on, so phases 2 and 3 are not worth holding back for it.

## Open questions
- `seed_test_events` also makes one event per Workday memo already imported, so the queue's event suggestion can be watched working on a real export. Is that still used? If so it stays as an option of `devdata` for finance; if not it goes with the command.
- The row rules for the lists (which rooms and services count as in use). Settled by reading the first export in phase 2.
- Whether the webmaster will run the export on the server. Until then it runs on a production copy, which only the maintainer has.

## Progress
- 2026-12-10: audit done on a scratch database and a read-only comparison with the production copy; two decisions taken; plan written. Nothing built.
- 2026-12-10: the maintainer's export idea folded in. The lists now come from production through an allow-list script, real events come in two tiers, and a repo skill runs the refresh. Phases went from four to six. Nothing built.
