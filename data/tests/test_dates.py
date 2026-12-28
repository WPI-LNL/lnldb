"""Filtering by day (``data/dates.py``), and the short dates of ``lnldb_tags`` that messages use."""
import datetime
import pathlib
import re

from django.conf import settings
from django.contrib import admin
from django.db.models import DateTimeField
from django.test import SimpleTestCase
from django.utils import timezone

from data.dates import day_end, midnight
from data.templatetags.lnldb_tags import format_range, short_day, short_when


class DayTests(SimpleTestCase):
    def test_a_day_begins_where_lnl_is(self):
        self.assertEqual(midnight(datetime.date(2027, 1, 14)).astimezone(datetime.timezone.utc),
                         datetime.datetime(2027, 1, 14, 5, tzinfo=datetime.timezone.utc))
        self.assertEqual(timezone.localtime(midnight(datetime.date(2027, 7, 4))).hour, 0)

    def test_a_day_ends_where_the_next_begins_and_the_last_day_there_is_still_ends(self):
        day = datetime.date(2027, 3, 14)  # the clocks change, so it is 23 hours long
        self.assertEqual(day_end(day), midnight(datetime.date(2027, 3, 15)))
        self.assertEqual(day_end(datetime.date.max), midnight(datetime.date.max))

    def test_nothing_filters_a_time_with_a_date_lookup(self):
        """ On a MySQL without its time-zone tables one matches nothing and raises no error, which no SQLite test can show. """
        root = pathlib.Path(__file__).resolve().parents[2]
        found = [str(path) for app in [*settings.INSTALLED_APPS, 'helpers'] if (root / app).is_dir()
                 for path in (root / app).rglob('*.py')
                 if not {'tests', 'migrations'} & set(path.parts) and path.name != 'tests.py'
                 and re.search(r'__date(__(gte?|lte?|range|in)\b|\s*=)', path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])

    def test_no_admin_list_steps_through_dates_by_a_time(self):
        """ There Django's date links raise an error as soon as the list holds a row. ``list_filter`` works either way. """
        found = [str(model_admin) for model, model_admin in admin.site._registry.items() if model_admin.date_hierarchy
                 and isinstance(model._meta.get_field(model_admin.date_hierarchy), DateTimeField)]
        self.assertEqual(found, [])


class ShortDateTests(SimpleTestCase):
    def test_a_message_leaves_out_this_year_only(self):
        now = timezone.localtime().replace(month=6, day=9, hour=13, minute=0)
        later = now.replace(year=now.year + 1)
        self.assertEqual(short_when(now), now.strftime('%a, %b 9 · 1:00\u00a0PM'))
        self.assertEqual(short_day(now.date()), now.strftime('%a, %b 9'))
        self.assertIn(str(later.year), short_when(later))
        self.assertIn(str(later.year), format_range(now, later, short=True))  # one year shown means both are
