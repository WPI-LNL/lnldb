"""The fixture files a new database is given still load."""
from glob import glob
from importlib import import_module

from django.contrib.auth.models import Permission
from django.core import management
from django.db.models import Q
from django.test import TestCase
from io import StringIO


def avp_permissions():
    """What the AVP group holds, as migrations ``events/0104``, ``events/0114`` and ``data/0033`` list it. The group isn't in the
    fixtures: a new database needs none for an elected office."""
    lists = import_module('events.migrations.0104_admin_names_and_officer_permissions')
    named = Q(content_type__app_label='events', codename='manage_hours')
    for app, models in lists.MODELS.items():
        named |= Q(content_type__app_label=app, codename__in=[
            '%s_%s' % (action, model) for model in models for action in lists.ACTIONS])
    for app, models in import_module('data.migrations.0033_officers_edit_every_list').EVENTS_AVP.items():
        named |= Q(content_type__app_label=app, codename__in=[
            '%s_%s' % (action, model) for model, actions in models.items() for action in actions])
    for app, models in import_module('events.migrations.0114_officers_edit_call_questions').MODELS.items():
        named |= Q(content_type__app_label=app, codename__in=[
            '%s_%s' % (action, model) for model, actions in models.items() for action in actions])
    return Permission.objects.filter(named)


class FixtureTestCase(TestCase):
    def test_every_fixture_loads_and_officers_hold_what_the_avp_does(self):
        null = StringIO()
        for fixture_file in glob("fixtures/*.json"):
            management.call_command('loaddata', fixture_file, stdout=null)
        # What the migrations give an Officer group that is already there, a new install gets here
        officers = Permission.objects.filter(group__name='Officer', content_type__app_label='events')
        self.assertFalse(avp_permissions().exclude(group__name='Officer'), "Officers can do whatever the AVP can")
        self.assertEqual(officers.filter(content_type__model__in=('term', 'calendarnote')).exclude(
            codename__startswith='view').count(), 6)
