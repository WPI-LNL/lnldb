"""Tests that hold still what the fourth deep review's structure sweep moved in the events rules: what the permission
rules keep on an object, whether a client's survey will go out, how a term is written, the commands that load WPI's
terms and turn the made-up rain locations into rain plans, a group's wanted crew row, the warning for someone called for
parts in different places at once, the copies of an event's files, what a copy's crew are told, and how long a rental's
gear is flagged as not back."""
import datetime
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from events import copying, crew, groups, perms, progress, surveys, terms
from events.management.commands.load_terms import read_days, read_terms
from events.models import (BaseEvent, CalendarNote, EventAttachment, EventGroup, EventKind, EventLocation, PullItem,
                           Term)
from events.states import State

from .generators import (BuildingFactory, EventFactory, Event2019Factory, LocationFactory, OrgFactory,
                         clear_academic_calendar, crew_row)
from .test_crew import Categories, on_now, person
from .test_surveys import past_event

D = datetime.date
UTC = datetime.timezone.utc


class KeptOnAnObjectTests(TestCase):
    """A rule that ends at a relation keeps its ids, and one that goes through it keeps its rows. Neither reads what
    the other kept, whichever asks first."""

    def test_the_ids_asked_first(self):
        client, member = OrgFactory.create(), person()
        client.associated_users.add(member)
        self.assertTrue(perms._leads_to(client, 'associated_users', member))
        self.assertEqual(perms._rows(client, 'associated_users'), [member])

    def test_the_rows_asked_first(self):
        client, member = OrgFactory.create(), person()
        client.associated_users.add(member)
        self.assertEqual(perms._rows(client, 'associated_users'), [member])
        self.assertTrue(perms._leads_to(client, 'associated_users', member))
        self.assertFalse(perms._leads_to(client, 'associated_users', person()))

    def test_each_is_read_once(self):
        client, member = OrgFactory.create(), person()
        client.associated_users.add(member)
        with self.assertNumQueries(2):
            for _ in range(3):
                perms._leads_to(client, 'associated_users', member)
                perms._rows(client, 'associated_users')


class SurveyPlanTests(TestCase):
    """What the event page says of the client's survey (``surveys.plan``), and that it agrees with the job that sends
    it (``surveys.due``)."""

    def kinds(self):
        return EventKind.objects.get(name='Internal'), EventKind.objects.create(name='Gear hire', priced_by_gear=True)

    def no_email(self):
        """A requester with no address. A new account with none is given one, so it is taken away afterwards."""
        requester = person()
        requester.email = ''
        requester.save()
        return requester

    def test_the_words(self):
        internal, gear = self.kinds()
        no_email = self.no_email()
        for values, words in (
                ({}, 'Will be sent'), ({'state': State.CONFIRMED}, 'Will be sent'), ({'days': 29}, 'Will be sent'),
                ({'state': State.REVIEWED}, 'Will be sent'), ({'survey_sent': True}, 'Sent'),
                ({'survey_sent': True, 'send_survey': False}, 'Sent'),
                ({'state': State.CANCELLED}, 'Will not be sent'), ({'state': State.DECLINED}, 'Will not be sent'),
                ({'state': State.REVIEWED, 'costs_billed': True}, 'Will not be sent'), ({'days': 31}, 'Will not be sent'),
                ({'send_survey': False}, 'Will not be sent'), ({'lnl_own': True}, 'Will not be sent'),
                ({'kind': internal}, 'Will not be sent'), ({'kind': gear}, 'Will not be sent'),
                ({'kind': internal, 'contact': None}, 'Will not be sent'),
                ({'contact': None}, 'Will not be sent: the requester has no email address'),
                ({'contact': no_email}, 'Will not be sent: the requester has no email address')):
            self.assertEqual(surveys.plan(past_event(**values)), words, values)
        self.assertEqual(surveys.plan(EventFactory.create(event_name='An old show')), 'Will not be sent')

    def test_it_says_will_be_sent_of_exactly_the_events_the_job_sends_to(self):
        internal, gear = self.kinds()
        no_email = self.no_email()
        for values in ({}, {'days': 29}, {'days': 31}, {'state': State.REVIEWED}, {'state': State.CLOSED},
                       {'state': State.CANCELLED}, {'state': State.DECLINED}, {'state': State.REVIEWED, 'costs_billed': True},
                       {'send_survey': False}, {'survey_sent': True}, {'lnl_own': True}, {'kind': internal}, {'kind': gear},
                       {'contact': None}, {'contact': no_email}):
            event = past_event(**values)
            self.assertEqual(surveys.plan(event) == 'Will be sent', surveys.due().filter(pk=event.pk).exists(), values)

    def test_a_survey_that_is_switched_off_is_answered_without_reading_the_kind(self):
        """The event page's own copy read the kind only for an event whose survey is on. This one keeps to that."""
        event = BaseEvent.objects.get(pk=past_event(send_survey=False).pk)
        with self.assertNumQueries(0):
            self.assertEqual(surveys.plan(event), 'Will not be sent')


