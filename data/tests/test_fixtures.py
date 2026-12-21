"""The fixture files a new database is given still load."""
from glob import glob

from django.contrib.auth.models import Permission
from django.core import management
from django.test import TestCase
from io import StringIO


class FixtureTestCase(TestCase):
    def test_all(self):
        null = StringIO()
        for fixture_file in glob("fixtures/*.json"):
            management.call_command('loaddata', fixture_file, stdout=null)
        # What the migrations give an Officer group that is already there, a new install gets here
        officers = Permission.objects.filter(group__name='Officer', content_type__app_label='events')
        self.assertEqual(officers.filter(content_type__model__in=('term', 'calendarnote')).exclude(
            codename__startswith='view').count(), 6)
