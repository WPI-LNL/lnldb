"""Tests that work on one event or group reads its rows once, however many there are: the people who asked for a wanted
row, a copy's crew, the permission rules, the invite, a group's quote, who is on the crew, the survey charts, whether a
reader sees all of a group, Home's wanted crew, a calendar's first months, the review, the Workday form, the reports
owed and the notice of an edit."""
from unittest import mock

from django.db import connection
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch.dispatcher import NONE_ID
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext, override_settings
from django.urls import reverse

from finance.models import Billing, MultiBilling
from .. import cal, copying, crew, documents, groups, interest, perms, reports, surveys
from ..charts import SurveyChart
from ..edits import tell_of_edit
from ..models import (BaseEvent, CrewSignup, Document, EventGroup, EventKind, Hours, Position, PositionInterest,
                      SurveyAnswer, SurveyQuestion, SurveyResponse)
from ..states import State
from .generators import LeadFactory, crew_row, OrgFactory
from .test_page_queries import GrowingPages, org
from .util import person


def asked(run):
    """How many times something asks the database."""
    with CaptureQueriesContext(connection) as queries:
        run()
    return len(queries)


# With DEBUG on, the permission library also looks up each permission it is asked about. Production doesn't.
@override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
class LoadedOnce(GrowingPages):
    def chief(self, event, who=None):
        return LeadFactory.create(event=event, crew_chief=who or person(), departments=[self.sound])

    def test_the_people_who_asked_for_a_wanted_row(self):
        self.allow('view_events', 'see_crew_interest', 'assign_positions')
        event = self.coming()
        wanted = crew_row(event=event, tier=Position.CHIEF, departments=[self.sound])

        def add(count):
            for _ in range(count):
                asker = person()
                PositionInterest.objects.create(position=wanted, person=asker)
                self.chief(self.over(), asker)
                crew_row(event=self.coming(), person=asker, departments=[self.sound])
                CrewSignup.objects.create(event=self.coming(), person=asker)
        self.assertQueriesHold(reverse('events:position-candidates', args=[wanted.pk]), add)
        first = interest.candidates(wanted, self.user)[0]
        self.assertEqual((first['times'], len(first['coming'])), (1, 1))
        self.assertIn(len(first['week']), (1, 2))  # the one they led three days ago, when that is the same week

    def test_a_copy_reads_its_crew_once_and_asks_nothing_about_a_new_row(self):
        def cost(rows):
            event = self.coming()
            for _ in range(rows):
                self.chief(event)
            what = copying.What(positions=copying.WITH_PEOPLE)
            with self.captureOnCommitCallbacks():
                return asked(lambda: copying.copy_event(event, 7, what, self.user))
        cost(1)  # the first fills Django's own caches
        two, five = cost(2), cost(5)
        # What is left for each row: the row, its department, and the check that the person isn't on the copy already
        self.assertLessEqual((five - two) / 3, 4)

    def test_a_rule_reads_an_events_people_once_for_everything_asked_of_it(self):
        event = self.coming()
        client = org(user_in_charge=person())
        event.org.add(client)
        lead, other, member = person(), person(), person()
        self.chief(event, lead)
        client.associated_users.add(member)
        chiefs, members = perms.CrewChiefPermLogic(), perms.EventOrgMemberPermLogic()
        kept = BaseEvent.objects.get(pk=event.pk)
        with self.assertNumQueries(1):  # the crew
            self.assertEqual([[chiefs.has_perm(who, perm, kept) for perm in chiefs.perms]
                              for who in (lead, other, member)], [[True] * 11, [False] * 11, [False] * 11])
        with self.assertNumQueries(2):  # its clients, and their people
            self.assertEqual([[bool(members.has_perm(who, perm, kept)) for perm in members.perms]
                              for who in (member, lead)], [[True] * len(members.perms), [False] * len(members.perms)])
        # The rows are read again once they change, so the same event answers for the crew and clients it has now
        self.chief(event, other)
        event.positions.filter(person=lead).delete()
        client.associated_users.set([lead])
        self.assertEqual([chiefs.has_perm(who, 'events.view_events', kept) for who in (lead, other)], [False, True])
        self.assertEqual([bool(members.has_perm(who, 'events.view_events', kept)) for who in (lead, member)],
                         [True, False])

    def test_the_rules_listen_to_the_events_tables_only(self):
        """A listener for every model would stop Django deleting any table's rows in one statement."""
        for signal in (post_save, post_delete, m2m_changed):
            senders = [key[1] for key, *_ in signal.receivers if key[0] == 'events.perms.changed']
            self.assertTrue(senders)
            self.assertNotIn(NONE_ID, senders)

    def test_a_clients_events_come_with_the_payers_people(self):
        payer = org(user_in_charge=person())
        payer.associated_users.add(person())
        client = org(user_in_charge=self.user)
        for _ in range(2):
            self.coming(billing_org=payer).org.add(client)
        rows = self.client.get(reverse('orgs:detail', args=[client.pk])).context['events']
        self.assertEqual(len(rows), 2)
        with self.assertNumQueries(0):
            self.assertFalse(any(perms.BillingOrgPermLogic().has_perm(self.user, 'events.view_events', event)
                                 for event in rows))

    def test_the_invite_reads_every_chief_at_once(self):
        event = self.coming()

        def count():
            fresh = BaseEvent.objects.get(pk=event.pk)
            return asked(fresh.cal_desc)
        self.chief(event)
        self.chief(event)
        two = count()
        for _ in range(3):
            self.chief(event)
        self.assertEqual(count(), two)
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).cal_desc().count('Sound'), 5)

    def test_a_groups_quote_is_checked_against_the_events_its_page_loaded(self):
        self.allow('view_events')
        group = EventGroup.objects.create(name='Opening weekend', payer=org())
        for _ in range(2):
            self.book(self.coming(group=group))
        Document.objects.create(group=group, kind='quote', version=1, total=1, file='quote.pdf')
        sent = documents.history(group)
        events = groups.visible_events_of(self.user, group)
        groups.total(events)  # as the page does
        alone = documents.stale_quote(group, sent)
        with self.assertNumQueries(1):  # only which of them were reviewed before the quote
            given = documents.stale_quote(group, sent, events)
        self.assertEqual((given[0], given[1]), (alone[0], alone[1]))
        wrong = documents.problems(group)
        with self.assertNumQueries(0):
            self.assertTrue(documents.can_quote(group, events))
            self.assertEqual(documents.problems(group, documents.events_of(group, events)), wrong)

    def test_who_is_on_the_crew_is_read_from_the_rows_a_page_loaded(self):
        event = self.over()
        lead, hand, typed, nobody = (person() for _ in range(4))
        self.chief(event, lead)
        crew_row(event=event, person=hand, departments=[self.sound])
        crew_row(event=event, tier=Position.CHIEF, departments=[self.sound])  # wanted, with nobody on it
        Hours.objects.create(event=event, user=typed, category=self.sound, hours=2)
        for loaded in (False, True):
            about = BaseEvent.objects.get(pk=event.pk)
            if loaded:
                about = BaseEvent.objects.prefetch_related('positions', 'hours').get(pk=event.pk)
            with self.subTest(loaded=loaded):
                self.assertEqual([reports.is_chief(who, about) for who in (lead, hand, nobody)], [True, False, False])
                self.assertEqual([surveys.may_see_results(who, about) for who in (lead, hand)], [True, False])
                self.assertEqual([crew.on_crew(who, about) for who in (hand, nobody)], [True, False])
                self.assertEqual([reports.may_note(who, about) for who in (hand, typed, nobody)], [True, True, False])
        with self.assertNumQueries(0):
            reports.is_chief(lead, about)
            crew.on_crew(hand, about)
            reports.may_note(typed, about)

    def test_the_event_page_reads_what_a_multi_bill_covers_once(self):
        """ The next step, the billing box and the bill's name all go by its events. """
        self.allow('view_events', 'view_event_billing', 'bill_event')
        event = self.over()
        BaseEvent.objects.filter(pk=event.pk).update(state=State.REVIEWED)
        MultiBilling.objects.create(date_billed=event.datetime_end.date(), amount=10).events.add(event, self.over())
        with CaptureQueriesContext(connection) as queries:
            self.assertOk(self.client.get(event.get_absolute_url()))
        self.assertEqual(sum('multibilling_id' in query['sql'].split('WHERE')[-1] and 'datetime_start' in query['sql']
                             for query in queries), 1)

    def test_the_survey_charts_share_one_read_of_the_questions(self):
        question = SurveyQuestion.objects.create(text='How was it?', area=SurveyQuestion.Area.choices[0][0])
        event = self.over()
        SurveyAnswer.objects.create(response=SurveyResponse.objects.create(event=event, person=person()),
                                    question=question, score=3)
        questions = list(SurveyQuestion.objects.all())
        answers = surveys.ratings([event], questions)
        for area, _ in SurveyQuestion.Area.choices:
            with self.assertNumQueries(0):
                drawn = SurveyChart(area, [event], answers, questions).get_datasets()
            self.assertEqual(drawn, SurveyChart(area, [event], answers).get_datasets())

    def test_a_group_page_counts_its_events_against_the_ones_it_has(self):
        group = EventGroup.objects.create(name='Opening weekend')
        self.coming(group=group)
        self.allow('view_events')
        events = groups.visible_events_of(self.user, group)
        with self.assertNumQueries(1):
            self.assertTrue(groups.sees_all(self.user, group, events))
        self.coming(group=group)
        self.assertFalse(groups.sees_all(self.user, group, events))

    def test_crew_wanted_lists_only_posted_rows(self):
        self.allow('view_events')
        for _ in range(2):
            event = self.coming(kind=EventKind.for_purpose(EventKind.Purpose.DEFAULT))
            self.book(event)  # Sound is booked and has no chief, which only the whole list says
            crew_row(event=event, departments=[self.sound])

        found = interest.openings(self.user)
        self.assertEqual(len(found), 2)
        self.assertTrue(all(o.position for each in found for o in each['openings']))  # no line for the missing chief

    def test_a_calendars_page_works_out_its_choices_once(self):
        self.allow('view_events', 'list_mtgs')
        for url in (reverse('cal:list'), reverse('events:calendar')):
            with self.subTest(url), mock.patch.object(cal, 'meeting_boxes', wraps=cal.meeting_boxes) as boxes:
                self.assertOk(self.client.get(url))
                self.assertEqual(boxes.call_count, 1)
        request = RequestFactory().get('/')
        request.user = self.user
        self.assertEqual(cal.opening(request, 'public', cal.chips(request, 'public')), cal.opening(request, 'public'))

    def test_reviewing_costs_the_same_however_many_services_are_booked(self):
        self.allow('view_events', 'review_event')

        def review(lines):
            event = self.over()
            client = org()
            event.org.add(client)
            for _ in range(lines):
                self.book(event)
            url = reverse('events:review', args=[event.pk])
            with self.captureOnCommitCallbacks():
                count = asked(lambda: self.assertEqual(
                    self.client.post(url, {'org': client.pk, 'internal_notes': ''}).status_code, 302))
            self.assertTrue(BaseEvent.objects.get(pk=event.pk).reviewed)
            return count
        review(1)  # the first fills Django's own caches
        self.assertEqual(review(5), review(2))

    def test_the_workday_form_as_an_events_services_grow(self):
        self.allow('view_events', 'edit_org_billing')
        event = self.over(reviewed=True)
        event.org.add(org())
        Billing.objects.create(event=event, date_billed=event.datetime_end.date(), amount=500)
        self.assertQueriesHold(reverse('events:worktag-form', args=[event.pk]),
                               lambda count: [self.book(event) for _ in range(count)])

    def test_the_reports_owed_read_each_person_once_and_only_what_they_use_of_an_event(self):
        lead = person()
        first, second = self.over(), self.over()
        self.chief(first, lead)
        self.chief(second, lead)
        owed = reports.duties(person=lead)
        self.assertEqual([duty.event.pk for duty in owed], [first.pk, second.pk])
        self.assertIs(owed[0].person, owed[1].person)
        self.assertIn('description', owed[0].event.get_deferred_fields())
        whole = reports.missing(person=lead)
        self.assertEqual([(duty.event, duty.event.get_deferred_fields()) for duty in whole],
                         [(first, set()), (second, set())])  # the whole event, as its own kind of event

    def test_an_edit_reads_every_chiefs_preferences_at_once(self):
        event = self.coming()

        def count():
            with self.captureOnCommitCallbacks():
                return asked(lambda: tell_of_edit(BaseEvent.objects.get(pk=event.pk), self.user, ['description'], False,
                                                  ['Description']))
        self.chief(event)
        self.chief(event)
        count()  # the first makes each chief's preferences
        two = count()
        for _ in range(3):
            self.chief(event)
        count()
        self.assertEqual(count(), two)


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
