# Development data, reference data and the migration collapse

Branch: `claudes-plan`. Status: **planned 2026-12-28, nothing built.** Replaces the plan of 2026-12-10 ("retire the fixture files"), whose audit is kept below and whose export and `devdata` ideas carry on here.

## The goal
Four things, done together because they share one source of reference data:

1. **Collapse every migration `claudes-plan` added** since `master`, which production runs, into a small set per app. No database between the two matters: development databases are thrown away and rebuilt.
2. **A new database for the maintainer**, built from a dump of production, for everyday work.
3. **Data for every other developer**, who never gets a dump: the club's lists, invented accounts and records, and real public events.
4. **Production built out on deploy day**: migrated, given the new reference data, and tidied, all rehearsed on the development VM first.

## Decisions (maintainer, 2026-12-28)
- **Reference data comes from one load command**, never from migrations. The club's lists (rooms, services, kinds, client categories, spend categories and the rest) live in committed files. One command loads them: it finds each row by its name, adds what is missing and never overwrites. A new install runs it after `migrate`, the test database runs it by itself, and production runs it on deploy day. Migrations only change tables and move rows production already has. This carries out the decision of 2026-12-16 that seeds leave the migrations.
- **The collapse is per app, in three steps: the new tables and columns, then production's rows, then the drops** (changed from two steps after phase 0, 2026-12-28), plus whatever order between apps forces. Rows and tables stay apart, as every migration here must.
- **A rows migration that needs a seeded row calls the loader** for just that list (kinds, client categories, the current term), so its values are written once, in the reference files. The loader therefore works with a migration's historical models as well as the real ones.
- **Every grant production loses goes in the clean-up command,** printed first: Officer's `add_officer`, AVP's billing grants, `event_images` and `create_org_event`, the grants for removed features and the `test` group. Migrations only add. The site is closed from `migrate` until the command has run, so nobody holds a grant they shouldn't while it is open.
- **The Workday fund numbers and worktags are public** and go in the committed reference files. Prices still don't.
- **`master`'s migrations are kept as they are.** Production has run them. The collapse starts from them.
- **Every development database is thrown away and rebuilt,** the maintainer's `runtime/lnldb.db` too. Nothing in it is kept: the Treasurer's books are on the Treasurer's laptop and move in after the deploy (`finance-books-transfer.md`).
- **The two data sets are planned here, fresh.** Dillan has not started them. Exec gets a real copy: the dump migrated into SQLite, as the maintainer's own, handed on privately. Everyone else gets `devdata`.
- **Nobody has unmerged work with migrations** (Dillan included), so the collapse need not wait for a branch.
- **Production's old rows are cleaned by a one-time command,** run on deploy day after the load and rehearsed on the VM: groups and grants for removed features, retired services, stale lists. It prints what it would remove and removes only when told. What it removes is decided from phase 0 and the first export.
- **The Treasurer's books are exported before the collapse** (2026-12-28). The Treasurer has stopped work until the deploy, so the maintainer's copy of the laptop's database is final. A copy of it was migrated and exported at `bac0bb32`, and the file is kept in `runtime/books/`. After the collapse the laptop's migration names match nothing, so this is the export production imports. The file carries its own format version, so a later change to finance's models is met by an upgrade in `finance/books/upgrades.py` (`finance-books-transfer.md`, "The move").
- **The maintainer runs the export,** on a copy made from the dump, so nobody needs the server for it. This answers `maintainer-answers.md` question 9.
- **The development VM** is where the deploy is built toward and rehearsed (`deploy.md`, step 4).

