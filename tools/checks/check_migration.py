"""Check that a new migration is safe to ship: that it applies, rolls back, and leaves everything else alone.

Works on scratch databases only. Run it from the top of the repository with your virtualenv's Python:

    python tools/checks/check_migration.py

With no arguments it checks the migrations that are not committed yet. Name some (``finance.0022``) to check those,
or give ``--base dev`` to check everything the branch adds to ``dev``. It

1. fails if a migration that was already committed has been edited, since databases that ran it never run it again.
   A change to comments only is fine, and so is a seed you name with ``--seed-edit`` when a new migration goes with it;
2. fails if a model has changed and no migration says so;
3. takes an empty database, and then a copy of yours, to just before the new migrations, then forward, back and
   forward again, and compares the tables, rows and group permissions at each stop;
4. after a seed edit, checks that an existing install and a new one end up with the same rows.

Production is MySQL, which can't undo a table change that fails halfway, so a new migration is not done until it has
passed there too. Start a MariaDB of production's version on this machine (docs/develop/dev-data.rst), then:

    uv run --no-project --python <your virtualenv's python> --with mysqlclient tools/checks/check_migration.py \\
        --mysql mysql://root@127.0.0.1:3307/lnldb_prod

It copies the database named in the address into one of its own and drops that copy at the end. With no database in
the address, it tries an empty one only.

It prints row counts and names of tables and groups. After a seed edit it also prints the seeded rows that differ,
from databases built from the migrations alone. No row of yours is
printed, except that a database error may quote a value. The exit code is 1 if anything failed.
"""
import argparse
import ast
import contextlib
import io
import json
import re
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from scratch import (HERE, MYSQL_PREFIX, ROOT, CheckError, copy_sqlite, default_database, django_env, git, last_lines,
                     run_django, scratch_folder, sqlite_url)

MIGRATION = re.compile(r'^(?P<app>\w+)/migrations/(?P<name>\d\w*)\.py$')


class Report:
    """Prints each result as it comes and remembers whether any of them failed."""

    def __init__(self):
        self.failed = False

    def line(self, kind, text):
        """One result. ``kind`` is ok, WARN, FAIL or NOT RUN."""
        self.failed = self.failed or kind == 'FAIL'
        first, *rest = text.splitlines()
        print('%-8s %s' % (kind, first))
        for extra in rest:
            print('         ' + extra)
        sys.stdout.flush()


def migration_name(path):
    """"finance.0022_example" for a migration's path, or None for any other file."""
    found = MIGRATION.match(path)
    return '%s.%s' % (found['app'], found['name']) if found else None


def migrations_at(ref):
    """The migrations in a commit, as {name: path}."""
    return {migration_name(p): p for p in git('ls-tree', '-r', '--name-only', ref).splitlines() if migration_name(p)}


def migrations_here():
    """The migrations in the working tree, committed or not."""
    paths = (p.relative_to(ROOT).as_posix() for p in ROOT.glob('*/migrations/*.py'))
    return {migration_name(p): p for p in paths if migration_name(p)}


def code_only(source):
    """The code in a file without its comments, docstrings or layout, for telling a real edit from a reworded one."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and ast.get_docstring(node) is not None:
            node.body = node.body[1:] or [ast.Pass()]
    return ast.dump(tree)


def edited_since(ref):
    """The migrations in a commit that the working tree changes or lacks, as (changed, missing)."""
    changed, missing = set(), set()
    here = migrations_here()
    touched = set(git('diff', '--name-only', '--no-renames', ref, '--', '*/migrations/*.py').splitlines())
    for name, path in migrations_at(ref).items():
        if name not in here:
            missing.add(name)
        elif path in touched and code_only(git('show', '%s:%s' % (ref, path))) != code_only(
                (ROOT / path).read_text(encoding='utf8')):
            changed.add(name)
    return changed, missing


def full_names(given, known):
    """Turn "finance.0022" into the migration's full name."""
    names = []
    for short in given:
        matches = [name for name in known if name == short or name.startswith(short + '_')]
        if len(matches) != 1:
            raise CheckError('%s is %s.' % (short, 'not a migration here' if not matches else
                                            'the start of several migrations: ' + ', '.join(matches)))
        names.append(matches[0])
    return names


