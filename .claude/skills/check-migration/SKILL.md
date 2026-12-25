---
name: check-migration
description: Check that an LNLDB migration is safe before it is committed or merged - no committed migration edited, applies and rolls back on an empty database, on a copy of real rows and on MySQL, and seed changes reach existing installs. Use whenever a migration is added or changed, when models change, when seeded reference data changes, or when asked whether a branch is safe to deploy.
---

# Check a migration

The test suite can't tell you a migration is safe. It builds a fresh database every time, so it never meets a database with rows in it, one that ran an older version of the file, or MySQL. `tools/checks/check_migration.py` does, on scratch copies only.

## 1. Read the migration first

- **Was the file already committed?** Check `git log -- <file>`. If so, put it back and write a new migration. People migrate as soon as a commit lands, and Django never runs a migration twice.
- **Does it change seeded reference data?** That takes two changes: edit the seed, so new installs are right, and add a data migration that brings existing databases into line. The seeds leave alone any row someone edited in the admin, so the new migration has to rename and remove rows itself, not only add them.
- **Does it touch the events models?** Read `docs/plans/events-overhaul-dependencies.md`, because finance's money records depend on them.
- **Can it roll back?** Every `RunPython` needs a reverse. Use `migrations.RunPython.noop` only when leaving the rows there is harmless and going forward again still works.

## 2. Run it

From the top of the repository, with your virtualenv's Python (`.venv/bin/python`, or `.venv/Scripts/python.exe` on Windows; a worktree may have to use the main checkout's):

```bash
<venv python> tools/checks/check_migration.py                          # migrations not committed yet
<venv python> tools/checks/check_migration.py --base claudes-plan      # everything this branch adds to claudes-plan
<venv python> tools/checks/check_migration.py finance.0022             # one by name
<venv python> tools/checks/check_migration.py --seed-edit finance.0002 # after editing a seed on purpose
```

With no arguments it sees only migrations git doesn't have yet; once yours is committed, name it or use `--base`. `--db <file>` picks the database it copies.

## 3. Run it on MySQL

Production is MariaDB, where a table change can't be undone if the migration fails halfway, so keep changes to tables and changes to rows in separate migrations (the script warns about a mixed one). The migration isn't done until it has passed there. `docs/develop/dev-data.rst` explains how to set up a local MariaDB, and how the webmaster can give you a copy of production to load.

```bash
uv run --no-project --python <venv python> --with mysqlclient tools/checks/check_migration.py \
    --mysql mysql://root@127.0.0.1:3307/<database to copy>
```

It only reads that database: the migrations run on a copy with a name of its own, which is dropped at the end. It connects to this machine only, never to production. With a full production copy this takes several minutes, so run it in the background.

If there is no MariaDB here, don't install one without asking. Say plainly that MySQL was not checked.

## 4. Read the results

- **FAIL**: fix it. Never edit a committed migration to make a failure go away.
- **WARN**: decide whether it is meant, and say why. Rows left behind after a rollback are often fine for a seed. Rows lost are not.
- **NOT RUN**: not checked. Put it in your report; never count it as passed.
- **The list under each `ok`** is everything the migration changed. Read it against what the migration is supposed to do. A row count that dropped, a table you didn't expect or a group that gained a permission is a bug even though the line says `ok`.

## 5. Finish

Report which databases it passed on, what each warning means and what was not run. Applying the migration to the developer's own database is their step, not yours.