class GearNotBackTests(TestCase):
    def test_gear_not_back_is_flagged_until_the_rental_is_closed_or_called_off(self):
        start = timezone.now() - datetime.timedelta(days=10)
        for state, flagged in ((State.CONFIRMED, True), (State.HAPPENED, True), (State.REVIEWED, True),
                               (State.CLOSED, False), (State.CANCELLED, False), (State.DECLINED, False)):
            rental = Event2019Factory.create(kind=EventKind.objects.get(name='Rental'), state=state,
                                             datetime_start=start, datetime_end=start + datetime.timedelta(days=7))
            PullItem.objects.create(event=rental, quantity=4, item='Uplight', pulled=True)
            self.assertEqual(progress.tab_flags(rental).get('gear'), '4 not back' if flagged else None, state)


class TermCodeTests(TestCase):
    def setUp(self):
        terms.forget()
        self.addCleanup(terms.forget)

    def test_a_term_row_and_its_period_are_written_the_same(self):
        for letter, year, code in (('A', 2026, 'A26'), ('C', 2027, 'C27'), ('E1', 2027, 'E1-27'), ('E2', 2105, 'E2-05')):
            self.assertEqual((Term(term=letter, year=year).code, terms.code_of(letter, year)), (code, code))
        self.assertEqual([str(row) for row in Term.objects.all()], [period.code for period in terms.periods()])

    def test_a_moment_counts_by_its_day_where_lnl_is(self):
        """Migration 0079 seeds 2026 to 2027: 10 PM on New Year's Eve is still B-Term, though the stored time is the
        next day's."""
        self.assertEqual(terms.term_for(datetime.datetime(2027, 1, 1, 3, 0, tzinfo=UTC)).code, 'B26')
        self.assertEqual(terms.term_for(datetime.datetime(2027, 1, 1, 6, 0, tzinfo=UTC)).code, 'C27')
        self.assertEqual(terms.term_for(D(2027, 1, 1)).code, 'C27')

    def test_a_code_and_the_year_before_find_the_same_periods(self):
        b26 = terms.term_for(D(2026, 11, 2))
        self.assertEqual(terms.days_of(' b26 '), (b26.first, b26.last))
        self.assertEqual(terms.days_of('E1-27'), terms.days_of('E127'))
        self.assertIsNone(terms.days_of('B25'))
        self.assertIsNone(terms.days_of(None))
        self.assertEqual(terms.year_before(terms.Period('B', 2027, D(2027, 10, 25), D(2027, 12, 31))), b26)
        self.assertIsNone(terms.year_before(b26))


class LoadTermsCommandTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)

    def load(self, *args):
        out = StringIO()
        call_command('load_terms', *args, stdout=out)
        return out.getvalue().splitlines()

    def test_the_last_line_counts_what_was_added_changed_and_kept(self):
        Term.objects.create(term='A', year=2019, classes_start=D(2019, 8, 21), classes_end=D(2019, 10, 10))
        CalendarNote.objects.create(title=read_days()[0][0], start=read_days()[0][1], end=read_days()[0][2])
        terms_in_file, days_in_file = len(read_terms()), len(read_days())
        self.assertEqual(self.load('--dry-run')[-1], 'Dry run, nothing saved: %d terms added, 0 changed, 1 kept as they '
                         'were; %d academic days added.' % (terms_in_file - 1, days_in_file - 1))
        self.assertEqual((Term.objects.count(), CalendarNote.objects.count()), (1, 1))
        self.assertEqual(self.load()[-1], '%d terms added, 0 changed, 1 kept as they were; %d academic days added.' % (
            terms_in_file - 1, days_in_file - 1))
        self.assertEqual(self.load('--update', '--dry-run')[-1], 'Dry run, nothing saved: 0 terms added, 1 changed, 0 kept '
                         'as they were; 0 academic days added.')
        self.assertEqual(Term.objects.get(term='A', year=2019).classes_start, D(2019, 8, 21))
        self.assertEqual(self.load('--update')[-1], '0 terms added, 1 changed, 0 kept as they were; 0 academic days added.')
        self.assertEqual(CalendarNote.objects.filter(audience="public").count(), days_in_file)

    def test_a_row_the_admin_would_refuse_stops_it_and_nothing_is_saved(self):
        rows = [('A', 2031, D(2031, 8, 25), D(2031, 10, 10)), ('B', 2031, D(2031, 10, 20), D(2031, 10, 1))]
        with mock.patch('events.management.commands.load_terms.read_terms', return_value=rows):
            with self.assertRaisesMessage(CommandError, 'B31 in wpi_terms.csv: '):
                self.load()
        self.assertFalse(Term.objects.exists() or CalendarNote.objects.exists())