def check_edits(report, refs, seed_edits, new):
    """Step 1. Returns whether a seed was edited on purpose, which step 4 then checks."""
    changed, missing = set(), set()
    for ref in refs:
        more_changed, more_missing = edited_since(ref)
        changed |= more_changed
        missing |= more_missing
    for name in sorted(changed):
        app = name.split('.')[0]
        if name not in seed_edits:
            report.line('FAIL', '%s was already committed and has been edited. Databases that ran it will never run '
                                'it again.\nPut it back and add a new migration. If it is seed data, also see '
                                '--seed-edit.' % name)
        elif not any(other.startswith(app + '.') for other in new):
            report.line('FAIL', '%s is an edited seed with no new migration in %s to bring existing databases into '
                                'line.' % (name, app))
        else:
            report.line('ok', '%s is an edited seed, and a new migration goes with it.' % name)
    for name in sorted(missing):
        report.line('FAIL', '%s was already committed and is gone.' % name)
    if not changed and not missing:
        report.line('ok', 'No committed migration was edited.')
    return bool(changed & set(seed_edits))


def check_models(report, folder):
    """Step 2: every model change has its migration."""
    # makemigrations reads the list of applied migrations, so give it a database with none.
    env = django_env(folder, sqlite_url(folder / 'models.db'))
    result = run_django(['manage.py', 'makemigrations', '--check', '--dry-run', '--settings=scratch_settings'], env)
    if result.returncode == 0:
        report.line('ok', 'Every model change has a migration.')
    elif result.stdout.strip():
        report.line('FAIL', 'A model has changed and no migration says so:\n' + last_lines(result.stdout, 25))
    else:
        report.line('FAIL', 'makemigrations --check stopped:\n' + last_lines(result.stderr))


def compare(report, label, result):
    """Say what the new migrations changed, and what rolling them back did not restore."""
    if result.get('error'):
        report.line('FAIL', '%s: it failed while %s.\n%s' % (label, result['stage'], result['error']))
        return
    before, after, back = (result[key]['tables'] for key in ('before', 'after', 'rolled_back'))
    changes = ['new table %s (%s rows)' % (t, after[t]['contents'][0]) for t in sorted(set(after) - set(before))]
    changes += ['table %s removed (it had %s rows)' % (t, before[t]['contents'][0])
                for t in sorted(set(before) - set(after))]
    for table in sorted(set(before) & set(after)):
        had, has = before[table], after[table]
        notes = []
        if had['structure'] != has['structure']:
            notes.append('columns or constraints changed')
        if had['contents'][0] != has['contents'][0]:
            notes.append('%s rows became %s' % (had['contents'][0], has['contents'][0]))
        elif had['contents'] != has['contents'] and had['structure'] == has['structure']:
            notes.append('some rows changed')
        if notes:
            changes.append('%s: %s' % (table, ', '.join(notes)))
    had, has = set(result['before']['groups']), set(result['after']['groups'])
    changes += ['%s gained' % g for g in sorted(has - had)] + ['%s lost' % g for g in sorted(had - has)]
    report.line('ok', '%s: forward, back and forward again (%ss forward).%s\n%s' % (
        label, result['seconds'],
        ' Your copy already had it, so it was rolled back first.' if result['had_it'] else '',
        '\n'.join(changes) or 'It changed no table, row or group.'))

    wrong = ['%s is %s' % (t, 'missing' if t in before else 'still there') for t in sorted(set(before) ^ set(back))]
    wrong += ['%s has different columns or constraints' % t for t in sorted(set(before) & set(back))
              if before[t]['structure'] != back[t]['structure']]
    if wrong:
        report.line('FAIL', '%s: rolling back did not restore every table.\n%s' % (label, '\n'.join(wrong)))
    differ = ['%s: %s rows before, %s after rolling back%s' % (
        t, before[t]['contents'][0], back[t]['contents'][0],
        '' if before[t]['contents'][0] != back[t]['contents'][0] else ', some with other values')
        for t in sorted(set(before) & set(back))
        if before[t]['structure'] == back[t]['structure'] and before[t]['contents'] != back[t]['contents']]
    if result['before']['groups'] != result['rolled_back']['groups']:
        differ.append('what some groups may do')
    if differ:
        report.line('WARN', '%s: rolling back left these different. Make sure that is meant.\n%s' % (
            label, '\n'.join(differ)))


