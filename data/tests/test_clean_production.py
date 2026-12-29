"""The one-time clean-up of production's old rows (``manage.py clean_production``)."""
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.test import TestCase

from events.tests.generators import OrgFactory
from members.models import TrainingType


def run(*args):
    out = StringIO()
    call_command('clean_production', *args, stdout=out)
    return out.getvalue()


def codenames(group):
    return set(group.permissions.values_list('codename', flat=True))


class CleanProductionTests(TestCase):
    def setUp(self):
        self.officer = Group.objects.create(name='Officer')
        self.officer.permissions.add(*Permission.objects.filter(codename__in=('add_officer', 'change_officer')))
        self.avp = Group.objects.create(name='AVP')
        self.avp.permissions.add(*Permission.objects.filter(codename__in=('bill_event', 'review_event', 'view_billing')))
        gone = ContentType.objects.create(app_label='spotify', model='songrequest')
        self.removed = Permission.objects.create(content_type=gone, codename='approve_song_request', name='Approve')
        self.undeclared = Permission.objects.create(content_type=ContentType.objects.get(app_label='events',
                                                                                          model='baseevent'),
                                                    codename='event_images', name='Images')
        self.officer.permissions.add(self.removed, self.undeclared)
        self.person = get_user_model().objects.create(username='someone')
        self.person.user_permissions.add(self.removed)
        Group.objects.create(name='test').permissions.add(self.removed)
        self.placeholder = TrainingType.objects.create(name='Sample Training', description='[a description goes here]')
        self.client_org = OrgFactory()
        mysql = connection.vendor == 'mysql'
        with connection.cursor() as cursor:
            # MySQL checks a link at once, so the broken one goes in with the checks off.
            if mysql:
                cursor.execute('SET FOREIGN_KEY_CHECKS = 0')
            cursor.execute('INSERT INTO events_organization_associated_users (organization_id, user_id) VALUES (%s, %s)',
                           [self.client_org.pk + 1000, self.person.pk])
            if mysql:
                cursor.execute('SET FOREIGN_KEY_CHECKS = 1')
            # Making or dropping a table on MySQL commits the test's transaction, so only SQLite tries the old tables.
            if not mysql:
                cursor.execute('CREATE TABLE south_migrationhistory (id integer)')
        # Django checks every link as a test ends, so the broken one must go even where the command didn't run.
        self.addCleanup(self.unlink)

    def unlink(self):
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM events_organization_associated_users WHERE organization_id = %s',
                           [self.client_org.pk + 1000])

    def test_printing_changes_nothing(self):
        said = run()
        self.assertIn('Officer loses 1 grant: accounts.add_officer', said)
        self.assertIn('add_officer', codenames(self.officer))
        self.assertTrue(Permission.objects.filter(pk=self.removed.pk).exists())
        self.assertTrue(Group.objects.filter(name='test').exists())
        if connection.vendor != 'mysql':
            self.assertIn('Table south_migrationhistory', said)
            self.assertIn('south_migrationhistory', connection.introspection.table_names())

    def test_applying_takes_what_the_branch_takes_away(self):
        run('--apply')
        self.assertEqual(codenames(self.officer), {'change_officer'})
        self.assertEqual(codenames(self.avp), {'review_event'})
        self.assertFalse(Permission.objects.filter(pk__in=[self.removed.pk, self.undeclared.pk]).exists())
        self.assertTrue(ContentType.objects.filter(app_label='spotify', model='songrequest').exists(),
                        "a removed model's content type stays, so its history can be read")
        self.assertFalse(self.person.user_permissions.exists())
        self.assertFalse(Group.objects.filter(name='test').exists())
        self.placeholder.refresh_from_db()
        self.assertEqual(self.placeholder.description, '')
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM events_organization_associated_users')
            self.assertEqual(cursor.fetchone()[0], 0)
        self.assertNotIn('south_migrationhistory', connection.introspection.table_names())

    def test_a_second_run_finds_nothing(self):
        run('--apply')
        said = run('--apply')
        self.assertEqual(said.strip(), 'Changing the database.')
