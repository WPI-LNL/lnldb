"""
Move your finance work from one SQLite database into a fresh production copy.

Your work is the finance app's own rows: imported Workday lines, entries,
encumbrances, funding requests, projects, checkpoints, and the reference data
you edited (settings, revenue sources, ...). Two kinds of link in it point
outside finance and mean nothing in another database as they stand:

* **Events.** Your events were imported by ``import_real_events``, so each
  local event number is not production's. Each one's ``internal_notes`` holds
  ``[lnldb-import:real-events] id=<production id>``, which is the translation.
  An event without it (made by hand) is matched by exact name, but only when
  the copy has exactly one event of that name.
* **Users.** Every user link is pointed at one account in the copy
  (``--user``), created as a local superuser if it does not exist.

Anything else outside finance that a row links to stops the move with a list,
rather than being guessed. Bills, multi-bills and their emails and charges are
not moved: the copy has production's real ones, and local ones are tests.
Service colours are not moved either: the copy's are seeded against
production's service categories.

The rows in the copy that your work replaces (the seeded reference data) are
deleted first, and everything is loaded in one transaction: it all lands or
none of it does. It then checks row counts and every linked event's name.

Run it from the lnldb folder (finance branch, migrated on both files):

    python <lnldb>/tools/devdata/move_finance_work.py runtime/lnldb.db \
        runtime/prod-copy.db --user treasurer
"""
import atexit
import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter

parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
parser.add_argument('source', help='SQLite file holding your finance work')
parser.add_argument('target', help='SQLite production copy to move it into')
parser.add_argument('--user', default='treasurer', help='Account to credit the work to')
args = parser.parse_args()

source = os.path.abspath(args.source).replace('\\', '/')
target = os.path.abspath(args.target).replace('\\', '/')
if source == target:
    sys.exit('Source and target are the same file.')
if os.path.basename(target) == 'lnldb.db':
    sys.exit('The target is your everyday database. Name the copy instead.')

sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')
os.environ['DATABASE_URL'] = 'sqlite:///' + target

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402

from events.models import BaseEvent  # noqa: E402

NOT_MOVED = {'finance.billing', 'finance.multibilling', 'finance.multibillingcharge',
             'finance.billingemail', 'finance.multibillingemail', 'finance.servicecolor'}
MARKER = re.compile(r'\[lnldb-import:real-events\] id=(\d+)')
User = get_user_model()

# -- 1. export ---------------------------------------------------------------
moved_models = [m for m in apps.get_app_config('finance').get_models()
                if m._meta.label_lower not in NOT_MOVED]
export = os.path.join(tempfile.gettempdir(), 'finance-work.json')
# It holds real ledger rows, so it goes however the script ends
atexit.register(lambda: os.path.exists(export) and os.remove(export))
env = dict(os.environ, DATABASE_URL='sqlite:///' + source, PYTHONUTF8='1')
labels = [m._meta.label for m in moved_models]
subprocess.run([sys.executable, 'manage.py', 'dumpdata', '-o', export, *labels], check=True, env=env,
               stdout=subprocess.DEVNULL)
with open(export, encoding='utf-8') as handle:
    rows = json.load(handle)
source_counts = Counter(row['model'] for row in rows)

# -- 2. translate links ------------------------------------------------------
src = sqlite3.connect(source)
event_map, unmatched = {}, []


def event_in_target(local_id):
    """ The copy's id for a local event, by its production id or else its unique name. """
    if local_id in event_map:
        return event_map[local_id]
    name, notes = src.execute('SELECT event_name, internal_notes FROM events_baseevent '
                              'WHERE id = ?', (local_id,)).fetchone()
    found = MARKER.search(notes or '')
    if found and BaseEvent.objects.non_polymorphic().filter(pk=int(found.group(1))).exists():
        event_map[local_id] = int(found.group(1))
    else:
        same = list(BaseEvent.objects.non_polymorphic().filter(event_name=name)
                    .values_list('pk', flat=True))
        if len(same) == 1:
            event_map[local_id] = same[0]
            print('Matched hand-made event %d "%s" to the copy\'s event %d by name.'
                  % (local_id, name, same[0]))
        else:
            unmatched.append((local_id, name, len(same)))
            event_map[local_id] = None
    return event_map[local_id]


user = User.objects.filter(username=args.user).first()
if user is None:
    user = User.objects.create(username=args.user, is_superuser=True, is_staff=True,
                               first_name='Local', last_name='Treasurer')
    user.set_unusable_password()
    user.save()
    print('Created local superuser "%s" (no password yet).' % args.user)

problems = []
for row in rows:
    model = apps.get_model(row['model'])
    for name, value in row['fields'].items():
        field = model._meta.get_field(name)
        if not field.is_relation or value in (None, []):
            continue
        related = field.related_model._meta
        values = value if field.many_to_many else [value]
        if related.app_label == 'finance' and related.label_lower not in NOT_MOVED:
            continue
        if field.related_model is User:
            new = [user.pk for _ in values]
        elif issubclass(field.related_model, BaseEvent):
            new = [event_in_target(v) for v in values]
        else:
            problems.append('%s %s.%s -> %s %s' % (row['model'], row['pk'], name,
                                                   related.label, value))
            continue
        row['fields'][name] = new if field.many_to_many else new[0]

if unmatched:
    for local_id, name, count in unmatched:
        print('Event %d "%s" has no production id and %d events of that name in the copy.'
              % (local_id, name, count))
if problems:
    print('These links point at things this script will not guess:')
    for problem in problems:
        print('   ' + problem)
if unmatched or problems:
    sys.exit('Nothing was changed in %s.' % target)

with open(export, 'w', encoding='utf-8') as handle:
    json.dump(rows, handle)

# -- 3. replace and load -----------------------------------------------------
with transaction.atomic():
    with connection.cursor() as cursor:
        for model in reversed(moved_models):
            cursor.execute('DELETE FROM "%s"' % model._meta.db_table)
    call_command('loaddata', export, verbosity=0)

# -- 4. check ----------------------------------------------------------------
bad = 0
for model in moved_models:
    label = model._meta.label_lower
    if model.objects.count() != source_counts.get(label, 0):
        bad += 1
        print('COUNT MISMATCH %s: %d in source, %d now'
              % (label, source_counts.get(label, 0), model.objects.count()))
renamed = 0
for local_id, copy_id in event_map.items():
    local_name = src.execute('SELECT event_name FROM events_baseevent WHERE id = ?',
                             (local_id,)).fetchone()[0]
    copy_name = BaseEvent.objects.non_polymorphic().get(pk=copy_id).event_name
    if local_name != copy_name:
        renamed += 1
        print('Event renamed since import: "%s" is now "%s".' % (local_name, copy_name))
print('Moved %d rows of %d models; %d events relinked, %d renamed; %d count mismatches.'
      % (len(rows), len(source_counts), len(event_map), renamed, bad))
