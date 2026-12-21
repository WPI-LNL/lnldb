"""Calls for crew chief interest, exec's side: making a call, putting events and groups in it, its cards, and moving it
from draft to closed (docs/plans/cc-interest.md, Phase 1)."""
import datetime

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import calls
from events.models import CallChoice, CallQuestion, CrewCall, EventGroup, EventKind
from events.states import State

from .generators import CategoryFactory, Event2019Factory, ServiceFactory, ServiceInstanceFactory

DAY = datetime.timedelta(days=1)
# A one-pixel GIF, for the picture
GIF = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00'
       b'\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


class CallTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='make_crew_calls'))
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.lights = CategoryFactory.create(name='Lighting', order=2)
        self.call = calls.start(self.user, CrewCall(title='C term'))

    def show(self, name, days=10, services=(), **values):
        start = timezone.now() + days * DAY
        event = Event2019Factory.create(**dict(dict(
            event_name=name, state=State.CONFIRMED, datetime_start=start, datetime_end=start + DAY / 8,
            visibility='members'), **values))
        for category in services:
            ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category))
        return event

    def test_a_call_keeps_its_own_copy_of_the_standard_questions(self):
        standard = CallQuestion.objects.filter(call__isnull=True, option__isnull=True)
        self.assertEqual(self.call.questions.count(), standard.filter(active=True).count())
        self.assertTrue(self.call.questions.filter(kind=CallQuestion.DEPARTMENTS, required=True).exists())
        standard.update(text='Changed')
        self.assertFalse(self.call.questions.filter(text='Changed').exists())
        standard.update(active=False)
        self.assertFalse(calls.start(self.user, CrewCall(title='Later')).questions.exists())

    def test_an_event_starts_with_a_choice_for_each_department_it_books(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.lights, self.sound, self.sound]))
        self.assertEqual([str(choice) for choice in option.choices.all()], ['Sound', 'Lighting'])
        self.assertEqual(option.services.count(), 3)

    def test_a_group_is_one_option_for_all_its_days(self):
        group = EventGroup.objects.create(name='Orientation setup')
        self.show('Day 1', group=group, services=[self.sound])
        self.show('Day 2', days=11, group=group, services=[self.lights])
        self.show('On its own')
        self.show('A film', kind=EventKind.objects.get(purpose=EventKind.Purpose.FILM))
        self.assertEqual([event.event_name for event in calls.upcoming_events()], ['On its own'])
        self.assertEqual(list(calls.upcoming_groups()), [group])
        option = calls.add(self.call, group=group)
        self.assertEqual([str(choice) for choice in option.choices.all()], ['Sound', 'Lighting'])
        self.assertEqual(len(calls.card(option)['events']), 2)

    def test_what_exec_is_warned_of(self):
        hidden = calls.add(self.call, event=self.show('Hidden', state=State.REQUESTED, visibility='officers',
                                                      visibility_by_hand=True))
        self.assertFalse(calls.members_see(hidden))
        self.assertEqual(calls.warnings(hidden), [
            "Members can't see this event yet, so it is left off their view of the call.", "Not confirmed yet.",
            "Nothing to tick: it books no services yet. Add a department."])
        self.assertEqual(calls.warnings(calls.add(self.call, event=self.show('Fine', services=[self.sound]))), [])

    def test_the_moves(self):
        for to in (CrewCall.PUBLISHED, CrewCall.OPEN, CrewCall.CLOSED, CrewCall.OPEN):
            calls.move(self.call, to)
        self.assertEqual(self.call.state, CrewCall.OPEN)
        with self.assertRaises(calls.Refused):
            calls.move(self.call, CrewCall.DRAFT)

    def test_a_call_closes_at_its_time_and_reopening_clears_it(self):
        self.call.closes = timezone.now() - DAY
        self.call.status = CrewCall.PUBLISHED
        with self.assertRaises(calls.Refused):
            calls.move(self.call, CrewCall.OPEN)  # its time has already passed
        self.call.status = CrewCall.OPEN
        self.assertEqual(self.call.state, CrewCall.CLOSED)
        calls.move(self.call, CrewCall.OPEN)
        self.assertIsNone(self.call.closes)
        self.assertEqual(self.call.state, CrewCall.OPEN)

    def test_only_a_draft_is_deleted(self):
        url = reverse('events:call-delete', args=[self.call.pk])
        calls.move(self.call, CrewCall.PUBLISHED)
        self.client.post(url)
        self.assertTrue(CrewCall.objects.filter(pk=self.call.pk).exists())
        calls.move(self.call, CrewCall.DRAFT)
        self.client.post(url)
        self.assertFalse(CrewCall.objects.filter(pk=self.call.pk).exists())

    def test_the_pages_need_the_permission(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        pages = [reverse('events:calls'), reverse('events:call-new'), self.call.get_absolute_url(),
                 reverse('events:call-edit', args=[self.call.pk]), reverse('events:call-add', args=[self.call.pk]),
                 reverse('events:call-questions', args=[self.call.pk]), reverse('events:call-option', args=[option.pk])]
        for page in pages:
            self.assertOk(self.client.get(page))
        self.user.user_permissions.clear()
        self.user = type(self.user).objects.get(pk=self.user.pk)
        for page in pages:
            self.assertOk(self.client.get(page), 403)

    def test_making_a_call_and_adding_events(self):
        self.client.post(reverse('events:call-new'), {'title': 'D term', 'intro': 'Pick what you like'})
        made = CrewCall.objects.get(title='D term')
        self.assertEqual(made.made_by, self.user)
        self.assertEqual(made.state, CrewCall.DRAFT)
        event = self.show('Concert', services=[self.sound])
        hidden = self.show('Hidden', visibility='officers', visibility_by_hand=True)
        response = self.client.post(reverse('events:call-add', args=[made.pk]), {'events': [event.pk, hidden.pk]},
                                    follow=True)
        self.assertContains(response, "Members can&#x27;t see Hidden yet")
        self.assertEqual(made.options.count(), 2)
        self.assertNotContains(self.client.get(reverse('events:call-add', args=[made.pk])), 'Concert')

    def test_splitting_a_department_and_adding_a_question_on_a_card(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        choice = option.choices.get()
        data = {
            'order': 10, 'note_label': 'Why this one?', 'picture': SimpleUploadedFile('stage.gif', GIF, 'image/gif'),
            'choices-TOTAL_FORMS': 2, 'choices-INITIAL_FORMS': 1, 'choices-MIN_NUM_FORMS': 0,
            'choices-MAX_NUM_FORMS': 1000,
            'choices-0-id': choice.pk, 'choices-0-option': option.pk, 'choices-0-department': self.sound.pk,
            'choices-0-role': 'FOH', 'choices-0-pitch': 'A big mix',
            'choices-1-option': option.pk, 'choices-1-department': self.sound.pk, 'choices-1-role': 'Monitors',
            'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0, 'questions-MIN_NUM_FORMS': 0,
            'questions-MAX_NUM_FORMS': 1000,
            'questions-0-text': 'Which night?', 'questions-0-kind': 'ticks', 'questions-0-choices': 'Fri\nSat'}
        self.assertRedirects(self.client.post(reverse('events:call-option', args=[option.pk]), data),
                             self.call.get_absolute_url() + '#option-%d' % option.pk)
        self.assertEqual([str(choice) for choice in option.choices.all()], ['Sound (FOH)', 'Sound (Monitors)'])
        self.assertEqual(option.questions.get().choice_list, ['Fri', 'Sat'])
        self.assertNotIn(option.questions.get(), self.call.questions.all())
        option.refresh_from_db()
        self.assertOk(self.client.get(option.picture.url), binary=True)
        self.assertContains(self.client.get(self.call.get_absolute_url()), 'A big mix')

    def test_tick_boxes_need_their_list(self):
        data = {'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0, 'questions-MIN_NUM_FORMS': 0,
                'questions-MAX_NUM_FORMS': 1000, 'questions-0-text': 'Which?', 'questions-0-kind': 'ticks'}
        response = self.client.post(reverse('events:call-questions', args=[self.call.pk]), data)
        self.assertContains(response, 'List what can be ticked')

    def test_removing_a_card(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        self.client.post(reverse('events:call-option-remove', args=[option.pk]))
        self.assertFalse(self.call.options.exists())
        self.assertFalse(CallChoice.objects.exists())
