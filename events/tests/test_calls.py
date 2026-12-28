"""Calls for crew chief interest (docs/plans/cc-interest.md): making a call, its cards and moving it from draft to closed,
members answering it, and making crew chiefs from the answers."""
import datetime

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from data.tests.util import ViewTestCase
from events import calls
from events.crew import save_group_position
from events.forms import CallAnswerForm
from events.models import (CallAnswer, CallChoice, CallReply, CallOption, CallQuestion, CrewCall, Event2019,
                           EventGroup, EventKind, EventOccurrence, OptionAnswer, Position)
from events.states import State

from .generators import (CategoryFactory, crew_row, Event2019Factory, ServiceFactory, ServiceInstanceFactory,
                         UserFactory)

DAY = datetime.timedelta(days=1)
# A one-pixel GIF, for the picture
GIF = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00'
       b'\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


class CallTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('make_crew_calls', 'view_events', 'view_hidden_event')))
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.lights = CategoryFactory.create(name='Lighting', order=2)
        self.call = calls.start(self.user, CrewCall(title='C term'))

    def show(self, name, days=10, services=(), **values):
        start = timezone.now() + days * DAY
        event = Event2019Factory.create(**{
            'event_name': name, 'state': State.CONFIRMED, 'datetime_start': start, 'datetime_end': start + DAY / 8,
            'visibility': 'members', **values})
        for category in services:
            ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category))
        return event

    def test_each_event_gets_its_own_copy_of_the_standard_questions(self):
        standard = CallQuestion.objects.filter(call__isnull=True, option__isnull=True)
        self.assertFalse(self.call.questions.exists())  # the four seeded are all asked about each event
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        self.assertEqual(option.questions.count(), standard.filter(active=True).count())
        # The card's tick boxes already ask which services (cc-interest C31)
        self.assertFalse(option.questions.filter(kind=CallQuestion.DEPARTMENTS).exists())
        standard.update(text='Changed')
        self.assertFalse(option.questions.filter(text='Changed').exists())
        once = standard.filter(active=True).first()
        standard.exclude(pk=once.pk).update(active=False)
        standard.filter(pk=once.pk).update(per_event=False)
        later = calls.start(self.user, CrewCall(title='Later'))
        self.assertEqual([question.text for question in later.questions.all()], ['Changed'])
        self.assertFalse(calls.add(later, event=self.show('Gala', services=[self.sound])).questions.exists())

    def test_an_event_starts_with_a_choice_for_each_department_it_books(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.lights, self.sound, self.sound]))
        self.assertEqual([str(choice) for choice in option.choices.all()], ['Sound', 'Lighting'])
        self.assertEqual(option.services.count(), 3)
        card = calls.card(option)
        self.assertEqual([len(choice.booked) for choice in card['choices']], [2, 1])
        self.assertEqual(card['departments'], [])
        # a department with nothing to tick keeps its own line; a split one lists its services once, at its first
        option.choices.filter(department=self.lights).delete()
        option.choices.update(role='FOH')
        CallChoice.objects.create(option=option, department=self.sound, role='Monitors', order=99)
        card = calls.card(option)
        self.assertEqual([len(choice.booked) for choice in card['choices']], [2, 0])
        self.assertEqual([(str(department), len(services)) for department, services in card['departments']],
                         [('Lighting', 1)])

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

    def test_adding_shows_where_each_event_and_group_stands(self):
        self.show('Asked for', state=State.REQUESTED, visibility='officers', visibility_by_hand=True)
        group = EventGroup.objects.create(name='Orientation setup')
        self.show('Day 1', group=group)
        self.show('Day 2', days=11, group=group, state=State.REQUESTED)
        response = self.client.get(reverse('events:call-add', args=[self.call.pk]))
        self.assertContains(response, 'Requested</span> <span class="lnl-tag lnl-tag-warn">Members can')
        self.assertContains(response, '1 of 2 confirmed')

    def test_what_exec_is_warned_of(self):
        hidden = calls.add(self.call, event=self.show('Hidden', state=State.REQUESTED, visibility='officers',
                                                      visibility_by_hand=True))
        self.assertFalse(calls.members_see(hidden))
        self.assertEqual(calls.warnings(hidden), [
            "Members can't see this event yet, so it is left off their view of the call.", "Not confirmed yet.",
            "Nothing to tick: it books no services yet. Add a department."])
        self.assertEqual(calls.warnings(calls.add(self.call, event=self.show('Fine', services=[self.sound]))), [])

    def test_a_call_moves_on_and_reopens_but_never_goes_back_to_draft(self):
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

    def test_the_introduction_is_markdown(self):
        self.call.intro = 'Read **this** first'
        self.call.save()
        self.assertContains(self.client.get(self.call.get_absolute_url()), '<strong>this</strong>')

    def test_the_pages_need_the_permission(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        pages = [reverse('events:call-new'), reverse('events:call-edit', args=[self.call.pk]),
                 reverse('events:call-add', args=[self.call.pk]), reverse('events:call-questions', args=[self.call.pk]),
                 reverse('events:call-option', args=[option.pk])]
        for page in pages + [self.call.get_absolute_url()]:
            self.assertOk(self.client.get(page))
        self.user.user_permissions.remove(Permission.objects.get(codename='make_crew_calls'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        for page in pages:
            self.assertOk(self.client.get(page), 403)
        # A member is sent to the members' page, where a draft isn't there yet
        answer = reverse('events:call-answer', args=[self.call.pk])
        self.assertRedirects(self.client.get(self.call.get_absolute_url()), answer, target_status_code=404)
        self.assertNotContains(self.client.get(reverse('events:calls')), 'C term')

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

    def test_a_maker_who_cant_see_hidden_events_doesnt_find_them_here(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='view_hidden_event'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        event = self.show('Concert')
        hidden = self.show('Hidden', visibility='officers', visibility_by_hand=True)
        page = self.client.get(reverse('events:call-add', args=[self.call.pk]))
        self.assertContains(page, 'Concert')
        self.assertNotContains(page, 'Hidden')
        self.client.post(reverse('events:call-add', args=[self.call.pk]), {'events': [event.pk, hidden.pk]})
        self.assertEqual([option.event for option in self.call.options.all()], [event])

    def test_splitting_a_department_and_adding_a_question_on_a_card(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        choice = option.choices.get()
        data = {
            'order': 10, 'picture': SimpleUploadedFile('stage.gif', GIF, 'image/gif'),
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
        night = option.questions.get(text='Which night?')
        self.assertEqual(night.choice_list, ['Fri', 'Sat'])
        self.assertNotIn(night, self.call.questions.all())
        event = Event2019.objects.get(pk=option.event_id)  # the picture is the event's, for its slides too
        self.assertOk(self.client.get(event.picture.url), binary=True)
        self.assertContains(self.client.get(self.call.get_absolute_url()), 'A big mix')

    def test_a_card_lists_the_parts_on_the_calendar_or_the_groups_events(self):
        event = self.show('Concert', services=[self.sound])
        EventOccurrence.objects.create(event=event, name='Rehearsal', start=event.datetime_start - DAY,
                                       end=event.datetime_start - DAY / 2)
        EventOccurrence.objects.create(event=event, name='Load-in', start=event.datetime_start - DAY,
                                       end=event.datetime_start - DAY / 2, display_on_cal=False)
        calls.add(self.call, event=event)
        group = EventGroup.objects.create(name='Fest')
        self.show('Fest night one', group=group, services=[self.sound])
        calls.add(self.call, group=group)
        page = self.client.get(self.call.get_absolute_url())
        self.assertContains(page, 'Rehearsal · ')
        self.assertNotContains(page, 'Load-in')
        self.assertContains(page, 'Fest night one · ')

    def test_tick_boxes_need_their_list(self):
        data = {'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0, 'questions-MIN_NUM_FORMS': 0,
                'questions-MAX_NUM_FORMS': 1000, 'questions-0-text': 'Which?', 'questions-0-kind': 'ticks'}
        response = self.client.post(reverse('events:call-questions', args=[self.call.pk]), data)
        self.assertContains(response, 'List what can be ticked')

    def lines(self, option, *removed):
        """What a card's page sends back untouched, with some lines removed."""
        page = self.client.get(reverse('events:call-option', args=[option.pk])).context
        data = {'order': option.order, 'opened': page['form'].opened_with}
        for name in ('choices', 'questions'):
            formset = page[name]
            data.update({'%s-TOTAL_FORMS' % name: len(formset), '%s-INITIAL_FORMS' % name: len(formset)})
            for form in formset:
                data.update({form.add_prefix(box): form[box].value() or '' for box in form.fields if box != 'required'})
                data[form.add_prefix('opened')] = form.opened_with
                if form.instance in removed:
                    data[form.add_prefix('DELETE')] = 'on'
        return data

    def test_removing_what_members_answered_asks_first(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound, self.lights]))
        sound, lighting = option.choices.all()
        question = option.questions.first()
        answer = CallAnswer.objects.create(call=self.call, person=self.user)
        OptionAnswer.objects.create(answer=answer, option=option).choices.add(sound)
        CallReply.objects.create(answer=answer, question=question, text='Yes')
        page = reverse('events:call-option', args=[option.pk])
        self.assertRedirects(self.client.post(page, self.lines(option, lighting)), self.call.get_absolute_url() +
                             '#option-%d' % option.pk)  # nobody ticked it
        data = self.lines(option, sound, question)
        response = self.client.post(page, data)
        self.assertContains(response, 'Sound: 1 ticked it')
        self.assertContains(response, escape('%s: 1 answered it' % question))
        self.assertTrue(option.choices.exists())
        self.client.post(page, {**data, 'losing': response.context['losing_keys']})
        self.assertFalse(option.choices.exists())
        self.assertFalse(CallReply.objects.exists())

    def test_giving_a_choice_to_another_department_asks_first_and_drops_its_ticks(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        choice = option.choices.get()
        answer = CallAnswer.objects.create(call=self.call, person=self.user)
        OptionAnswer.objects.create(answer=answer, option=option).choices.add(choice)
        page = reverse('events:call-option', args=[option.pk])
        data = {**self.lines(option), 'choices-0-department': self.lights.pk}
        response = self.client.post(page, {**data, 'picture': SimpleUploadedFile('a.gif', GIF, 'image/gif')})
        self.assertContains(response, 'Sound: 1 ticked it')
        self.assertContains(response, 'Choose the picture again')
        self.assertEqual((option.choices.get().department, choice.answers.count()), (self.sound, 1))
        self.client.post(page, {**data, 'losing': response.context['losing_keys']})
        self.assertEqual((option.choices.get().department, choice.answers.count()), (self.lights, 0))

    def test_two_people_changing_a_card(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        page, choice = reverse('events:call-option', args=[option.pk]), option.choices.get()
        opened = self.lines(option)
        option.choices.update(pitch='Theirs')
        self.client.post(page, {**opened, 'order': 7})
        choice.refresh_from_db()
        option.refresh_from_db()
        self.assertEqual((choice.pitch, option.order), ('Theirs', 7))  # a box untouched here keeps theirs
        response = self.client.post(page, {**opened, 'order': 7, 'choices-0-pitch': 'Mine'})
        self.assertContains(response, 'It is now: Theirs')
        choice.refresh_from_db()
        self.assertEqual(choice.pitch, 'Theirs')

    def test_removing_a_card(self):
        option = calls.add(self.call, event=self.show('Concert', services=[self.sound]))
        self.client.post(reverse('events:call-option-remove', args=[option.pk]))
        self.assertFalse(self.call.options.exists())
        self.assertFalse(CallChoice.objects.exists())


class AnswerTests(ViewTestCase):
    """Members reading a call and answering it."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.user.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.lights = CategoryFactory.create(name='Lighting', order=2)
        exec_ = UserFactory.create()
        self.call = calls.start(exec_, CrewCall(title='C term'))
        # A departments question on the card, which the seeded one no longer is (C31), to answer below
        CallQuestion.objects.filter(kind=CallQuestion.DEPARTMENTS, call=None, option=None).update(active=True)
        start = timezone.now() + 10 * DAY
        self.event = Event2019Factory.create(event_name='Concert', state=State.CONFIRMED, datetime_start=start,
                                             datetime_end=start + DAY / 8, visibility='members')
        ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=self.sound))
        self.option = calls.add(self.call, event=self.event)
        self.foh = self.option.choices.get()
        self.foh.role = 'FOH'
        self.foh.save()
        self.monitors = CallChoice.objects.create(option=self.option, department=self.sound, role='Monitors')
        self.night = CallQuestion.objects.create(option=self.option, text='Which night?', kind='ticks',
                                                 choices='Fri\nSat', required=True)
        self.page = reverse('events:call-answer', args=[self.call.pk])
        self.services = self.option.questions.get(kind=CallQuestion.DEPARTMENTS)

    def post(self, **values):
        data = {'q%d' % self.services.pk: ['Sound'], 'o%d' % self.option.pk: [self.foh.pk, self.monitors.pk],
                'q%d' % self.night.pk: ['Sat']}
        data.update(values)
        return self.client.post(self.page, data)

    def test_members_read_it_once_published_and_answer_once_open(self):
        self.assertOk(self.client.get(self.page), 404)
        calls.move(self.call, CrewCall.PUBLISHED)
        self.assertContains(self.client.get(self.page), 'Answers open soon')
        self.assertContains(self.client.get(reverse('events:calls')), 'C term')
        self.assertOk(self.post(), 403)
        calls.move(self.call, CrewCall.OPEN)
        self.assertEqual(calls.waiting(self.user), [self.call])
        self.assertContains(self.client.get(reverse('home')), 'Want to be a crew chief?')
        self.assertRedirects(self.post(), self.page)
        answer = CallAnswer.objects.get(call=self.call, person=self.user)
        mine = answer.options.get()
        self.assertEqual(set(mine.choices.all()), {self.foh, self.monitors})
        self.assertEqual(answer.replies.get(question=self.night).text, 'Sat')
        self.assertEqual(answer.replies.get(question=self.services).text, 'Sound')
        self.assertEqual(calls.waiting(self.user), [])
        calls.move(self.call, CrewCall.CLOSED)
        self.assertOk(self.client.get(self.page), 404)

    def test_changing_an_answer_and_unticking_everything(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.post()
        self.post(**{'o%d' % self.option.pk: [], 'q%d' % self.night.pk: []})
        self.assertEqual(CallAnswer.objects.count(), 1)
        self.assertFalse(OptionAnswer.objects.exists())

    def test_a_canceled_card_takes_no_ticks(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        Event2019.objects.filter(pk=self.option.event_id).update(state=State.CANCELLED)
        self.assertRedirects(self.post(), self.page)
        self.assertFalse(OptionAnswer.objects.exists())

    def test_a_cards_required_question_only_for_those_who_tick_it(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.assertContains(self.post(**{'q%d' % self.night.pk: []}), 'Answer this for Concert, or untick it.')
        self.assertFalse(CallAnswer.objects.exists())
        self.assertRedirects(self.post(**{'q%d' % self.night.pk: [], 'o%d' % self.option.pk: []}), self.page)

    def test_exec_isnt_told_who_may_answer_a_call_that_isnt_open(self):
        self.user.user_permissions.add(Permission.objects.get(codename='make_crew_calls'))
        self.user.groups.clear()
        self.assertNotContains(self.client.get(self.page), 'only they answer')
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.assertContains(self.client.get(self.page), 'only they answer')

    def test_only_those_who_may_be_chief_answer(self):
        self.user.groups.clear()
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.assertContains(self.client.get(self.page), 'Only active members, alumni and officers')
        self.assertOk(self.post(), 403)
        self.assertEqual(calls.waiting(self.user), [])

    def test_a_card_with_nothing_to_tick_asks_nothing(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.option.choices.all().delete()
        self.assertNotContains(self.client.get(self.page), 'Which night?')

    def test_a_card_members_cant_see_is_left_off(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        self.event.picture = SimpleUploadedFile('stage.gif', GIF, 'image/gif')
        self.event.save()
        Event2019.objects.filter(pk=self.event.pk).update(visibility='officers')
        self.assertNotContains(self.client.get(self.page), 'Concert')
        self.assertOk(self.client.get(self.event.picture.url), 403)

    def test_a_groups_card_has_only_the_events_members_can_see(self):
        self.user.user_permissions.add(Permission.objects.get(codename='see_crew_interest'))
        group = EventGroup.objects.create(name='Example weekend', picture=SimpleUploadedFile('stage.gif', GIF, 'image/gif'))
        start = timezone.now() + 10 * DAY
        days = [Event2019Factory.create(
            event_name=name, state=State.CONFIRMED, datetime_start=start, datetime_end=start + DAY / 8, group=group,
            visibility=visibility) for name, visibility in (('First day', 'members'), ('Second day', 'officers'))]
        for day, department in zip(days, (self.sound, self.lights)):
            ServiceInstanceFactory.create(event=day, service=ServiceFactory.create(category=department,
                                                                                   longname='%s rig' % department))
        option = calls.add(self.call, group=group)
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        sound, lighting = option.choices.all()
        OptionAnswer.objects.create(answer=CallAnswer.objects.create(call=self.call, person=UserFactory.create()),
                                    option=option).choices.add(sound, lighting)
        answers = reverse('events:call-answers', args=[self.call.pk])
        given = '<h4 class="lnl-call-pick-title">Lighting'
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        self.assertNotContains(self.client.get(answers), given)
        give = {'choice': sound.pk, 'person': self.user.pk}
        self.assertOk(self.client.post(answers, give), 403)  # it would go on every event of the group
        for left_out in ('Second day', 'Lighting rig', 'value="%d"' % lighting.pk):
            self.assertNotContains(self.client.get(self.page), left_out)
        self.assertContains(self.client.get(self.page), 'First day · ')
        self.assertOk(self.client.get(group.picture.url), binary=True)
        self.post(**{'o%d' % option.pk: [lighting.pk]})
        self.assertFalse(CallAnswer.objects.filter(person=self.user).exists())

        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertContains(self.client.get(answers), given)
        self.assertRedirects(self.client.post(answers, give), answers + '#option-%d' % option.pk)
        self.assertNotContains(self.client.get(self.page), 'Second day')  # as members see it
        self.user.user_permissions.add(Permission.objects.get(codename='make_crew_calls'))
        page = self.client.get(self.call.get_absolute_url())
        self.assertContains(page, 'Second day · ')
        self.assertContains(page, escape(calls.PART_HIDDEN % 1))

        self.user.user_permissions.remove(*Permission.objects.filter(codename__in=('view_hidden_event', 'make_crew_calls')))
        Event2019.objects.filter(pk=days[0].pk).update(visibility='officers')
        self.assertNotContains(self.client.get(answers), 'Example weekend')
        self.assertOk(self.client.get(group.picture.url), 403)

    def test_a_tick_on_something_left_off_stays(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.post()
        form = CallAnswerForm({'o%d' % self.option.pk: [self.foh.pk], 'q%d' % self.night.pk: ['Fri'],
                               'q%d' % self.services.pk: ['Sound']}, call=self.call,
                              options=[self.option], answer=CallAnswer.objects.get())
        self.option.left_out = {self.lights.pk}, set()
        self.monitors.department = self.lights
        self.monitors.save()
        self.assertTrue(form.is_valid())
        form.save(self.user)
        self.assertCountEqual(OptionAnswer.objects.get().choices.all(), [self.foh, self.monitors])

    def test_an_answer_sent_once_it_closed_shows_what_was_typed(self):
        self.assertOk(self.client.post(self.page), 404)  # a draft
        for status in (CrewCall.PUBLISHED, CrewCall.OPEN, CrewCall.CLOSED):
            calls.move(self.call, status)
        response = self.post(**{'q%d' % self.call.questions.first().pk: 'Two shows'} if self.call.questions.exists() else {})
        self.assertContains(response, 'has closed', status_code=409)
        self.assertContains(response, 'Sound (FOH), Sound (Monitors)', status_code=409)
        self.assertContains(response, '<dd>Sat</dd>', html=True, status_code=409)
        self.assertFalse(CallAnswer.objects.exists())
        self.assertOk(self.client.get(self.page), 404)

    def test_a_card_added_after_answering_is_marked(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        self.post()
        CallAnswer.objects.update(changed_on=timezone.now() - DAY)
        CallOption.objects.filter(pk=self.option.pk).update(added_on=timezone.now() - 2 * DAY)
        self.assertNotContains(self.client.get(self.page), 'Added since you answered')
        CallOption.objects.filter(pk=self.option.pk).update(added_on=timezone.now())
        self.assertContains(self.client.get(self.page), 'Added since you answered')


class ChoosingTests(ViewTestCase):
    """Exec reading the answers and making someone crew chief from them."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'see_crew_interest', 'assign_positions')))
        self.sound = CategoryFactory.create(name='Sound', order=1)
        self.call = calls.start(self.user, CrewCall(title='C term'))
        self.event = self.show('Concert')
        self.option = calls.add(self.call, event=self.event)
        self.choice = self.option.choices.get()
        self.choice.role = 'FOH'
        self.choice.save()
        self.member = UserFactory.create(email='member@example.com')
        self.member.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.answer(self.member, self.choice, 'Did it last year')
        self.page = reverse('events:call-answers', args=[self.call.pk])

    def show(self, name, days=10, **values):
        start = timezone.now() + days * DAY
        event = Event2019Factory.create(**{
            'event_name': name, 'state': State.CONFIRMED, 'datetime_start': start, 'datetime_end': start + DAY / 8,
            'visibility': 'members', **values})
        ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=self.sound))
        return event

    def answer(self, person, choice, reply=''):
        answer = CallAnswer.objects.get_or_create(call=self.call, person=person)[0]
        OptionAnswer.objects.create(answer=answer, option=choice.option).choices.add(choice)
        if reply:  # to the card's first question
            CallReply.objects.create(answer=answer, question=choice.option.questions.first(), text=reply)

    def test_someone_who_reads_answers_finds_them_once_the_call_closes(self):
        for status in (CrewCall.PUBLISHED, CrewCall.OPEN, CrewCall.CLOSED):
            calls.move(self.call, status)
        self.assertContains(self.client.get(reverse('events:calls')), self.page)
        # Its page is for members while it is out and for those who make calls, so the way back is the list
        self.assertNotContains(self.client.get(self.page), 'href="%s"' % self.call.get_absolute_url())

    def test_a_card_says_when_its_event_is_called_off_and_not_once_it_has_happened(self):
        for state, said in ((State.CANCELLED, 'Canceled'), (State.ACCEPTED, 'Not confirmed yet'), (State.REVIEWED, None)):
            Event2019.objects.filter(pk=self.event.pk).update(state=state)
            response = self.client.get(self.page)
            for words in ('Canceled', 'Not confirmed yet'):
                (self.assertContains if words == said else self.assertNotContains)(response, words)

    def test_the_pages_ask_no_more_for_more_cards_and_answers(self):
        self.user.user_permissions.add(Permission.objects.get(codename='make_crew_calls'))
        self.user.groups.add(Group.objects.get(name='Active'))
        for status in (CrewCall.PUBLISHED, CrewCall.OPEN):
            calls.move(self.call, status)

        def add(number):
            for _ in range(number):
                event = self.show('Another')
                crew_row(event=event, tier=Position.CHIEF, departments=[self.sound], person=self.member)
                group = EventGroup.objects.create(name='Fest')
                self.show('Fest night', group=group)
                person = UserFactory.create()
                for option in (calls.add(self.call, event=event), calls.add(self.call, group=group)):
                    self.answer(person, option.choices.get(), 'Yes')
        for name in ('call', 'call-answers', 'call-answer'):
            with self.subTest(name):
                self.assertQueriesHold(reverse('events:' + name, args=[self.call.pk]), add)
        self.assertQueriesHold(reverse('events:calls'), lambda number: [
            calls.add(calls.start(self.user, CrewCall(title='D term')), event=self.event) for _ in range(number)])

    def test_the_page_and_who_sees_it(self):
        response = self.client.get(self.page)
        self.assertContains(response, 'Did it last year')
        self.assertContains(response, 'ticked 1 in all')
        self.user.user_permissions.remove(Permission.objects.get(codename='see_crew_interest'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertOk(self.client.get(self.page), 403)

    def test_it_shows_what_helps_to_choose(self):
        past, same_week = self.show('Last year', days=-300), self.show('Same week', days=11)
        crew_row(event=past, person=self.member, tier=Position.CHIEF, departments=[self.sound])
        crew_row(event=same_week, person=self.member, roles=['A2'], departments=[self.sound])
        response = self.client.get(self.page)
        self.assertContains(response, 'Crew chief of Sound 1 time before')
        self.assertContains(response, 'That week: A2, Same week')
        self.assertContains(response, 'No valid trainings')

        def add(n):
            for i in range(n):
                person = UserFactory.create()
                person.groups.add(Group.objects.get(name='Active'))
                self.answer(person, self.choice)
        self.assertQueriesHold(self.page, add)

    def test_making_someone_chief_tells_nobody_unless_asked(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page, {'choice': self.choice.pk, 'person': self.member.pk})
        row = self.event.positions.get(person=self.member)
        self.assertEqual((row.tier, row.role, row.department), (Position.CHIEF, 'FOH', self.sound))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(calls.holders(self.choice), [self.member])
        other = UserFactory.create(email='other@example.com')
        other.groups.add(Group.objects.get(name='Active'))
        lights = CallChoice.objects.create(option=self.option, department=CategoryFactory.create(name='Lighting'))
        self.answer(other, lights)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page, {'choice': lights.pk, 'person': other.pk, 'tell': '1'})
        self.assertEqual([message.to for message in mail.outbox], [['other@example.com']])

    def test_a_wanted_row_is_filled_and_crew_in_the_department_keep_their_row(self):
        wanted = crew_row(event=self.event, tier=Position.CHIEF, departments=[self.sound])
        calls.give(self.choice, self.member)
        wanted.refresh_from_db()
        self.assertEqual((wanted.person, wanted.role), (self.member, 'FOH'))
        other = UserFactory.create()
        other.groups.add(Group.objects.get(name='Active'))
        theirs = crew_row(event=self.event, person=other, departments=[self.sound], roles=['A2'])
        calls.give(self.choice, other)
        theirs.refresh_from_db()
        self.assertEqual((theirs.tier, theirs.role), (Position.CHIEF, 'A2'))

    def test_the_wanted_row_with_the_choices_role_is_the_one_filled(self):
        monitors = crew_row(event=self.event, tier=Position.CHIEF, departments=[self.sound], roles=['Monitors'])
        front = crew_row(event=self.event, tier=Position.CHIEF, departments=[self.sound], roles=['FOH'])
        calls.give(self.choice, self.member)
        monitors.refresh_from_db()
        front.refresh_from_db()
        self.assertEqual((monitors.person, front.person), (None, self.member))
        other = UserFactory.create()
        other.groups.add(Group.objects.get(name='Active'))
        calls.give(self.choice, other)  # no row for FOH is left: Monitors stays wanted, and they get one of their own
        monitors.refresh_from_db()
        self.assertIsNone(monitors.person)
        self.assertEqual(self.event.positions.get(person=other).role, 'FOH')

    def test_a_groups_wanted_row_is_filled_on_it_and_on_its_days(self):
        group = EventGroup.objects.create(name='Fest')
        day = self.show('Day 1', group=group)
        save_group_position(crew_row(group=group, tier=Position.CHIEF, departments=[self.sound], leads=[self.sound]), new=True)
        calls.give(calls.add(self.call, group=group).choices.get(), self.member)
        for crew_of in (group, day):
            row = crew_of.positions.get()
            self.assertEqual((row.person, row.is_lead), (self.member, True))

    def test_someone_already_on_the_crew_is_told_when_asked(self):
        crew_row(event=self.event, person=self.member, departments=[self.sound], roles=['A2'])
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page, {'choice': self.choice.pk, 'person': self.member.pk, 'tell': '1'})
        self.assertEqual([message.to for message in mail.outbox], [[self.member.email]])

    def test_an_answer_to_nothing_is_not_found(self):
        self.assertEqual(self.client.post(self.page, {'choice': 'abc', 'person': '1'}).status_code, 404)

    def test_only_someone_who_may_be_chief_and_ticked_it(self):
        stranger = UserFactory.create()
        self.client.post(self.page, {'choice': self.choice.pk, 'person': stranger.pk})
        self.assertFalse(self.event.positions.filter(person=stranger).exists())
        self.member.groups.clear()
        with self.assertRaises(calls.Refused):
            calls.give(self.choice, self.member)

    def test_a_group_gets_one_chief_for_all_its_days(self):
        group = EventGroup.objects.create(name='Orientation setup')
        days = [self.show('Day 1', group=group), self.show('Day 2', days=11, group=group)]
        choice = calls.add(self.call, group=group).choices.get()
        calls.give(choice, self.member)
        self.assertTrue(group.positions.filter(person=self.member, tier=Position.CHIEF).exists())
        for day in days:
            self.assertTrue(day.positions.filter(person=self.member, tier=Position.CHIEF).exists())
        self.assertEqual(calls.holders(choice), [self.member])

    def test_a_deactivated_person_counts_nowhere(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        calls.give(self.choice, self.member)
        self.assertEqual([calls.holders(self.choice), [call.answered for call in calls.current(self.user)]],
                         [[self.member], [1]])
        type(self.member).objects.filter(pk=self.member.pk).update(is_active=False)
        choice = CallChoice.objects.get(pk=self.choice.pk)
        self.assertEqual([calls.holders(choice), [call.answered for call in calls.current(self.user)]], [[], [0]])
        self.assertEqual([[count for _, count in calls.answer_counts(self.user)],
                          [call.answered for call in calls.readable_calls(self.user)]], [[0], [0]])
        self.assertContains(self.client.get(self.page), 'Nobody has answered yet')

    def test_crew_wanted_lists_the_calls_out(self):
        draft = calls.start(self.user, CrewCall(title='Next term'))
        calls.move(self.call, CrewCall.PUBLISHED)
        page = reverse('events:open-positions')
        self.assertEqual(calls.current(self.user), [self.call])
        self.user.user_permissions.add(Permission.objects.get(codename='make_crew_calls'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertCountEqual(calls.current(self.user), [draft, self.call])  # exec sees the draft too
        member = UserFactory.create(is_superuser=False)
        member.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.client.force_login(member)
        response = self.client.get(page)
        self.assertContains(response, 'C term')
        self.assertNotContains(response, 'Next term')
        self.assertContains(response, 'Opens soon')
        self.assertNotContains(response, 'All calls')

    def test_someone_who_only_reads_the_answers_finds_a_closed_calls(self):
        for status in (CrewCall.PUBLISHED, CrewCall.OPEN, CrewCall.CLOSED):
            calls.move(self.call, status)
        self.assertEqual(calls.current(self.user), [])
        self.assertContains(self.client.get(reverse('events:open-positions')), 'All calls')
        self.assertContains(self.client.get(reverse('events:calls')), self.page)

    def test_home_counts_the_answers_for_exec(self):
        calls.move(self.call, CrewCall.PUBLISHED)
        calls.move(self.call, CrewCall.OPEN)
        page = self.client.get(reverse('home'))
        self.assertContains(page, 'answers so far')  # in Crew wanted, the VP's section
        self.assertContains(page, reverse('events:call-answers', args=[self.call.pk]))
        self.assertNotContains(page, 'Crew chief calls open<')
