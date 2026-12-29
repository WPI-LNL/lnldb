"""The fixture files a new database is given still load."""
from glob import glob

from django.contrib.auth.models import Permission
from django.core import management
from django.db.models import Q
from django.test import TestCase
from io import StringIO


def avp_permissions():
    """What the AVP group holds, as the reference files give it (``accounts/reference.json``). The tests don't load
    the group: a new database needs none for an elected office."""
    from data.reference import entries
    named = Q(pk__in=[])
    for entry in entries(models=['auth.group']):
        for row in entry['rows']:
            if row['name'] == 'AVP':
                for name in row['permissions']:
                    app, codename = name.split('.')
                    named |= Q(content_type__app_label=app, codename=codename)
    return Permission.objects.filter(named)


class FixtureTestCase(TestCase):
    def test_every_fixture_loads_and_officers_hold_what_the_avp_does(self):
        null = StringIO()
        for fixture_file in glob("fixtures/*.json"):
            management.call_command('loaddata', fixture_file, stdout=null)
        # What accounts/reference.json gives the Officer group, the fixture gives it too
        officers = Permission.objects.filter(group__name='Officer', content_type__app_label='events')
        self.assertFalse(avp_permissions().exclude(group__name='Officer'), "Officers can do whatever the AVP can")
        self.assertEqual(officers.filter(content_type__model__in=('term', 'calendarnote')).exclude(
            codename__startswith='view').count(), 6)