## Claude's calls (change any at review)
- **The maintainer's database is the baseline.** The dump is migrated through today's migrations first. What that gives is what the collapsed migrations, plus the load command, have to give too, table by table.
- **Groups and their permissions become reference data.** The load adds a missing group or grant and never removes one, so production gets what `claudes-plan` grants on deploy day, and a later grant reaches it at the next deploy. That replaces `groups.json` and the catch-up migrations, and root `CLAUDE.md`'s rule on permissions is reworded when this is built.
- **The deploy runs the load after every `migrate`,** not only the first time, so a new row in the lists reaches production with the code that needs it.
- **Export by allow-list.** `tools/devdata/export.py` names the tables and columns it takes; anything not named stays out. It ends with a leak check: every string it wrote is compared with the people, emails, phone numbers, client names and worktags in the database it read, and it refuses to finish while a hit is unaccepted. Its file is reviewed by the maintainer before it is committed.
- **A settings row's empty fields are filled by the load.** A settings row (`MembershipSettings`, `EventRules` and the like) is made blank the first time anything reads it, so if a page or job reads one before the load, the load would otherwise skip it for good. The load fills only fields that are empty; a value someone set is kept.
- **Rows are named, never numbered.** A room is its building and name, a price its list and service. That is what makes the load safe on a database people have edited.
- **Renames are found by reading, not by `makemigrations`.** It takes a renamed field or model for one removed and one added, which would lose production's column. Phase 0 lists every rename and row move, and each goes into the collapse by hand.

## Phases (one at a time, stop for review after each)

### 0. Take stock
List every migration `claudes-plan` adds, per app. Sort each one that changes rows: a seed for new installs (moves to the load), a move of production's rows (stays, in a rows migration), both (split), or only for development databases (dropped). List every renamed or moved field and model, every table dropped with its data, and every order between apps. The list goes in this plan. Nothing is changed.

### 1. The maintainer's database
Load the dump into MariaDB 10.5 in Docker and migrate it through today's migrations: the first rehearsal of the deploy as it stands, timed. Keep a record of what it gives (rows per table, and a digest of each table's contents) as the baseline for phase 3. Then copy it into a new SQLite file at the current code, which replaces `runtime/lnldb.db`. The dump and everything made from it stay in `runtime/`.

### 2. The reference data and the load command
Decided before building (maintainer, 2026-12-28): rooms are the ones with any flag (on the request form, for meetings or holding gear); services are those enabled for current events and extras those still offered, names and descriptions only; the email letters are included; calendar notes go with the terms in `events/data/*.csv`, and the load calls `load_terms`. Each app's file is `<app>/reference.json`. Rooms that share a building and name, and extras that share a name, are exported once and reported. Every room and building is public (on WPI's campus map), so the leak check's hits on them are accepted; a hit anywhere else is judged and reported. Added after review: which services each extra goes with, and the names and categories of fees and discounts (their amounts are on the price lists, never committed); a discount whose name holds a client's name is left out. The club's meeting notice lists stay out, and `devdata` invents them in phase 4 with the sample price list. Production's placeholder description of one training type names a person, so the export refuses until it is cleared; the committed file has it blank.

