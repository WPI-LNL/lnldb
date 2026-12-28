"""The post-event survey: who gets it and may answer, what it asks, and old and new answers counting together. Also three
other scheduled jobs (``OtherJobTests``): the 25Live links, the weekly list to review and the events nobody pays for."""
import datetime
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from data.jobs import SomeFailed
from data.tests.util import ViewTestCase
from events import jobs, surveys, workflow
from events.live25 import LookupFailed
from events.models import (Category, Event2019, EventGroup, EventKind, PostEventSurvey, SurveyAnswer, SurveyQuestion,
                           SurveyResponse, BaseEvent)
from events.states import State

from .generators import (LeadFactory, Event2019Factory, OrgFactory, ServiceFactory, ServiceInstanceFactory, UserFactory,
                         EventFactory)
from .util import person

DAY = datetime.timedelta(days=1)


def past_event(days=1, **values):
    end = timezone.now() - days * DAY
    return Event2019Factory.create(**dict(dict(
        event_name='Spring Gala', state=State.HAPPENED, datetime_start=end - DAY / 12, datetime_end=end,
        contact=UserFactory.create(email='client@example.com')), **values))


def question(column):
    return SurveyQuestion.objects.get(old_field=column)


def old_answers(event, person, **values):
    ratings = {field.name: -1 for field in PostEventSurvey._meta.fields
               if field.get_internal_type() == 'IntegerField'}
    return PostEventSurvey.objects.create(event=event, person=person, **dict(ratings, **values))


class SendTests(TestCase):
    def test_sent_once_to_the_requester(self):
        event = past_event()
        mail.outbox = []
        self.assertEqual(jobs.send_surveys(), '1 survey sent.')
        self.assertEqual(jobs.send_surveys(), '')
        self.assertEqual([m.to for m in mail.outbox], [['client@example.com']])
        self.assertIn('/survey/?key=' + surveys.key_for(event), mail.outbox[0].body)

    def test_who_is_left_out(self):
        internal = EventKind.objects.get(name='Internal')
        for values in ({'state': State.CONFIRMED}, {'state': State.CANCELLED}, {'days': 31}, {'send_survey': False},
                       {'survey_sent': True}, {'lnl_own': True}, {'kind': internal}, {'contact': None}):
            past_event(**values)
            self.assertFalse(surveys.due().exists(), values)
        for state in (State.REVIEWED, State.CLOSED):
            past_event(state=state)
        self.assertEqual(surveys.due().count(), 2)

    def test_put_back_to_confirmed_it_goes_again_only_if_nobody_answered(self):
        """Sent, then the event turns out to be another day. Once it has happened, a client who said nothing yet is asked."""
        client = UserFactory.create()
        for answer, again in ((None, 1), (lambda event: SurveyResponse.objects.create(event=event, person=client), 0),
                              (lambda event: old_answers(event, client), 0)):
            event = past_event()
            jobs.send_surveys()
            if answer:
                answer(event)
            event = Event2019.objects.get(pk=event.pk)
            workflow.move(event, State.CONFIRMED)
            workflow.move(event, State.HAPPENED)
            self.assertEqual(surveys.due().filter(pk=event.pk).count(), again)
            jobs.send_surveys()

    def test_one_that_fails_is_tried_again_and_does_not_hold_up_the_rest(self):
        past_event(), past_event()
        with mock.patch('events.jobs.SurveyEmailGenerator') as email:
            email.return_value.send.side_effect = [OSError('mail is down'), None]
            with self.assertRaisesMessage(SomeFailed, '1 worked and 1 failed'):
                jobs.send_surveys()
        self.assertEqual(surveys.due().count(), 1)


class QuestionTests(TestCase):
    def asked(self, event):
        return {q.old_field for q in surveys.questions_for(event)}

    def test_only_what_concerns_the_event(self):
        lighting = Category.objects.create(name='Lighting')
        SurveyQuestion.objects.filter(old_field='lighting_quality').update(category=lighting)
        event = past_event()
        self.assertNotIn('lighting_quality', self.asked(event))
        ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=lighting, base_cost=50))
        event = Event2019.objects.get(pk=event.pk)
        self.assertIn('lighting_quality', self.asked(event))

    def test_the_price_question_is_not_for_someone_who_pays_nothing(self):
        event = past_event()
        ServiceInstanceFactory.create(event=event, service__base_cost=50)
        self.assertIn('price_appropriate', self.asked(event))
        event.is_sga_funded = True
        self.assertNotIn('price_appropriate', self.asked(event))

    def test_retired_questions_are_not_asked(self):
        self.assertNotIn('work_order_ease', self.asked(past_event()))

    def test_a_list_needs_choices_and_only_ratings_score(self):
        for values in ({'type': 'choice', 'choices': 'One'}, {'type': 'text', 'area': 'vp'}):
            with self.assertRaises(ValidationError):
                SurveyQuestion(text='Why?', short_label='Why', **values).full_clean()


class AnswerTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = past_event(contact=self.user)
        self.url = reverse('my:post-event-survey', args=[self.event.pk])

    def answers(self, score=3):
        return {'question_%d' % q.pk: score if q.is_rating else 'Thanks' for q in surveys.questions_for(self.event)}

    def test_answering_saves_each_answer_once(self):
        self.assertOk(self.client.get(self.url))
        self.assertContains(self.client.post(self.url, {}), 'required')
        self.assertRedirects(self.client.post(self.url, self.answers()), reverse('my:survey-success'))
        response = SurveyResponse.objects.get()
        self.assertEqual((response.event, response.person), (self.event, self.user))
        self.assertEqual(response.answers.get(question=question('comments')).text, 'Thanks')
        self.assertEqual(response.answers.get(question=question('services_quality')).score, 3)
        self.assertContains(self.client.get(self.url), 'already taken this survey')

    def test_a_missed_question_keeps_the_ratings_already_given(self):
        """The page that says what was missed still has every rating that was picked (#707)."""
        answers = self.answers()
        ratings = [name for name, q in zip(answers, surveys.questions_for(self.event)) if q.is_rating]
        self.assertGreater(len(ratings), 1)
        del answers[ratings[0]]
        page = self.client.post(self.url, answers)
        self.assertContains(page, 'required')
        self.assertEqual(page.content.decode().count(' checked'), len(ratings) - 1)

    def test_an_answer_is_told_to_the_vp(self):
        """The VP's list is emailed each answer, with a link to the event's Survey tab (#630)."""
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.answers())
        self.assertEqual([(m.subject, m.to) for m in mail.outbox],
                         [('Survey answered: %s' % self.event.event_name, ['gr-lnl-vp-db@wpi.edu'])])
        self.assertIn('/db/events/view/%d/#survey' % self.event.pk, mail.outbox[0].body)

    def test_an_answer_on_a_test_event_is_not_told_to_the_vp(self):
        self.event.kind = EventKind.for_purpose(EventKind.Purpose.TEST)
        self.event.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(self.url, self.answers()), reverse('my:survey-success'))
        self.assertEqual(SurveyResponse.objects.get().event, self.event)
        self.assertEqual(mail.outbox, [])

    def test_a_question_left_out_says_so_and_keeps_the_rest(self):
        left_out, answered = question('services_quality'), question('customer_would_return')
        answers = self.answers()
        del answers['question_%d' % left_out.pk]
        page = self.client.post(self.url, answers)
        # The class is what makes the error show; the other answers are still picked
        self.assertContains(page, 'lnl-survey-scale is-invalid', 1)
        self.assertContains(page, 'name="question_%d" id="id_question_%d_4" value="3" checked' % (answered.pk, answered.pk))

    def test_sending_it_twice_at_once(self):
        answers = self.answers()
        self.client.post(self.url, answers)
        with mock.patch('events.surveys.has_answered', return_value=False):  # the second one checked before the first saved
            self.assertContains(self.client.post(self.url, answers), 'already taken this survey')
        self.assertEqual(SurveyResponse.objects.count(), 1)

    def test_the_requester_a_key_or_the_clients_people_may_answer(self):
        self.event.contact = UserFactory.create()
        self.event.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.answers()).status_code, 403)
        self.assertEqual(self.client.get(self.url + '?key=guess').status_code, 403)
        self.assertOk(self.client.get(self.url + '?key=' + surveys.key_for(self.event)))
        org = OrgFactory.create()
        self.event.org.add(org)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        org.associated_users.add(self.user)
        self.assertOk(self.client.get(self.url))

    def test_answering_joins_nobody_to_the_client(self):
        org = OrgFactory.create()
        self.event.org.add(org)
        self.client.post(self.url, self.answers())
        self.assertFalse(org.associated_users.exists())

    def test_the_survey_opens_once_the_event_is_over_and_expires(self):
        for state, open_now in ((State.CLOSED, True), (State.REVIEWED, True), (State.CONFIRMED, False),
                                (State.CANCELLED, False)):
            Event2019.objects.filter(pk=self.event.pk).update(state=state)
            self.assertEqual(self.client.get(self.url).status_code, 200 if open_now else 404, state)
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CLOSED, datetime_end=timezone.now() - 61 * DAY)
        self.assertContains(self.client.get(self.url), 'expired')

    def test_someone_who_answered_the_old_survey_is_not_asked_again(self):
        old_answers(self.event, self.user)
        self.assertContains(self.client.get(self.url), 'already taken this survey')


class ResultTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = past_event()
        old_answers(self.event, UserFactory.create(), setup_on_time=4, crew_respectfulness=2, lighting_quality=-1,
                    services_quality=1, comments='Loud', work_order_method=2)
        response = SurveyResponse.objects.create(event=self.event, person=UserFactory.create())
        for column, score in (('setup_on_time', 2), ('services_quality', -1)):
            SurveyAnswer.objects.create(response=response, question=question(column), score=score)
        SurveyAnswer.objects.create(response=response, question=question('comments'), text='Lovely')

    def test_old_and_new_answers_count_together(self):
        results = surveys.results(self.event)
        averages = {row['question'].old_field: (row['average'], row['count']) for row in results['ratings']}
        self.assertEqual(averages['setup_on_time'], (3, 2))
        self.assertEqual(averages['services_quality'], (1, 1))  # "Not applicable" is left out
        self.assertEqual(averages['lighting_quality'], (None, 0))
        self.assertEqual(results['composites'], {'vp': None, 'crew': 2.5, 'pricelist': None, 'overall': 1})
        written = {q.old_field: words for q, words in results['written']}
        self.assertCountEqual(written['comments'], ['Loud', 'Lovely'])
        self.assertEqual(written['work_order_method'], ['Emailed lnl@wpi.edu'])
        self.assertEqual(len(results['people']), 2)

    def test_more_written_questions_ask_the_database_no_more(self):
        def asked():
            with CaptureQueriesContext(connection) as queries:
                surveys.results(self.event)
            return len(queries)
        before = asked()
        written = next(q for q in SurveyQuestion.objects.all() if not q.is_rating)
        for number in range(3):
            written.pk, written.old_field, written.text = None, '', 'Anything else? (%d)' % number
            written.save()
        self.assertEqual(asked(), before)

    def test_the_answers_are_read_once(self):
        with self.assertNumQueries(5):  # the old answers, the new ones, their ratings, the questions, what was written
            surveys.results(self.event)

    def test_nobody_has_answered(self):
        self.assertIsNone(surveys.results(past_event()))

    def test_the_event_page_says_whether_the_survey_will_go_out(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_hidden_event', 'view_posteventsurveyresults')))
        for values, words in (({}, 'Will be sent'), ({'state': State.CONFIRMED}, 'Will be sent'),
                              ({'state': State.CANCELLED}, 'Will not be sent'), ({'days': 31}, 'Will not be sent'),
                              ({'contact': None}, 'Will not be sent: the requester has no email address'),
                              ({'survey_sent': True}, 'Sent')):
            page = self.client.get(reverse('events:detail', args=[past_event(**values).pk]))
            self.assertContains(page, '<td>%s</td>' % words, html=True, msg_prefix=str(values))

    def test_who_sees_the_results(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        url = reverse('events:detail', args=[self.event.pk])
        self.assertNotContains(self.client.get(url), 'Lovely')
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.assertContains(self.client.get(url), 'Lovely')

    def test_dashboard_with_no_answers(self):
        Event2019.objects.update(datetime_start=timezone.now() - 400 * DAY)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_posteventsurveyresults', 'view_events')))
        self.assertContains(self.client.get(reverse('survey-dashboard')), 'No survey answers in the past year.')

    def test_the_dashboard_counts_only_events_that_were_asked(self):
        past_event()
        # Never asked, so not in the response rate: the box is off, nobody to ask, canceled with its costs billed
        past_event(send_survey=False), past_event(contact=None), past_event(state=State.REVIEWED, costs_billed=True)
        hidden = past_event(event_name='Secret Show', visibility='officers')
        old_answers(hidden, hidden.contact, services_quality=0)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_posteventsurveyresults', 'view_events')))
        page = self.client.get(reverse('survey-dashboard'))
        self.assertOk(page)
        self.assertEqual((page.context['num_eligible_events'], page.context['num_events']), (2, 1))
        self.assertEqual(page.context['response_rate'], 50)
        self.assertEqual([area['average'] for area in page.context['areas']], [None, 2.5, None, 1])
        self.assertNotContains(page, 'Secret Show')
        # Solid lines: the chart library draws them half see-through, too pale for a white page or a dark one.
        lines = [line for area in page.context['areas'] for line in area['chart'].get_datasets()]
        self.assertTrue(lines)
        self.assertContains(page, 'role="img"', count=4)  # each canvas has a name
        self.assertEqual([line['borderColor'] for line in lines if not line['borderColor'].endswith(',1)')], [])
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertContains(self.client.get(reverse('survey-dashboard')), 'Secret Show')


class GroupSurveyTests(ViewTestCase):
    """A group with One survey for the whole group: one email to each requester once its last event is over, answers kept
    on its last event and counted once (docs/plans/group-tabs.md, G5 to G8)."""
    def setUp(self):
        super().setUp()
        self.group = EventGroup.objects.create(name='Spring Weekend', payer=OrgFactory.create())
        self.first = past_event(days=3, group=self.group, contact=self.user)
        self.last = past_event(days=1, group=self.group, contact=self.user)
        self.other = past_event(days=2, group=self.group, contact=UserFactory.create(email='other@example.com'),
                                event_name='Spring Concert')

    def test_one_survey_to_each_requester_once_all_are_over(self):
        self.assertFalse(surveys.due().exists())  # none of its events on their own
        self.last.state = State.CONFIRMED
        self.last.save()
        self.assertEqual(surveys.group_due(), [])  # one still to happen
        self.last.state = State.HAPPENED
        self.last.save()
        mail.outbox = []
        self.assertEqual(jobs.send_surveys(), '1 survey sent.')
        self.assertEqual(jobs.send_surveys(), '')
        self.assertCountEqual([m.to for m in mail.outbox], [[self.user.email], ['other@example.com']])
        self.assertIn('/group/%d/survey/?key=%s' % (self.group.pk, surveys.group_key_for(self.group)),
                      mail.outbox[0].body)
        self.assertEqual(surveys.plan(Event2019.objects.get(pk=self.first.pk)), "Asked with its group")

    def test_answering_keeps_it_on_the_last_event(self):
        url = reverse('my:group-survey', args=[self.group.pk])
        answers = {'question_%d' % q.pk: 3 if q.is_rating else 'Thanks' for q in surveys.group_questions(self.group)}
        self.assertRedirects(self.client.post(url, answers), reverse('my:survey-success'))
        response = SurveyResponse.objects.get()
        self.assertEqual((response.event, response.group), (self.last, self.group))
        self.assertContains(self.client.get(url), 'already taken this survey')
        # Counted once: on the last event, and on the group's Survey tab
        self.assertEqual(set(surveys.ratings([self.first, self.last, self.other])), {self.last.pk})
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_posteventsurveyresults')))
        self.assertContains(self.client.get(reverse('events:group', args=[self.group.pk])), 'People who have taken the survey')
        # Someone with nothing to do with it, and no link, may not answer
        self.client.force_login(UserFactory.create(is_superuser=False))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_taken_out_after_the_groups_survey_it_is_not_asked_again(self):
        from events.groups import join
        EventGroup.objects.filter(pk=self.group.pk).update(survey_sent=True)
        join(Event2019.objects.get(pk=self.first.pk), None, self.user)
        self.assertFalse(surveys.due().exists())

    def test_adding_an_event_after_the_survey_went_warns(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_event_groups', 'view_events')))
        EventGroup.objects.filter(pk=self.group.pk).update(survey_sent=True)
        late = past_event(days=1, event_name='Late Night')
        page = self.client.post(reverse('events:group-add', args=[self.group.pk]), {'events': [late.pk]}, follow=True)
        self.assertContains(page, 'survey went out already')

    def test_the_page_names_only_the_events_they_can_see(self):
        from events.visibility import can_view
        page = self.client.get(reverse('my:group-survey', args=[self.group.pk]))
        self.assertEqual([each.pk for each in page.context['events']],
                         [each.pk for each in surveys.surveyed(self.group) if can_view(self.user, each)])
        with mock.patch('events.views.my.can_view', side_effect=lambda user, event: event.pk != self.other.pk):
            page = self.client.get(reverse('my:group-survey', args=[self.group.pk]))
        self.assertNotContains(page, self.other.event_name)

    def test_a_requester_already_surveyed_is_not_asked_again(self):
        Event2019.objects.filter(pk=self.first.pk).update(survey_sent=True)
        self.assertEqual([person.email for person in surveys.group_recipients(self.group)], ['other@example.com'])

    def test_unticked_its_events_are_surveyed_on_their_own(self):
        self.group.one_survey = False
        self.group.save()
        self.assertEqual(surveys.due().count(), 3)
        self.assertEqual(surveys.group_due(), [])
        self.group.survey_sent = True  # its one survey went before it was unticked
        self.group.save()
        self.assertFalse(surveys.due().exists())

    def test_ticking_it_late_warns_of_the_events_already_surveyed(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_event_groups', 'view_events')))
        Event2019.objects.filter(pk=self.first.pk).update(survey_sent=True)
        EventGroup.objects.filter(pk=self.group.pk).update(one_survey=False)
        page = self.client.post(reverse('events:group-edit', args=[self.group.pk]),
                                {'name': 'Spring Weekend', 'payer': self.group.payer_id, 'one_survey': 'on'}, follow=True)
        self.assertContains(page, 'already had its own survey')


class OtherJobTests(TestCase):
    def test_25live_links_are_found_later(self):
        tomorrow = timezone.now() + DAY
        event = Event2019Factory.create(reference_code='2030-ABCDEF', datetime_end=tomorrow)
        Event2019Factory.create(reference_code='', datetime_end=tomorrow)
        with mock.patch('events.jobs.find_event_id', side_effect=LookupFailed('slow')):
            self.assertIn("didn't answer", jobs.find_25live_events())
        with mock.patch('events.jobs.find_event_id', return_value=42) as find:
            self.assertEqual(jobs.find_25live_events(), '1 event found.')
            self.assertEqual(jobs.find_25live_events(), '')
        find.assert_called_once_with('2030-ABCDEF')
        self.assertEqual(Event2019.objects.get(pk=event.pk).event_id, 42)

    def test_the_vp_hears_each_week_what_is_waiting_for_review(self):
        """The longest over first, with tests and reviewed events left out (#858)."""
        self.assertEqual(jobs.to_review(), '')
        past_event(3, event_name='Recent Gala')
        past_event(40, event_name='Old Gala')
        past_event(5, event_name='Reviewed Gala', state=State.REVIEWED)
        past_event(5, event_name='Trial Run', kind=EventKind.for_purpose(EventKind.Purpose.TEST))
        mail.outbox = []
        self.assertEqual(jobs.to_review(), '2 events waiting for review.')
        email = mail.outbox[0]
        self.assertEqual((email.subject, email.to), ('2 events waiting for billing review', ['gr-lnl-vp-db@wpi.edu']))
        self.assertLess(email.body.index('Old Gala'), email.body.index('Recent Gala'))
        self.assertRegex(email.body, r'\(over (39|40|41) days\)')  # by the calendar, so a clock change can make it one more or less
        self.assertIn('status=pending-review', email.body)
        for other in ('Reviewed Gala', 'Trial Run'):
            self.assertNotIn(other, email.body)

    def test_the_vp_hears_about_events_nobody_pays_for(self):
        soon = timezone.now() + 5 * DAY

        def event(name, **values):
            return Event2019Factory.create(**dict(dict(event_name=name, state=State.CONFIRMED, datetime_start=soon,
                                                       datetime_end=soon), **values))
        event('Unpaid Gala')
        event('Paid Gala', billing_org=OrgFactory.create())
        event('Client Gala').org.add(OrgFactory.create(name='Masque'))  # with no payer, the client pays
        event('Our Film', lnl_own=True)
        event('Far Gala', datetime_start=soon + 30 * DAY, datetime_end=soon + 30 * DAY)
        event('Asked Gala', state=State.REQUESTED)
        mail.outbox = []
        self.assertEqual(jobs.missing_payers(), '1 event with no payer.')
        body = mail.outbox[0].body
        self.assertIn('Unpaid Gala', body)
        for other in ('Paid Gala,', 'Client Gala', 'Our Film', 'Far Gala', 'Asked Gala'):
            self.assertNotIn('- ' + other, body)


class SurveyLastPageTests(ViewTestCase):
    def test_thanks_and_a_way_out(self):
        page = self.client.get(reverse('my:survey-success'))
        self.assertContains(page, "Thank you!")
        self.assertContains(page, 'href="mailto:lnl@wpi.edu"')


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
