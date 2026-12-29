"""The reference files and their loader (``data/reference.py``, ``manage.py load_reference``)."""
import importlib.util
import io
import json
import os
import re

from django.contrib.auth.models import Group, Permission
from django.db.models import Q
from django.core.management import call_command
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase

from data.models import ClubDetails
from data.reference import APPS, EVERYWHERE, ROOT, entries, load
from events.models import EventKind


def allow_list():
    spec = importlib.util.spec_from_file_location('export', ROOT / 'tools' / 'devdata' / 'export.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SPECS


def avp_permissions():
    """What the AVP group holds, as the reference files give it (``accounts/reference.json``). The tests don't load
    the group: a new database needs none for an elected office."""
    named = Q(pk__in=[])
    for entry in entries(models=['auth.group']):
        for row in entry['rows']:
            if row['name'] == 'AVP':
                for name in row['permissions']:
                    app, codename = name.split('.')
                    named |= Q(content_type__app_label=app, codename=codename)
    return Permission.objects.filter(named)


class ReferenceTests(TestCase):
    def test_no_migration_makes_reference_rows(self):
        # The test runner looked before it loaded the lists. A migration never seeds: rows go in the reference files.
        from data.test_runner import MADE_BY_MIGRATIONS
        made = json.loads(os.environ.get(MADE_BY_MIGRATIONS, 'null'))
        if made is None:
            self.skipTest('The test database was kept from an earlier run.')
        self.assertEqual(made, [])

    def test_the_test_database_holds_the_everywhere_lists(self):
        out = io.StringIO()
        call_command('load_reference', '--check', '--tests-only', stdout=out)
        self.assertEqual(out.getvalue().strip(), 'Nothing missing or different.')

    def test_loading_twice_adds_nothing(self):
        self.assertFalse(load(tier=EVERYWHERE).counts)
        self.assertTrue(load().counts)
        self.assertFalse(load().counts)
        self.assertFalse(load(check=True).lines)

    def test_a_settings_row_keeps_what_is_set_and_gets_what_is_empty(self):
        ClubDetails.objects.filter(pk=1).update(phone='555-0100', care_of='')
        load(tier=EVERYWHERE)
        club = ClubDetails.objects.get(pk=1)
        self.assertEqual(club.phone, '555-0100')
        self.assertTrue(club.care_of)

    def test_it_works_with_a_migrations_models(self):
        EventKind.objects.filter(name='Placeholder').delete()
        Permission.objects.filter(codename='use_radio').delete()
        state = MigrationLoader(connection).project_state()
        load(apps=state.apps, models=['events.eventkind', 'auth.group'], tier=EVERYWHERE)
        self.assertTrue(EventKind.objects.filter(name='Placeholder').exists())
        self.assertTrue(Group.objects.get(name='Repeater Manager').permissions.filter(codename='use_radio').exists())

    def test_the_files_hold_only_the_allow_list_and_no_address_or_price(self):
        # The club's own addresses (the defaults of its details) are in the letters and are public.
        club = {field.default for field in ClubDetails._meta.fields if field.name.endswith('email')}
        allowed = {}
        for spec in allow_list():
            allowed.setdefault(spec.model, set()).update(spec.fields or ['*'])
        for app in APPS:
            path = ROOT / app / 'reference.json'
            if path.exists():
                text = path.read_text(encoding='utf-8')
                self.assertLessEqual(set(re.findall(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', text)), club, path)
        for entry in entries():
            self.assertIn(entry['model'], allowed)
            for row in entry['rows']:
                for name in row:
                    if re.search(r'(^|_)(price|cost)(_|$)', name):
                        self.assertEqual(float(row[name]), 0, entry['model'])
                    elif '*' not in allowed[entry['model']]:
                        self.assertIn(name, allowed[entry['model']] | {'pk'}, entry['model'])

    def test_officers_hold_what_the_avp_does(self):
        load(models=['auth.group'])
        officers = Permission.objects.filter(group__name='Officer', content_type__app_label='events')
        self.assertFalse(avp_permissions().exclude(group__name='Officer'), "Officers can do whatever the AVP can")
        self.assertEqual(officers.filter(content_type__model__in=('term', 'calendarnote')).exclude(
            codename__startswith='view').count(), 6)
