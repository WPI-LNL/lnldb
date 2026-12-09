"""
Run ``manage.py loaddata`` with the search index paused.

django-watson indexes a model every time one is saved, and loaddata saves rows
one model at a time: an event is saved before the rows its search fields read
from (its subclass, say) exist, so indexing it fails and the whole load stops:

    SearchAdapterError: Could not find a property called 'datetime_nice'
    on either <Event: > ...

The index is not data, so nothing is lost by pausing it. Rebuild it after the
load with ``manage.py buildwatson``.

Run it from the folder of the code whose models match the data, with that
code's virtualenv, passing loaddata's usual arguments:

    python <lnldb>/tools/devdata/loaddata_quiet.py prod-clean.json
"""
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lnldb.settings')

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from watson.search import skip_index_update  # noqa: E402

if __name__ == '__main__':
    with skip_index_update():
        call_command('loaddata', *sys.argv[1:])
