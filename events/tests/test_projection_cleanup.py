"""The one-off projection cleanup (events/management/commands/projection_cleanup.py). Delete with the command."""
import csv
import datetime
import io
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import reversion
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from reversion.models import Version

from events.models import Category, EventKind, EventSubtype, Lighting, ServiceInstance

from events.management.commands.projection_cleanup import services_of

from .generators import Event2019Factory, EventFactory, OrgFactory, ServiceFactory


class ProjectionCleanupTests(TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.file = str(self.dir / 'events.csv')
        self.film = EventKind.for_purpose(EventKind.Purpose.FILM)
        projector = ServiceFactory.create(category=Category.objects.create(name='Projection', is_projection=True))
        self.quad, self.talk, self.later = (Event2019Factory.create(event_name=name) for name in ('Film on the quad',
                                                                                                  'Talk', 'Changed'))
        for event in (self.quad, self.talk, self.later):
            ServiceInstance.objects.create(event=event, service=projector)
        self.plain = Event2019Factory.create(event_name='No projector')
        self.already = Event2019Factory.create(event_name='A film', kind=self.film)
        ServiceInstance.objects.create(event=self.already, service=projector)

    def run_command(self, *args):
        out = io.StringIO()
        call_command('projection_cleanup', *args, stdout=out)
        return out.getvalue()

    def rows(self):
        with open(self.file, newline='') as given:
            return list(csv.DictReader(given))

    def mark(self, *names):
        rows = self.rows()
        for row in rows:
            row['move'] = 'x' if row['name'] in names else ''
        with open(self.file, 'w', newline='') as out:
            writer = csv.DictWriter(out, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_the_list_has_only_events_that_book_projection(self):
        self.run_command('list', self.file)
        self.assertEqual([row['name'] for row in self.rows()], ['Film on the quad', 'Talk', 'Changed'])
        self.assertTrue(all(row['move'] == '' for row in self.rows()))

    def test_names_are_text_in_a_spreadsheet(self):
        self.talk.event_name = '=1+1'
        self.talk.billing_org = OrgFactory.create(name='@Example')
        self.talk.save()
        self.run_command('list', self.file)
        self.assertEqual((self.rows()[1]['name'], self.rows()[1]['client']), ("'=1+1", "'@Example"))

    def test_an_evening_event_is_listed_on_its_own_day(self):
        evening = timezone.make_aware(datetime.datetime(2026, 1, 9, 21))
        type(self.quad).objects.filter(pk=self.quad.pk).update(datetime_start=evening)
        self.run_command('list', self.file)
        self.assertEqual(self.rows()[0]['date'], '2026-01-09')

    def test_only_marked_unchanged_events_move(self):
        self.run_command('list', self.file)
        self.mark('Talk', 'Changed')
        with reversion.create_revision():
            self.later.event_name = 'Changed'
            self.later.save()
        said = self.run_command('move', self.file, '--yes')
        self.assertIn('Changed (%d): changed since the list was made' % self.later.pk, said)
        for event, kind in ((self.talk, self.film), (self.quad, self.quad.kind), (self.later, self.later.kind)):
            event.refresh_from_db()
            self.assertEqual(event.kind, kind)
        self.assertIn('projection cleanup', Version.objects.get_for_object(self.talk).first().revision.comment)

    def test_nothing_moves_without_yes(self):
        self.run_command('list', self.file)
        self.mark('Talk')
        with mock.patch('builtins.input', return_value='no'):
            self.assertIn('Nothing moved.', self.run_command('move', self.file))
        self.talk.refresh_from_db()
        self.assertNotEqual(self.talk.kind, self.film)

    def test_a_moved_event_drops_its_old_kinds_sub_type(self):
        self.talk.subtype = EventSubtype.objects.create(kind=self.talk.kind, name='Lecture')
        self.talk.save()
        self.run_command('list', self.file)
        self.mark('Talk')
        self.run_command('move', self.file, '--yes')
        self.talk.refresh_from_db()
        self.assertEqual((self.talk.kind, self.talk.subtype), (self.film, None))

    def test_a_list_saved_by_excel_is_read(self):
        self.run_command('list', self.file)
        self.mark('Talk')
        text = Path(self.file).read_text(encoding='utf-8-sig')
        Path(self.file).write_text(text, encoding='utf-8-sig')  # Excel's "CSV UTF-8" starts with a byte order mark
        self.run_command('move', self.file, '--yes')
        self.talk.refresh_from_db()
        self.assertEqual(self.talk.kind, self.film)

    def test_a_2012_event_lists_the_kinds_of_service_it_books(self):
        lighting = Category.objects.create(name="Lighting")
        level = Lighting.objects.create(longname="Big lighting", base_cost=1, category=lighting)
        self.assertEqual(services_of(EventFactory.create(lighting=level)), "Lighting")


class ProjectionCleanupListTests(TestCase):
    def test_a_name_the_machine_has_no_letters_for(self):
        projector = ServiceFactory.create(category=Category.objects.create(name='Projection', is_projection=True))
        event = Event2019Factory.create(event_name='Amélie 天気の子')
        ServiceInstance.objects.create(event=event, service=projector)
        with tempfile.TemporaryDirectory() as folder:
            file = os.path.join(folder, 'events.csv')
            call_command('projection_cleanup', 'list', file, stdout=io.StringIO())
            with open(file, encoding='utf-8-sig', newline='') as given:
                self.assertEqual([row['name'] for row in csv.DictReader(given)], ['Amélie 天気の子'])
