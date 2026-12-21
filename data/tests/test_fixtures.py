"""The fixture files a new database is given still load."""
from glob import glob

from django.core import management
from django.test import TestCase
from io import StringIO


class FixtureTestCase(TestCase):
    def test_all(self):
        null = StringIO()
        for fixture_file in glob("fixtures/*.json"):
            management.call_command('loaddata', fixture_file, stdout=null)