class RainLocationCommandTests(TestCase):
    def run_it(self, *args):
        out = StringIO()
        call_command('convert_rain_locations', *args, stdout=out)
        return out.getvalue().splitlines()

    def test_what_it_says_and_the_places_it_makes(self):
        building = BuildingFactory.create(name='Campus')
        quad, hall = (LocationFactory.create(name=name, building=building) for name in ('Quad', 'Alden Hall'))
        made_up = LocationFactory.create(name='Quad (RAIN LOCATION: Alden Hall)', building=building)
        LocationFactory.create(name='Moon (Rain Location Mars)', building=building)
        event = Event2019Factory.create(location=made_up, state=State.CONFIRMED)

        def places():
            return [(place.location, place.role.purpose, place.active) for place in EventLocation.objects.filter(event=event)]

        self.assertEqual(self.run_it('--dry-run'), [
            'Fix by hand: "Moon (Rain Location Mars)" does not name two real locations.',
            '"Quad (RAIN LOCATION: Alden Hall)": 1 events moved to Quad, with Alden Hall for rain.', 'Nothing was changed.'])
        self.assertEqual((BaseEvent.objects.get(pk=event.pk).location, places()), (made_up, []))
        self.assertEqual(len(self.run_it()), 2)
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).location, quad)
        self.assertEqual(places(), [(quad, 'main', True), (hall, 'rain', False)])
        self.assertEqual(self.run_it('--undo'), ['"Quad (RAIN LOCATION: Alden Hall)": 1 events put back.'])
        self.assertEqual((BaseEvent.objects.get(pk=event.pk).location, places()), (made_up, []))
        made_up.refresh_from_db()
        self.assertTrue(made_up.show_in_wo_form)


class GroupWantedRowTests(Categories, TestCase):
    def test_a_wanted_row_given_to_someone_already_in_the_department_stays_wanted_there(self):
        """On the event where they have their own row in the department, the group's copy is left wanted. On the other
        they get it."""
        user, new = person(), person()
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        shows = [on_now(event_name='Show %d' % number) for number in (1, 2)]
        position = crew_row(group=group, tier='chief', departments=[self.lighting])
        for event in shows:
            groups.join(event, group, user)
        own = crew_row(event=shows[0], roles=['Spot op'], departments=[self.lighting], person=new)
        position.person = new
        position.save()
        crew.save_group_position(position, old_person=None)
        self.assertEqual([[(row.person, row.is_chief) for row in event.positions.all()] for event in shows],
                         [[(None, True), (new, False)], [(new, True)]])
        self.assertEqual(shows[0].positions.get(person=new), own)

    def test_called_for_three_parts_at_once_is_a_sentence_for_each_pair(self):
        event = on_now()
        start = event.datetime_start
        parts = [event.occurrences.create(name=name, start=start + number * datetime.timedelta(minutes=1),
                                          end=start + datetime.timedelta(hours=1), location=LocationFactory.create())
                 for number, name in enumerate(('Load-in', 'Sound check', 'Focus'))]
        row = crew_row(event=event, roles=['LD'], person=person())
        row.occurrences.add(*parts)
        crew_row(event=event, roles=['A1']).occurrences.add(*parts)  # nobody in it yet, so nobody to warn about
        self.assertEqual(crew.clashes(event.positions.all()), [
            '%s is called for %s at the same time, in different places.' % (row.person, pair)
            for pair in ('Load-in and Sound check', 'Load-in and Focus', 'Sound check and Focus')])


class CopiedFilesTests(TestCase):
    def test_a_link_comes_along_and_a_row_whose_file_is_gone_stays_behind(self):
        user = person()
        event = Event2019Factory.create(event_name='Gala', state=State.HAPPENED)
        kept = EventAttachment.objects.create(event=event, attachment=SimpleUploadedFile('plot.txt', b'plot'), note='Stage')
        EventAttachment.objects.create(event=event, link='https://example.com/rider')
        gone = EventAttachment.objects.create(event=event, attachment=SimpleUploadedFile('lost.txt', b'lost'))
        gone.attachment.storage.delete(gone.attachment.name)
        copy = copying.copy_event(event, 7, copying.What(files=True, positions=''), user)
        self.addCleanup(lambda: [row.attachment.delete(save=False) for row in (kept, *copy.attachments.all())
                                 if row.attachment])
        copies = sorted(copy.attachments.all(), key=lambda row: row.file_name)
        self.assertEqual([(row.file_name, row.link, row.note) for row in copies],
                         [('example.com', 'https://example.com/rider', ''), ('plot.txt', '', 'Stage')])
        self.assertNotEqual(copies[1].attachment.name, kept.attachment.name)
        with copies[1].attachment.open('rb') as stored:
            self.assertEqual(stored.read(), b'plot')


class CopiesToldTests(TestCase):
    def test_one_message_counts_the_events(self):
        one, two = (person(email='%s@example.com' % name) for name in ('one', 'two'))
        shows = [on_now(event_name='Show %d' % number) for number in (1, 2)]
        with self.captureOnCommitCallbacks(execute=True):
            copying.tell({one: [('LD', shows[0])], two: [('LD', shows[0]), ('A1', shows[1])]})
        self.assertEqual(sorted((message.subject, *message.to) for message in mail.outbox), [
            ('You have a position on 1 event', 'one@example.com'), ('You have a position on 2 events', 'two@example.com')])
