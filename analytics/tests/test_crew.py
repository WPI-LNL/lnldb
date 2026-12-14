"""The Crew page: crew-hours by term, how the work is shared, who stays, the pipeline, crew chiefs and their reports,
check-in, projection, the impossible hours rule, To check's crew items, and the query count."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from analytics import crew, metrics, quality
from analytics.facts import build_facts, charge_lines
from data.tests.util import ViewTestCase
from events.models import BaseEvent, CCReport, CrewAttendanceRecord, EventKind, Hours, Position
from events.states import State
from events.tests.generators import UserFactory
from finance.reports import Column
from finance.tests.test_activity import Catalogue, show, when
from members.models import Trainee, Training, TrainingType

TODAY = datetime.date(2026, 12, 8)


class CrewTests(Catalogue, TestCase):
    """FY26 and FY27, seen on December 8, 2026."""

    def setUp(self):
        self.build_catalogue()
        self.options = metrics.Options(first_fy=2026, last_fy=2027, today=TODAY)
        self.ann = UserFactory.create(username='ann', first_name='Ann', last_name='Example')
        self.bo = UserFactory.create(username='bo', first_name='Bo', last_name='Sample')

    def event(self, name, start, *services, **fields):
        return self.book(show(name, start, self.student, **fields), *(services or (self.l2,)))

    def work(self, event, person, hours, category=None):
        return Hours.objects.create(event=event, user=person, hours=Decimal(hours), category=category or self.lighting)

    def chief(self, event, person):
        return Position.objects.create(event=event, person=person, tier=Position.CHIEF)

    def page(self):
        facts = build_facts(2026, 2027)
        return facts, crew.load(self.options)

    def rows(self, report, title, key='line'):
        section = [section for section in report.sections if section.title == title][0]
        return {row.cells[key]: row.cells for row in section.rows}

    def test_an_impossible_row_is_left_out_and_listed(self):
        show_ = self.event('Play', when(2026, 9, 7))      # three hours long
        self.work(show_, self.ann, '6')
        self.work(show_, self.bo, '150')                   # more than 3 + 72
        facts, loaded = self.page()
        self.assertEqual([row.hours for row in loaded.worked], [Decimal('6')])
        self.assertEqual(len(loaded.impossible), 1)
        report = crew.crew_page(facts, [], self.options, loaded)
        self.assertIn('1 hours row is left out', report.warnings[0])
        found = crew.impossible_hours(self.options)
        self.assertEqual(found[0][1], 'Bo Sample')

    def test_crew_hours_and_people_by_term(self):
        play = self.event('Play', when(2026, 9, 7))
        self.work(play, self.ann, '4')
        self.work(play, self.bo, '2')
        concert = self.event('Concert', when(2026, 9, 9))
        self.work(concert, self.ann, '6')
        CrewAttendanceRecord.objects.create(user=UserFactory.create(username='cy'), event=concert,
                                            checkin=when(2026, 9, 9))
        rows = self.rows(crew.crew_hours(*reversed(self.page()), self.options), 'Crew-hours by term', key='term')
        a26 = rows['A26']
        self.assertEqual((a26['hours'], a26['people'], a26['events']), (Decimal('12'), 3, 2))
        self.assertEqual(a26['median'], 6)

    def test_hours_on_a_kind_that_doesnt_count_for_activity_are_left_out(self):
        social = EventKind.objects.create(name='Social', counts_for_activity=False)
        self.work(self.event('Party', when(2026, 9, 7), kind=social), self.ann, '5')
        facts, loaded = self.page()
        self.assertEqual(loaded.worked, [])

    def test_how_the_work_is_shared(self):
        play = self.event('Play', when(2026, 9, 7))
        self.work(play, self.ann, '9')
        self.work(play, self.bo, '1')
        report = crew.sharing(*reversed(self.page()), self.options)
        rows = self.rows(report, 'How the work is shared')
        self.assertEqual(rows['5 to 20 hours']['y2027'], 1)
        self.assertEqual(rows['Under 5 hours']['y2027'], 1)
        self.assertEqual(rows['Share of hours by the 10 with the most']['y2027'], Decimal('100.0'))
        self.assertEqual(report.sections[0].rows[-1].kind, Column.PERCENT, 'The share sits at the foot, as a share')
        self.assertEqual(len(report.sections), 1)

    def test_who_stays(self):
        self.work(self.event('Old', when(2025, 9, 7)), self.ann, '3')
        self.work(self.event('Old too', when(2025, 9, 8)), self.bo, '3')
        self.work(self.event('New', when(2026, 9, 7)), self.ann, '3')
        report = crew.retention(*reversed(self.page()), self.options)
        fy26 = report.sections[0].rows[0].cells
        self.assertEqual((fy26['people'], fy26['a1']), (2, Decimal('50.0')))
        self.assertTrue(report.sections[0].heat)

    def test_the_pipeline(self):
        self.work(self.event('First', when(2025, 9, 7)), self.ann, '3')
        later = self.event('Later', when(2026, 9, 7))
        self.chief(later, self.ann)
        session = Training.objects.create(training_type=TrainingType.objects.create(name='Lift', description='x'),
                                          date=datetime.date(2026, 10, 1), recorded_by=self.ann)
        Trainee.objects.create(training=session, person=self.bo)
        report = crew.pipeline(*reversed(self.page()), self.options)
        rows = self.rows(report, 'Who is coming up')
        self.assertEqual(rows['Working for the first time']['y2026'], 1)
        self.assertEqual(rows['Crew chief for the first time']['y2027'], 1)
        self.assertEqual(rows['Median days from first hours to first time as crew chief']['y2027'], 365)
        self.assertEqual(self.rows(report, 'People trained, by training')['Lift']['y2027'], 1)

    def test_crew_chiefs_and_their_reports(self):
        written = self.event('Written', when(2026, 9, 7))
        self.chief(written, self.ann)
        report = CCReport.objects.create(crew_chief=self.ann, event=written, report='Everything went to plan.')
        CCReport.objects.filter(pk=report.pk).update(created_on=when(2026, 9, 10))
        self.chief(self.event('Owed', when(2026, 9, 8)), self.bo)
        self.event('Nobody', when(2026, 9, 9))
        BaseEvent.objects.update(state=State.HAPPENED)  # what the scheduled job does once an event is over
        report = crew.chiefs(*reversed(self.page()), self.options)
        chiefs = self.rows(report, 'Crew chiefs')
        self.assertEqual(chiefs['Crew chiefs']['y2027'], 2)
        self.assertEqual(chiefs['Held with no crew chief']['y2027'], 1)
        reports = self.rows(report, 'Crew chief reports')
        self.assertEqual((reports['Reports owed']['y2027'], reports['Written']['y2027'],
                          reports['Still missing']['y2027']), (2, 1, 1))
        self.assertEqual(reports['Median days to write one']['y2027'], 2)
        self.assertEqual(reports['Share written']['y2027'], Decimal('50.0'))
        series = crew.chart_data(*self.page()[::-1], self.options)['reports']['series']
        self.assertEqual([s['label'] for s in series], ['Written', 'Still missing'], 'The share is not drawn')

    def test_check_in_counts_from_its_first_year(self):
        play = self.event('Play', when(2026, 9, 7))
        self.work(play, self.ann, '4')
        self.work(play, self.bo, '4')
        CrewAttendanceRecord.objects.create(user=self.ann, event=play, checkin=when(2026, 9, 7))
        self.work(self.event('Before check-in', when(2025, 9, 7)), self.ann, '2')
        report = crew.checkin(*reversed(self.page()), self.options)
        share = self.rows(report, 'Hours and check-in')['Share with a check-in']
        self.assertEqual(share['y2027'], Decimal('50.0'))
        self.assertIsNone(share['y2026'], 'Nobody had checked in yet that year')

    def test_projection_hours(self):
        movie = self.event('Movie', when(2026, 9, 7), self.dp)
        self.work(movie, self.ann, '3', category=self.projection)
        self.work(movie, self.bo, '2')
        rows = self.rows(crew.projection(*reversed(self.page()), self.options), 'Projection')
        self.assertEqual(rows['Projection crew-hours']['y2027'], Decimal('3'))
        self.assertEqual(rows['Projectionists who worked']['y2027'], 1)

    def test_to_check_lists_crew_problems(self):
        play = self.event('Play', when(2026, 9, 7))
        self.work(play, self.ann, '99')                    # more than 3 + 72
        facts = build_facts(2026, 2027)
        items = {item.key: item for item in quality.find(facts, charge_lines(facts), self.options, today=TODAY)}
        self.assertEqual(items['impossible-hours'].count, 1)
        self.assertIn('99 hours, Ann Example', items['impossible-hours'].rows[0].note)
        self.assertEqual(items['no-chief'].count, 1)

    def test_people_one_row_each(self):
        from meetings.models import Meeting, MeetingType
        play = self.event('Play', when(2026, 9, 7))
        self.work(play, self.ann, '5')
        self.chief(play, self.ann)
        CCReport.objects.create(crew_chief=self.ann, event=play, report='Everything went to plan.')
        self.work(self.event('Earlier', when(2025, 10, 1)), self.ann, '2')
        CrewAttendanceRecord.objects.create(user=self.bo, event=play, checkin=when(2026, 9, 7))
        meeting = Meeting.objects.create(datetime=when(2026, 9, 10),
                                         meeting_type=MeetingType.objects.get_or_create(name='General')[0])
        meeting.attendance.add(self.ann)
        social = EventKind.objects.create(name='Social', counts_for_activity=False)
        self.work(self.event('Party', when(2026, 9, 8), kind=social), UserFactory.create(username='dee'), '4')
        loaded = crew.load(self.options, people=True)
        report = crew.people(loaded, build_facts(2026, 2027), self.options)
        rows = {row.cells['person']: row for row in report.sections[0].rows}
        self.assertEqual(set(rows), {'Ann Example', 'Bo Sample'}, 'Hours on a kind that does not count are left out')
        ann = rows['Ann Example'].cells
        self.assertEqual((ann['hours'], ann['events'], ann['chief'], ann['reports'], ann['meetings']),
                         (Decimal('7.0'), 2, 1, 1, 1))
        self.assertEqual((ann['last'], ann['before'], ann['first']), (Decimal('5.0'), Decimal('2.0'), 'FY26'))
        self.assertEqual(rows['Bo Sample'].cells['events'], 1, 'A check-in with no hours is an event worked')
        self.assertEqual(rows['Ann Example'].url, reverse('accounts:detail', args=[self.ann.pk]))

    def test_trends_tiles_for_the_crew(self):
        self.work(self.event('Last fall', when(2025, 9, 7)), self.ann, '4')
        self.work(self.event('This fall', when(2026, 9, 7)), self.bo, '6')
        stats = {stat.label: stat for stat in crew.headline(self.options)}
        hours = stats['Crew-hours, FY27 so far']
        self.assertEqual(hours.value, 6)
        self.assertIn('against 4 in FY26', hours.sub)
        self.assertEqual(stats['People who worked, FY27 so far'].value, 1)

    def test_the_queries_do_not_grow_with_the_crew(self):
        def queries_for(count):
            for index in range(count):
                event = self.event('Show %s' % index, when(2026, 9, 1 + index))
                person = UserFactory.create(username='crew%s-%s' % (count, index))
                self.work(event, person, '3')
                self.chief(event, person)
                CrewAttendanceRecord.objects.create(user=person, event=event, checkin=when(2026, 9, 1 + index))
            facts = build_facts(2026, 2027)
            with CaptureQueriesContext(connection) as captured:
                crew.crew_page(facts, [], self.options)
                crew.people(crew.load(self.options, people=True), facts, self.options)
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(8))


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class CrewPageTests(Catalogue, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.build_catalogue()

    def test_it_needs_the_permission(self):
        self.assertEqual(self.client.get(reverse('analytics:crew')).status_code, 403)
        self.assertEqual(self.client.get(reverse('analytics:people')).status_code, 403)

    def test_people_draws_names_the_crew_and_links_the_secretary_dashboard(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        play = self.book(show('Play', when(2026, 9, 7), self.student), self.l2)
        Hours.objects.create(event=play, user=self.user, hours=Decimal('3'), category=self.lighting)
        page = self.client.get(reverse('analytics:people'))
        self.assertOk(page)
        self.assertContains(page, reverse('accounts:detail', args=[self.user.pk]))
        self.assertNotContains(page, reverse('accounts:secretary_dashboard'))
        self.user.user_permissions.add(Permission.objects.get(codename='change_membership'))
        self.assertContains(self.client.get(reverse('analytics:people')), reverse('accounts:secretary_dashboard'))
        self.assertContains(self.client.get(reverse('analytics:crew')), reverse('analytics:people'))

    def test_it_draws_downloads_and_is_a_tab(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        play = self.book(show('Play', when(2026, 9, 7), self.student), self.l2)
        Hours.objects.create(event=play, user=self.user, hours=Decimal('3'), category=self.lighting)
        page = self.client.get(reverse('analytics:crew'))
        self.assertOk(page)
        self.assertContains(page, 'chart-crew-hours')
        self.assertContains(self.client.get(reverse('analytics:trends')), reverse('analytics:crew'))
        self.assertIn('lnl-crew-', self.client.get(reverse('analytics:crew'), {'format': 'csv'})[
            'Content-Disposition'])