Two tiers, since about 80 tests make their own categories by name and would meet a second one: the lists migrations seed today (kinds, client categories, finance's lists, groups and the like) are loaded for tests too; the lists only the old fixtures had (rooms, services, categories, meeting types, officer titles, PIT and training levels) are loaded for installs and production, not for tests. The loader has a check mode that changes nothing and lists what is missing or differs: the tests use it to show the files hold what today's seeds make, and on deploy day it shows what production has that the files don't.

`tools/devdata/export.py`, run on the phase 1 copy, writes the committed files. The load command reads them. The test database loads them before the tests run, and the tests pass with the seeds still in their migrations. The lists that exist today only as seeds (spend categories, client categories, kinds and the like) are exported the same way, from the copy they reached.

**Docs, in this phase and the next:** "Migrations" in `contribute.rst` says a migration never seeds: a new list goes in the reference files, a new permission on Officer goes there too, and only a change to a row production already has is a rows migration. Root `CLAUDE.md`'s rules on seeded data and on permissions are reworded to match. A test fails when a migration after the collapse makes rows in a reference table.

### 3. The collapse
Each app's migrations after `master`'s last are replaced by three: its new tables and columns (from `makemigrations`, with the renames from phase 0 written in), its rows migration for the moves phase 0 kept, and its drops. The seeds are dropped. The shells `spotify` and `pages` keep only the migration that drops their tables. Checks: the dump migrated through the collapsed set plus the load gives the phase 1 baseline, table by table; each app goes forward and back on an empty database and on MySQL (`check_migration.py`); and the whole suite passes on SQLite and MariaDB. The maintainer says when, since it ends the rule that a committed migration is never edited for this one time.

### 4. `devdata` for every developer
`python manage.py devdata` loads the reference data, makes one invented account for each role (superuser, Officer, Active, Associate, Alumni, Away, Inactive, projectionist, a client's contact) with one shared password it prints, an invented price list (the real one is never committed), and invented clients and events in every state, meetings, trainings and finance books, each app's part in `<app>/devdata.py`. `devdata --public-events` brings in real public events, which is `import_real_events` made part of it. It refuses with `DEBUG` off or on a database holding rows it did not make. The old `fixtures/` go. Tests: running it twice makes no duplicates, every model has rows afterwards or a reason not to, every menu entry opens for the sample Officer, and the reference files hold only allow-listed columns and no email address.

**Docs, in this phase and the next:** `dev-data.rst` is rewritten: how to start (`migrate`, `devdata`, `runserver`), how a new model gets its sample rows in `<app>/devdata.py`, how the maintainer refreshes the reference files with the export, and what may never be committed.

### 5. The exec copy, and production's clean-up
The exec copy is the phase 1 database, made again from a fresh dump by one script in `tools/devdata/`, with the steps in `dev-data.rst`: kept in `runtime/`, handed on privately, deleted when done. Sessions and laptop passwords are emptied in it. The clean-up command for production is written here, from what phase 0 and the export found, and run on the copy: every grant production loses, then the leftovers.

### 6. Rehearse on the development VM
From a fresh dump, the whole of the deploy in `docs/develop/deploy.rst` on the VM, timed: `migrate`, the load, the steps by hand in `deploy.md`, then "Checks after a release". The clean-up command runs after the load. The finance books import is rehearsed on the same copy, from the export of 2026-12-28 (`finance-books-transfer.md`).

## What phase 0 found (2026-12-28)
`claudes-plan` adds 306 migrations; 120 change rows. Read one by one, and the points that depend on production checked against the dump (groups, grants and list names only).

**The shape is three steps per app, not two.** The moves read columns and tables that the same change drops (an event's old status fields, `EventCCInstance`, `Organization.personal`), so each app needs its new tables and columns first, then its rows, then the drops. A kind is added empty, filled, then required.

**Moves that need a seeded row.** These create what they need themselves, with every value the reference file has, since the load later finds the row by name and fills nothing in:
- `events` 0025: every event gets a kind, so the kinds Event, Film and Test / Joke must exist.
- `events` 0072: every client gets a category from its old fields, so External, WPI Student Organization and WPI Department must exist.
- `events` 0081: office hours are put in today's term, so the term covering the deploy must exist.
- `events` 0036 and the three after it are written straight to the final crew shape (one crew chief row and its department per person and category), which needs no crew role.

**What the load can't do, so stays a rows step:** filling new fields on production's own rows (categories' order, purpose and projection mark, a client's category), renaming production's permission labels (`events` 0096, 0104 and 0111, `projection` 0017), relabeling the bills' content types from events to finance (`finance` 0003, before the load), copying what production's AVP group holds onto Officer (`events` 0104), meeting types' notice hours (`meetings` 0013) and the moves in `accounts` (phone format, stand-in links, paper agreements, unusable passwords) and `members` 0007.

**Grants production has that `claudes-plan` takes away:** Officer's `add_officer` (`data` 0033), AVP's billing grants (`events` 0126), `event_images` and `create_org_event` (`events` 0127). Grants for removed features stay on some groups, and production has a `test` group holding hundreds.

**Data dropped on purpose:** the old equipment inventory, the `pages` app's pages and onboarding screens (saved by hand first, `deploy.md` step 6), the crew chief's old setup place, the old status word, and office hours of people not on exec.

**Only for development databases, dropped:** among others `accounts` 0045 (the dump shows production never had those grants), the seeds of tables dropped later (crew roles, file types), and every fix to a row a seed of this branch made, whose final values go into the reference files instead.

**Reference data, roughly:** events' kinds, subtypes, location roles, survey questions, client categories, terms, calendar notes, report prompts, call questions and rules; finance's spend categories, partition codes, fund and revenue sources, suggestion rules, Workday funds and settings; analytics' charge kinds, equipment types and rules; meeting types, PIT levels, letters, Home sections, quick links, club details, group roles and membership settings; and every group's grants. Load order matters: categories before survey questions, PIT levels and meeting types before membership settings.

**On deploy day and rehearsal day the results differ** where a move reads today's date (`events` 0028, which marks events as happened, and 0081's term). The baseline is compared with that in mind.

## Boundaries
- Nothing here changes production until the deploy. The export only reads.
- Nothing committed names a real person, client, event or money figure. Rooms, services and kinds are the only real names in the files. Prices and the price list are never committed: they go only into the maintainer's copy and the exec set.
- Tests keep building their own records. Only the reference data is loaded for them.

## The audit of 2026-12-10, in short
The six fixture files were a copy of production's lists kept by hand and loaded once: five had not changed since 2023, whole areas had no rows, the only account was a superuser, `loaddata` overwrote edited rows, and nothing noticed drift. The plan of that day proposed an allow-list export, a `devdata` command with one account per role, tests that keep it current and real events in two tiers. All of that carries on above. Its "groups in migrations" is replaced by groups in the reference data.

## Progress
- 2026-12-28: phase 2 built. `data/reference.py` is the loader and `manage.py load_reference [--check] [--tests-only]` runs it, then `load_terms`; `tools/devdata/export.py` holds the allow-list and the leak check, and wrote the nine `<app>/reference.json` from a copy of the maintainer's database (accounts' file also holds the groups; Home sections, quick links and club details are in data's). The test runner loads the `everywhere` tier once per test database, from `post_migrate`, before parallel copies are made; `data/tests/test_reference.py` checks that it matches today's seeds. 0079's 21 calendar notes moved into `events/data/wpi_days.csv`.
  Tiers: what today's migrations make on a fresh database is `everywhere`; what only exists beside production's rows (other groups, officer positions, and so the 18 Home sections tied to them, Exec SharePoint's group, survey questions' categories, Repeater Manager's two grants production added) is `installs`, as a second entry of the same model. `MembershipSettings` is `installs`, since P1 and General are, and the test database keeps its blank seeded row.
  Choices to review: an extra must have a cost, so the files give each 0 (`fixed` in the allow-list); Exec SharePoint's `active` is left out, since the seed hides it on a database without Officer; the `test` group is left out and every other group of production's 16 is in; the club's email addresses are left out of club details (they are the fields' defaults); the leak check matches a client's name whole rather than word by word, since words like "student" and "office" are in most of them.
  Found for the clean-up command or the maintainer: one training type's description in production is a placeholder naming a person (the export was run on a copy with it blanked, and it is not accepted); production has two "Truss-mounted Projector" extras (one retired, found first by name), and two rooms SL 305 in Salisbury Labs.
- 2026-12-10: audit and first plan.
- 2026-12-28: phase 1 done. The dump, migrated through today's 306 migrations on MariaDB 10.5, took 56 seconds with no error. The baseline (`tools/devdata/fingerprint.py`: rows and a digest per column of every table, no values) and a dump of the result are in `runtime/baseline/`. The Treasurer's books imported onto it in 3 seconds (2,394 rows) with `--people blank`, since the laptop's books are under a local account production doesn't have: on the day, `--people credit --credit-to` the Treasurer. Two balances on one fund differ by one amount, the case the move's step 5 expects. The copy, books included, became the maintainer's new `runtime/lnldb.db` (the old one kept beside it until the maintainer deletes it).
  Found for the clean-up command: after `migrate` production keeps 188 permissions of models that no longer exist (Spotify, the old inventory and the like), held by groups and people; 3 links from people to clients that no longer exist and 1 between clients; and tables no code uses (`auth_user`, the CAS tickets, `south_migrationhistory`, an old inventory table). The history of the old crew chief table (`EventCCInstance`) stays in production but can't be loaded into a new database.
  `dev-data.rst`'s site step now moves both redirect tables before site 2 goes: deleting a site deletes its resized redirects.
- 2026-12-28: the dump of production loaded into MariaDB 10.5 on the maintainer's Mac; its migrations are exactly `master`'s. The Treasurer's books exported from a migrated copy of the laptop's database: no receipts or kept invoices, nothing missing. Phase 0 done: three agents read the 120 row migrations; findings above, checked against the dump where they depend on production.
- 2026-12-28: rewritten with the maintainer's decisions: the load command, the collapse, the maintainer's database from a dump, the data sets planned fresh, the rehearsal on the VM. Nothing built.