def work(folder, env, command, *arguments, code_root=ROOT):
    """Run migration_worker and return what it wrote."""
    out = folder / ('%s.json' % secrets.token_hex(4))
    result = run_django([HERE / 'migration_worker.py', command, out, *arguments], env, code_root)
    if result.returncode:
        raise CheckError(last_lines(result.stderr))
    return json.loads(out.read_text(encoding='utf8'))


def check_seed(report, folder, ref):
    """Step 4: an install that ran the old seed ends up with the same rows as a new one."""
    old_code = folder / 'old-code'
    old_code.mkdir()

    archive = subprocess.run(['git', 'archive', ref], cwd=ROOT, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(old_code, filter='data')
    existing, fresh = sqlite_url(folder / 'existing.db'), sqlite_url(folder / 'fresh.db')
    work(folder, django_env(folder, existing, old_code), 'rows', code_root=old_code)
    upgraded = work(folder, django_env(folder, existing), 'rows')
    new = work(folder, django_env(folder, fresh), 'rows')
    differences = []
    for table in sorted(set(upgraded) | set(new)):
        theirs, ours = upgraded.get(table, {}), new.get(table, {})
        differences += ['%s, only on an existing install: %s' % (table, row)
                        for row in sorted(theirs) if theirs[row] > ours.get(row, 0)]
        differences += ['%s, only on a new install: %s' % (table, row)
                        for row in sorted(ours) if ours[row] > theirs.get(row, 0)]
    if differences:
        report.line('FAIL', 'An existing install and a new one end up with different rows.\n%s%s' % (
            '\n'.join(differences[:20]),
            '\nand %s more' % (len(differences) - 20) if len(differences) > 20 else ''))
    else:
        report.line('ok', 'An existing install and a new one end up with the same rows. Links between rows and dates '
                          'are not compared.')


@contextlib.contextmanager
def mysql_copy(address, copy):
    """A MySQL database of our own, empty or copied from the one in the address, dropped afterwards. Gives its URL."""
    try:
        import MySQLdb
    except ImportError:
        raise CheckError('The MySQL driver is not installed. See the top of this file for the command that brings it '
                         'along.')
    parts = urlsplit(address)
    if parts.scheme != 'mysql' or parts.hostname not in ('127.0.0.1', 'localhost'):
        raise CheckError('--mysql takes mysql://user:password@127.0.0.1:port/database, on this machine only.')
    source = parts.path.strip('/')
    name = MYSQL_PREFIX + secrets.token_hex(4)
    try:
        link = MySQLdb.connect(host=parts.hostname, port=parts.port or 3306, user=unquote(parts.username or 'root'),
                               password=unquote(parts.password or ''), charset='utf8mb4')
    except MySQLdb.Error as error:
        raise CheckError('Could not connect to MySQL: %s' % error)
    cursor = link.cursor()
    charset, collation = 'utf8mb4', 'utf8mb4_general_ci'
    if source:
        cursor.execute('SELECT default_character_set_name, default_collation_name FROM information_schema.schemata '
                       'WHERE schema_name = %s', [source])
        found = cursor.fetchone()
        if not found:
            link.close()
            raise CheckError('There is no MySQL database called %s.' % source)
        charset, collation = found
    cursor.execute('CREATE DATABASE `%s` CHARACTER SET %s COLLATE %s' % (name, charset, collation))
    try:
        if copy:
            cursor.execute("SET SESSION sql_mode = 'NO_AUTO_VALUE_ON_ZERO', foreign_key_checks = 0")
            cursor.execute("SELECT table_name FROM information_schema.tables "
                           "WHERE table_schema = %s AND table_type = 'BASE TABLE'", [source])
            tables = [row[0] for row in cursor.fetchall()]
            cursor.execute('USE `%s`' % name)
            for table in tables:
                cursor.execute('SHOW CREATE TABLE `%s`.`%s`' % (source, table))
                cursor.execute(cursor.fetchone()[1])
                cursor.execute('INSERT INTO `%s` SELECT * FROM `%s`.`%s`' % (table, source, table))
            link.commit()
        yield parts._replace(path='/' + name).geturl()
    finally:
        # A check that ran for long may have lost this connection.
        link.close()
        link = MySQLdb.connect(host=parts.hostname, port=parts.port or 3306, user=unquote(parts.username or 'root'),
                               password=unquote(parts.password or ''))
        link.cursor().execute('DROP DATABASE `%s`' % name)
        link.close()


def check_roundtrips(report, folder, options, new):
    """Step 3, on each kind of database there is."""
    empty = work(folder, django_env(folder, sqlite_url(folder / 'empty.db')), 'roundtrip', *new)
    compare(report, 'Empty SQLite', empty)
    for name in empty['mixed']:
        report.line('WARN', '%s changes both tables and rows. MySQL can\'t undo the table half if the rows fail, so '
                            'split it in two.' % name)
    source = options.db or default_database()
    if source:
        copy_sqlite(source, folder / 'copy.db')
        compare(report, 'Copy of your SQLite database',
                work(folder, django_env(folder, sqlite_url(folder / 'copy.db')), 'roundtrip', *new))
    else:
        report.line('NOT RUN', 'On a copy of real rows: there is no runtime/lnldb.db, and no --db was given.')
    if not options.mysql:
        report.line('NOT RUN', 'On MySQL, which production runs. Not finished until this passes; see --mysql.')
        return
    kinds = [('Empty MySQL', False)]
    if urlsplit(options.mysql).path.strip('/'):
        kinds.append(('Copy of the MySQL database', True))
    else:
        report.line('NOT RUN', 'On a copy of a MySQL database: --mysql names none.')
    for label, copy in kinds:
        with mysql_copy(options.mysql, copy) as url:
            compare(report, label, work(folder, django_env(folder, url), 'roundtrip', *new))


def main():
    """Read the command line and run the checks. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('names', nargs='*', help='migrations to check, such as finance.0022. Uncommitted ones if none')
    parser.add_argument('--base', default='HEAD', help='check everything added since this branch or commit')
    parser.add_argument('--seed-edit', action='append', default=[], metavar='NAME',
                        help='a committed seed you edited on purpose, such as finance.0002')
    parser.add_argument('--db', type=Path, help='the SQLite file to copy, in place of runtime/lnldb.db')
    parser.add_argument('--mysql', metavar='URL', help='a MySQL server on this machine, with a database to copy')
    options = parser.parse_args()

    report = Report()
    here = migrations_here()
    # Compare with where the branch left the base, so work merged into the base since then is not counted as missing.
    base = git('merge-base', options.base, 'HEAD').strip()
    new = full_names(options.names, here) or sorted(set(here) - set(migrations_at(base)))
    seed_edited = check_edits(report, {base, 'HEAD'}, full_names(options.seed_edit, here), new)
    with scratch_folder() as folder:
        check_models(report, folder)
        if new:
            print('\nChecking ' + ', '.join(new))
            check_roundtrips(report, folder, options, new)
        else:
            print('\nThere is no new migration to check. Name one, or give --base.')
        if seed_edited:
            check_seed(report, folder, base)
    print('\n' + ('Something failed.' if report.failed else 'Nothing that ran failed.'))
    return 1 if report.failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except CheckError as error:
        sys.exit(str(error))
