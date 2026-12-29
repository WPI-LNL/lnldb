"""Write a fingerprint of a database, or compare two, to check that collapsed migrations give what the old ones gave.

For every table it records the row count, the column names and, per column, a digest of its values taken without
regard to row order. It writes no values, only counts and digests, so its output can be read without seeing the
data. Two fingerprints are compared column by column, which says which column of which table came out differently.

Run it inside the project with the database's settings, as with any manage.py command:

    python manage.py shell -c "exec(open('tools/devdata/fingerprint.py').read()); write('runtime/before.json')"
    python tools/devdata/fingerprint.py compare runtime/before.json runtime/after.json

Values a migration fills with the time it ran (a creation date, say) differ between two runs, and so do ids given to
new rows. The comparison lists them like any other difference, for a person to judge.
"""
import hashlib
import json
import sys


def _digest(values):
    total = 0
    for value in values:
        total ^= int.from_bytes(hashlib.blake2b(repr(value).encode(), digest_size=8).digest(), 'big')
    return '%016x' % total


def write(path):
    from django.db import connection
    out = {}
    with connection.cursor() as cursor:
        for table in sorted(connection.introspection.table_names(cursor)):
            columns = [c.name for c in connection.introspection.get_table_description(cursor, table)]
            quoted = connection.ops.quote_name(table)
            cursor.execute('SELECT COUNT(*) FROM %s' % quoted)
            count = cursor.fetchone()[0]
            digests = {}
            for column in columns:
                cursor.execute('SELECT %s FROM %s' % (connection.ops.quote_name(column), quoted))
                digests[column] = _digest(row[0] for row in cursor.fetchall())
            out[table] = {'rows': count, 'columns': digests}
    with open(path, 'w') as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print('Wrote %s: %d tables.' % (path, len(out)))


def compare(before_path, after_path):
    before, after = json.load(open(before_path)), json.load(open(after_path))
    same = True
    for table in sorted(set(before) | set(after)):
        if table not in after or table not in before:
            print('%s: only in %s' % (table, 'the first' if table in before else 'the second'))
            same = False
            continue
        b, a = before[table], after[table]
        if b['rows'] != a['rows']:
            print('%s: %d rows, then %d' % (table, b['rows'], a['rows']))
            same = False
        for column in sorted(set(b['columns']) | set(a['columns'])):
            if column not in a['columns'] or column not in b['columns']:
                print('%s.%s: only in %s' % (table, column, 'the first' if column in b['columns'] else 'the second'))
                same = False
            elif b['columns'][column] != a['columns'][column]:
                print('%s.%s: values differ' % (table, column))
                same = False
    print('Same.' if same else 'Differences above.')
    return same


if __name__ == '__main__' and len(sys.argv) == 4 and sys.argv[1] == 'compare':
    sys.exit(0 if compare(sys.argv[2], sys.argv[3]) else 1)
