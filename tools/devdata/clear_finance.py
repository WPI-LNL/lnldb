"""
Empty the finance app's own tables in a SQLite database file, ready to load
your local finance work into it.

A freshly migrated database seeds finance's reference data (categories, funds,
revenue sources, suggestion rules). Your local copy has the same data under
different row numbers, so loading it on top fails on duplicate names. Your
copy is the one to keep, so the seeded rows are removed first.

Only tables named ``finance_*`` are emptied. Bills and multi-bills belong to
finance but keep their ``events_*`` table names, so production's bills are not
touched. Refuses to run on anything but SQLite.

Run it from the lnldb folder (the finance branch), naming the new file:

    python <lnldb>/tools/devdata/clear_finance.py runtime/real.db
"""
import os
import sys

if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
    sys.exit(__doc__)
if os.path.basename(sys.argv[1]) == 'lnldb.db':
    sys.exit('That is your everyday database. Name the new copy instead.')
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')
# Set before Django reads .env, so it wins over any DATABASE_URL there.
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.abspath(sys.argv[1]).replace('\\', '/')

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402


tables = sorted(t for t in connection.introspection.table_names() if t.startswith('finance_'))
with connection.cursor() as cursor:
    cursor.execute('PRAGMA foreign_keys = OFF')
    for table in tables:
        cursor.execute('DELETE FROM "%s"' % table)
    cursor.execute('PRAGMA foreign_keys = ON')
print('Emptied %d finance tables in %s.' % (len(tables), connection.settings_dict['NAME']))
