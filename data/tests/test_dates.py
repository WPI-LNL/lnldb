"""Filtering by day (``data/dates.py``)."""
import datetime
import pathlib
import re

from django.test import SimpleTestCase
from django.utils import timezone

from data.dates import midnight


class DayTests(SimpleTestCase):
    def test_a_day_begins_where_lnl_is(self):
        self.assertEqual(midnight(datetime.date(2027, 1, 14)).astimezone(datetime.timezone.utc),
                         datetime.datetime(2027, 1, 14, 5, tzinfo=datetime.timezone.utc))
        self.assertEqual(timezone.localtime(midnight(datetime.date(2027, 7, 4))).hour, 0)

    def test_nothing_filters_a_time_with_a_date_lookup(self):
        """ On a MySQL without its time-zone tables one matches nothing and raises no error, which no SQLite test can show. """
        apps = [pathlib.Path(__file__).resolve().parents[2] / name for name in (
            'accounts', 'api', 'data', 'devices', 'emails', 'events', 'finance', 'meetings', 'members', 'pdfs', 'projection')]
        found = [str(path) for app in apps for path in app.rglob('*.py')
                 if not {'tests', 'migrations'} & set(path.parts) and path.name != 'tests.py'
                 and re.search(r'__date__(gte?|lte?|range|in)\b', path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])
