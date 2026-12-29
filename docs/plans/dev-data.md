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
- **The collapse is per app: one migration for the tables, then one for production's rows** where they must move, plus whatever order between apps forces. Rows and tables stay apart, as every migration here must.
- **`master`'s migrations are kept as they are.** Production has run them. The collapse starts from them.
- **Every development database is thrown away and rebuilt,** the maintainer's `runtime/lnldb.db` too. Nothing in it is kept: the Treasurer's books are on the Treasurer's laptop and move in after the deploy (`finance-books-transfer.md`).
- **The two data sets are planned here, fresh.** Dillan has not started them. Exec gets a real copy: the dump migrated into SQLite, as the maintainer's own, handed on privately. Everyone else gets `devdata`.
- **Nobody has unmerged work with migrations** (Dillan included), so the collapse need not wait for a branch.
- **Production's old rows are cleaned by a one-time command,** run on deploy day after the load and rehearsed on the VM: groups and grants for removed features, retired services, stale lists. It prints what it would remove and removes only when told. What it removes is decided from phase 0 and the first export.
- **The last commit before the collapse is tagged** (`pre-collapse`). The Treasurer's laptop database is migrated and exported at that tag, since after the collapse its migration names match nothing. The export file carries its own format version, so production's import reads it the same way (`finance-books-transfer.md`, "The move").
- **The maintainer runs the export,** on a copy made from the dump, so nobody needs the server for it. This answers `maintainer-answers.md` question 9.
- **The development VM** is where the deploy is built toward and rehearsed (`deploy.md`, step 4).

## Claude's calls (change any at review)
- **The maintainer's database is the baseline.** The dump is migrated through today's migrations first. What that gives is what the collapsed migrations, plus the load command, have to give too, table by table.
- **Groups and their permissions become reference data.** The load adds a missing group or grant and never removes one, so production gets what `claudes-plan` grants on deploy day, and a later grant reaches it at the next deploy. That replaces `groups.json` and the catch-up migrations, and root `CLAUDE.md`'s rule on permissions is reworded when this is built.
- **The deploy runs the load after every `migrate`,** not only the first time, so a new row in the lists reaches production with the code that needs it.
- **Export by allow-list.** `tools/devdata/export.py` names the tables and columns it takes; anything not named stays out. It ends with a leak check: every string it wrote is compared with the people, emails, phone numbers, client names and worktags in the database it read, and it refuses to finish while a hit is unaccepted. Its file is reviewed by the maintainer before it is committed.
- **Rows are named, never numbered.** A room is its building and name, a price its list and service. That is what makes the load safe on a database people have edited.
- **Renames are found by reading, not by `makemigrations`.** It takes a renamed field or model for one removed and one added, which would lose production's column. Phase 0 lists every rename and row move, and each goes into the collapse by hand.

## Phases (one at a time, stop for review after each)

### 0. Take stock
List every migration `claudes-plan` adds, per app. Sort each one that changes rows: a seed for new installs (moves to the load), a move of production's rows (stays, in a rows migration), both (split), or only for development databases (dropped). List every renamed or moved field and model, every table dropped with its data, and every order between apps. The list goes in this plan. Nothing is changed.

### 1. The maintainer's database
Load the dump into MariaDB 10.5 in Docker and migrate it through today's migrations: the first rehearsal of the deploy as it stands, timed. Keep a record of what it gives (rows per table, and a digest of each table's contents) as the baseline for phase 3. Then copy it into a new SQLite file at the current code, which replaces `runtime/lnldb.db`. The dump and everything made from it stay in `runtime/`.

### 2. The reference data and the load command
`tools/devdata/export.py`, run on the phase 1 copy, writes the committed files. The load command reads them. The test database loads them before the tests run, and the tests pass with the seeds still in their migrations. The lists that exist today only as seeds (spend categories, client categories, kinds and the like) are exported the same way, from the copy they reached.

**Docs, in this phase and the next:** "Migrations" in `contribute.rst` says a migration never seeds: a new list goes in the reference files, a new permission on Officer goes there too, and only a change to a row production already has is a rows migration. Root `CLAUDE.md`'s rules on seeded data and on permissions are reworded to match. A test fails when a migration after the collapse makes rows in a reference table.

### 3. The collapse
Each app's migrations after `master`'s last are replaced by its tables migration from `makemigrations`, with the renames from phase 0 written in, and a rows migration for each move phase 0 kept. The seeds are dropped. The shells `spotify` and `pages` keep only the migration that drops their tables. Checks: the dump migrated through the collapsed set plus the load gives the phase 1 baseline, table by table; each app goes forward and back on an empty database and on MySQL (`check_migration.py`); and the whole suite passes on SQLite and MariaDB. The maintainer says when, since it ends the rule that a committed migration is never edited for this one time.

### 4. `devdata` for every developer
`python manage.py devdata` loads the reference data, makes one invented account for each role (superuser, Officer, Active, Associate, Alumni, Away, Inactive, projectionist, a client's contact) with one shared password it prints, an invented price list (the real one is never committed), and invented clients and events in every state, meetings, trainings and finance books, each app's part in `<app>/devdata.py`. `devdata --public-events` brings in real public events, which is `import_real_events` made part of it. It refuses with `DEBUG` off or on a database holding rows it did not make. The old `fixtures/` go. Tests: running it twice makes no duplicates, every model has rows afterwards or a reason not to, every menu entry opens for the sample Officer, and the reference files hold only allow-listed columns and no email address.

**Docs, in this phase and the next:** `dev-data.rst` is rewritten: how to start (`migrate`, `devdata`, `runserver`), how a new model gets its sample rows in `<app>/devdata.py`, how the maintainer refreshes the reference files with the export, and what may never be committed.

### 5. The exec copy, and production's clean-up
The exec copy is the phase 1 database, made again from a fresh dump by one script in `tools/devdata/`, with the steps in `dev-data.rst`: kept in `runtime/`, handed on privately, deleted when done. Sessions and laptop passwords are emptied in it. The clean-up command for production is written here, from what phase 0 and the export found, and run on the copy.

### 6. Rehearse on the development VM
From a fresh dump, the whole of the deploy in `docs/develop/deploy.rst` on the VM, timed: `migrate`, the load, the steps by hand in `deploy.md`, then "Checks after a release". The clean-up command runs after the load. The finance books import is rehearsed on the same copy, from an export made at the `pre-collapse` tag (`finance-books-transfer.md`).

## Boundaries
- Nothing here changes production until the deploy. The export only reads.
- Nothing committed names a real person, client, event or money figure. Rooms, services and kinds are the only real names in the files. Prices and the price list are never committed: they go only into the maintainer's copy and the exec set.
- Tests keep building their own records. Only the reference data is loaded for them.

## The audit of 2026-12-10, in short
The six fixture files were a copy of production's lists kept by hand and loaded once: five had not changed since 2023, whole areas had no rows, the only account was a superuser, `loaddata` overwrote edited rows, and nothing noticed drift. The plan of that day proposed an allow-list export, a `devdata` command with one account per role, tests that keep it current and real events in two tiers. All of that carries on above. Its "groups in migrations" is replaced by groups in the reference data.

## Progress
- 2026-12-10: audit and first plan.
- 2026-12-28: rewritten with the maintainer's decisions: the load command, the collapse, the maintainer's database from a dump, the data sets planned fresh, the rehearsal on the VM. Nothing built.
