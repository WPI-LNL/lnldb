"""The half of check_migration that runs inside Django, on one scratch database.

check_migration runs it in its own process, once per database, and reads the JSON file it writes.

    migration_worker.py roundtrip <out.json> finance.0022_example ...
    migration_worker.py rows <out.json>
"""
import datetime
import hashlib
import json
import sys
import time
import traceback
from collections import Counter

import django

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection, migrations  # noqa: E402
from django.db.migrations.exceptions import IrreversibleError  # noqa: E402
from django.db.migrations.executor import MigrationExecutor  # noqa: E402

# Tables Django and the site keep for themselves. They change on every migrate and hold none of the club's data.
BOOKKEEPING = {'django_migrations', 'django_content_type', 'django_site', 'auth_permission', 'django_session',
               'watson_searchentry'}
STATE_ONLY = (migrations.AlterModelOptions, migrations.AlterModelManagers)


def club_tables():
    """Every table except the bookkeeping ones."""
    return sorted(set(connection.introspection.table_names()) - BOOKKEEPING)


def structure(table):
    """A table's columns and constraints, in a form that doesn't depend on their order or generated names."""
    with connection.cursor() as cursor:
        columns = {c.name: [str(c.type_code), bool(c.null_ok), str(c.internal_size)]
                   for c in connection.introspection.get_table_description(cursor, table)}
        constraints = connection.introspection.get_constraints(cursor, table).values()
    return {'columns': columns, 'constraints': sorted(
        json.dumps([c['columns'], c['primary_key'], c['unique'], c['foreign_key'], c['check'], c['index']])
        for c in constraints)}


def contents(table, columns):
    """How many rows a table has, and a number that changes when any of them does."""
    quote = connection.ops.quote_name
    count = total = 0
    with connection.cursor() as cursor:
        cursor.execute('SELECT %s FROM %s' % (', '.join(quote(c) for c in sorted(columns)), quote(table)))
        for row in cursor.fetchall():
            count += 1
            total += int.from_bytes(hashlib.blake2b(repr(row).encode(), digest_size=8).digest(), 'big')
    return [count, total % 2 ** 64]


def group_permissions():
    """What each group may do, as "group: app.permission"."""
    with connection.cursor() as cursor:
        cursor.execute('SELECT g.name, c.app_label, p.codename FROM auth_group_permissions gp '
                       'JOIN auth_group g ON g.id = gp.group_id JOIN auth_permission p ON p.id = gp.permission_id '
                       'JOIN django_content_type c ON c.id = p.content_type_id')
        return sorted('%s: %s.%s' % row for row in cursor.fetchall())


def snapshot():
    """The state of the whole database, for comparing with another."""
    tables = {}
    for table in club_tables():
        shape = structure(table)
        tables[table] = {'structure': shape, 'contents': contents(table, shape['columns'])}
    return {'tables': tables, 'groups': group_permissions()}


def last_kept(graph, app, undone):
    """The newest migration of an app that is not being undone, as (app, name). The name is None when all of them are."""
    kept = {key for key in graph.nodes if key[0] == app and key not in undone}
    leaves = [key for key in kept if not any(child.key in kept for child in graph.node_map[key].children)]
    if len(leaves) > 1:
        raise SystemExit('%s has more than one last migration: %s. Run makemigrations --merge.' % (app, leaves))
    return leaves[0] if leaves else (app, None)


def migrate_back(undone):
    """Undo the given migrations, where they are applied. Returns whether any were."""
    executor = MigrationExecutor(connection)
    graph = executor.loader.graph
    applied = undone & set(executor.loader.applied_migrations)
    if applied:
        # Undo exactly these, newest first. Migrating to the newest kept migration would leave the other side of a
        # merge migration applied, since Django only undoes what comes after the target.
        order = dict.fromkeys(key for leaf in graph.leaf_nodes() for key in graph.forwards_plan(leaf) if key in applied)
        executor.migrate([], plan=[(graph.nodes[key], True) for key in reversed(order)])
    return bool(applied)


def migrate_to_before(undone):
    """Apply every migration except the given ones and those that build on them."""
    executor = MigrationExecutor(connection)
    graph = executor.loader.graph
    targets = [last_kept(graph, app, undone) for app in sorted({key[0] for key in graph.nodes})]
    executor.migrate([target for target in targets if target[1]])


def mixes_tables_and_rows(migration):
    """Whether one migration changes both tables and rows."""
    data = any(isinstance(op, (migrations.RunPython, migrations.RunSQL)) for op in migration.operations)
    tables = any(not isinstance(op, (migrations.RunPython, migrations.RunSQL, *STATE_ONLY))
                 for op in migration.operations)
    return data and tables


def explain(error):
    """What went wrong, first cause first, with the lines of our own code it went through."""
    chain = []
    while error is not None:
        chain.insert(0, error)
        error = error.__cause__ or error.__context__
    lines = list(dict.fromkeys('%s: %s' % (type(e).__name__, e) for e in chain))
    ours = [frame for e in chain for frame in traceback.extract_tb(e.__traceback__)
            if 'site-packages' not in frame.filename and frame.filename != __file__]
    return '\n'.join(lines + list(dict.fromkeys('at %s:%s' % (f.filename, f.lineno) for f in ours)))


def roundtrip(names):
    """Go to just before the new migrations, then forward, back and forward again, with a snapshot at each stop."""
    graph = MigrationExecutor(connection).loader.graph
    new = {tuple(name.split('.', 1)) for name in names}
    missing = sorted('.'.join(key) for key in new - set(graph.nodes))
    if missing:
        raise SystemExit('No such migration: %s' % ', '.join(missing))
    undone = {key for target in new for key in graph.backwards_plan(target)}
    result = {'vendor': connection.vendor, 'stage': 'undoing it where the copy already had it',
              'mixed': sorted('.'.join(key) for key in new if mixes_tables_and_rows(graph.nodes[key]))}
    try:
        result['had_it'] = migrate_back(undone)
        result['stage'] = 'reaching the migration before it'
        migrate_to_before(undone)
        result['before'] = snapshot()
        result['stage'] = 'going forward'
        started = time.monotonic()
        call_command('migrate', verbosity=0, interactive=False)
        result['seconds'] = round(time.monotonic() - started, 1)
        connection.check_constraints()
        result['after'] = snapshot()
        result['stage'] = 'rolling back'
        migrate_back(undone)
        connection.check_constraints()
        result['rolled_back'] = snapshot()
        result['stage'] = 'going forward again after rolling back'
        call_command('migrate', verbosity=0, interactive=False)
        result['stage'] = None
    except IrreversibleError as error:
        result['error'] = 'It has no way back: %s' % error
    except Exception:
        result['error'] = explain(sys.exc_info()[1])
    return result


def rows():
    """Bring the database up to date and list every row, without keys and dates, which differ between installs."""
    call_command('migrate', verbosity=0, interactive=False)
    found = {}
    for table in club_tables():
        with connection.cursor() as cursor:
            cursor.execute('SELECT * FROM %s' % connection.ops.quote_name(table))
            names = [column[0] for column in cursor.description]
            lines = Counter()
            for row in cursor.fetchall():
                lines[', '.join('%s=%r' % (name, value) for name, value in sorted(zip(names, row))
                                if name != 'id' and not name.endswith('_id')
                                and not isinstance(value, (datetime.date, datetime.time)))] += 1
        found[table] = lines
    return found


if __name__ == '__main__':
    command, out, *arguments = sys.argv[1:]
    report = roundtrip(arguments) if command == 'roundtrip' else rows()
    with open(out, 'w', encoding='utf8') as handle:
        json.dump(report, handle)
