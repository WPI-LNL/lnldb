"""Pages two people can have open at once: a save that would undo what someone else saved comes back instead."""
import datetime
import re

from django.contrib.auth.models import Group, Permission
from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from lxml import html

from data.tests.util import ViewTestCase
from events import workflow
from events.models import (BaseEvent, CCReport, Discount, Event2019, EventDiscount, EventGroup, EventKind,
                           ServiceInstance)
from events.states import State

from .generators import CCReportFactory, EventFactory, LeadFactory, LocationFactory, OrgFactory, ServiceFactory, UserFactory
from .test_services_page import ServicesPage
from .test_workflow import event_at


def filled(page):
    """What the browser would send from a page's form if nothing on it was touched."""
    form = next(form for form in html.fromstring(page.content).forms if 'opened' in form.fields)
    for box in form.xpath('.//input[not(@value) and not(@type="checkbox") and not(@type="radio")]'):
        box.set('value', '')  # a browser sends an empty box too
    sent = {}
    for name, value in form.form_values():
        sent.setdefault(name, []).append(value.replace('\n', '\r\n'))  # as a browser ends its lines
    return sent


class Stale(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        self.user.is_superuser = True
        self.user.save()

    def held_back(self, answer, *words):
        self.assertContains(answer, 'Not saved yet. This changed while you had the page open.', status_code=409)
        for word in words:
            self.assertContains(answer, word, status_code=409)
        return filled(answer)

    def fresh(self):
        return BaseEvent.objects.get(pk=self.event.pk)


class EditAndConfirmTests(Stale):
    def setUp(self):
        super().setUp()
        self.org = OrgFactory.create(name='Chess Club')
        self.event = event_at(State.REQUESTED, description='As asked\nby phone')
        self.event.org.add(self.org)

    def test_each_page_gives_way_to_what_someone_saved_meanwhile(self):
        for name in ('edit', 'approve'):
            with self.subTest(name):
                url = reverse('events:' + name, args=[self.event.pk])
                page = filled(self.client.get(url))
                BaseEvent.objects.filter(pk=self.event.pk).update(description='A bigger stage for ' + name)
                page['internal_notes'] = ['Typed on ' + name]
                again = self.held_back(self.client.post(url, page), 'Description is now: A bigger stage for ' + name)
                self.assertNotEqual(self.fresh().internal_notes, 'Typed on ' + name)
                # The box nobody touched holds what was saved, the other what was typed, and saving again goes through
                self.assertEqual((again['description'][0].strip(), again['internal_notes'][0].strip()),
                                 ('A bigger stage for ' + name, 'Typed on ' + name))
                self.assertEqual(self.client.post(url, dict(again, note='The client agreed')).status_code, 302)
                self.assertEqual((self.fresh().description, self.fresh().internal_notes),
                                 ('A bigger stage for ' + name, 'Typed on ' + name))
        self.assertEqual(self.fresh().state, State.CONFIRMED)

    def test_both_changed_the_same_box(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        again = self.held_back(self.client.post(url, dict(page, description='Mine')), 'Description is now: Theirs',
                               '(yours is in the box)')
        self.assertEqual(again['description'][0].strip(), 'Mine')
        self.client.post(url, again)
        self.assertEqual(self.fresh().description, 'Mine')

    def test_clients_and_times_count_too(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        other = OrgFactory.create(name='Drama Club')
        self.event.org.add(other)
        later = self.event.datetime_end + datetime.timedelta(hours=1)
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_end=later)
        self.client.post(url, self.held_back(self.client.post(url, page), 'Drama Club', 'Ends is now'))
        self.assertEqual(set(self.fresh().org.all()), {self.org, other})
        self.assertEqual(self.fresh().datetime_end, later.replace(second=0, microsecond=0))

    def test_a_mistake_on_the_page_keeps_what_it_was_opened_with(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        wrong = self.client.post(url, dict(page, event_name=''))
        self.assertEqual(wrong.status_code, 400)
        self.held_back(self.client.post(url, dict(filled(wrong), event_name='Gala')))

    def test_what_saves_at_once(self):
        """Nothing changed since, the same change made twice, and a page that says nothing or nonsense of what it held."""
        url = reverse('events:edit', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), description='Once')
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.client.post(url, page).status_code, 302)
        for opened in ('', 'nonsense', '[]', '3', '{"description": 4}'[:8], '[' * 100000):
            BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
            self.assertEqual(self.client.post(url, dict(page, opened=opened)).status_code, 302)
            self.assertEqual(self.fresh().description, 'Once')
        page.pop('opened')
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        self.assertEqual(self.client.post(url, page).status_code, 302)

    def test_a_third_change_is_said_too(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        again = self.held_back(self.client.post(url, dict(page, description='Mine')), 'Description is now: Theirs')
        BaseEvent.objects.filter(pk=self.event.pk).update(description='A third')
        again = self.held_back(self.client.post(url, again), 'Description is now: A third')
        self.assertEqual(self.client.post(url, again).status_code, 302)
        self.assertEqual(self.fresh().description, 'Mine')

    def test_two_people_making_the_same_change(self):
        """Nothing would be written over, whatever else each of them changed, and whichever order the clients are in."""
        first, second = self.org, OrgFactory.create(name='Drama Club')
        url = reverse('events:approve', args=[self.event.pk])
        page = filled(self.client.get(url))
        self.event.org.add(second)
        BaseEvent.objects.filter(pk=self.event.pk).update(description='The same')
        page.update(org='|%d|%d|' % (second.pk, first.pk), description='The same', internal_notes='Mine', note='Fine')
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual((self.fresh().internal_notes, self.fresh().state), ('Mine', State.CONFIRMED))

    def test_what_yours_would_write_over_is_shown_whole(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='<b>Stage</b>\n' + 'left ' * 100 + 'the end')
        answer = self.client.post(url, dict(page, description='Mine'))
        self.held_back(answer, '&lt;b&gt;Stage&lt;/b&gt;<br>left', 'the end <em>(yours is in the box)</em>')

    def test_back_to_the_page_after_saving_it(self):
        """The browser's Back button opens the page as it was sent, and what it saved itself isn't someone else's."""
        url = reverse('events:edit', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), event_name='Gala', description='A tyop')
        for description in ('A typo', self.event.description, 'A typo, mended'):  # the second is what it was opened with
            self.assertEqual(self.client.post(url, page).status_code, 302)
            page['description'] = description
        # Someone else's change still counts, and only theirs is named
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        answer = self.client.post(url, page)
        self.held_back(answer, 'Description is now: Theirs')
        self.assertNotContains(answer, 'Name is now', status_code=409)

    def test_a_second_tab_doesnt_undo_the_first(self):
        url = reverse('events:edit', args=[self.event.pk])
        first, second = filled(self.client.get(url)), filled(self.client.get(url))
        self.assertEqual(self.client.post(url, dict(first, description='Mine')).status_code, 302)
        self.held_back(self.client.post(url, dict(second, event_name='Gala')), 'Description is now: Mine')
        self.held_back(self.client.post(url, dict(second, description='Mine too')), 'Description is now: Mine')

    def test_back_to_the_page_doesnt_undo_what_the_save_set(self):
        """Joining a group also sets the place, which the page still holds as it was."""
        group = EventGroup.objects.create(name='Spring show', location=LocationFactory.create(show_in_wo_form=True))
        url = reverse('events:edit', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), group=str(group.pk))
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.fresh().location, group.location)
        self.held_back(self.client.post(url, page), 'Location is now')

    def test_what_the_site_sets_by_itself_holds_nothing_back(self):
        """Confirming an event sets who can see it, and saving its services sets its discounts."""
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='officers')
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        workflow.move(self.fresh(), State.CONFIRMED, self.user)
        earned, favor = Discount.objects.create(name='Both'), Discount.objects.create(name='A favor')
        EventDiscount.objects.create(event=self.event, discount=earned, automatic=True)
        shown = self.fresh().visibility
        self.assertNotEqual([shown], page['visibility'])
        self.assertEqual(self.client.post(url, dict(page, description='Typed')).status_code, 302)
        event = self.fresh()
        self.assertEqual((event.description, event.visibility, event.visibility_by_hand), ('Typed', shown, False))
        self.assertTrue(event.discount_rows.get().automatic)
        # A box this person did change is held back like any other
        page.update(visibility=['involved'], applied_discounts=[str(favor.pk)])
        again = self.held_back(self.client.post(url, dict(page, description='Typed')), 'Discounts is now: Both',
                               'Who can see it is now')
        self.assertEqual(self.client.post(url, again).status_code, 302)
        self.assertEqual((self.fresh().visibility, self.fresh().discount_rows.get().discount), ('involved', favor))

    def test_a_client_isnt_told_of_a_box_they_cant_see(self):
        client = UserFactory.create(is_superuser=False, password='123')
        self.org.associated_users.add(client)
        BaseEvent.objects.filter(pk=self.event.pk).update(contact=client)
        self.client.force_login(client)
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(internal_notes='Between ourselves', description='Theirs')
        answer = self.client.post(url, page)
        self.held_back(answer, 'Theirs')
        self.assertNotContains(answer, 'Between ourselves', status_code=409)

    def test_a_2012_event(self):
        self.event = EventFactory.create(state=State.CONFIRMED, description='Old')
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        self.held_back(self.client.post(url, page), 'Description is now: Theirs')

    def test_a_page_opened_before_it_was_canceled_keeps_the_reason(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CANCELLED, cancelled_reason='No room')
        self.assertEqual(self.client.post(url, dict(page, description='Typed')).status_code, 302)
        self.assertEqual((self.fresh().cancelled_reason, self.fresh().description), ('No room', 'Typed'))


class ReviewAndReportTests(Stale):
    def test_review(self):
        self.event = event_at(State.HAPPENED, over=True, internal_notes='Old')
        self.event.org.add(OrgFactory.create())
        url = reverse('events:review', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), note='All fine')
        BaseEvent.objects.filter(pk=self.event.pk).update(internal_notes='Bill the late fee')
        again = self.held_back(self.client.post(url, page), 'Bill the late fee')
        self.assertEqual(self.fresh().state, State.HAPPENED)
        self.assertEqual(again['note'][0].strip(), 'All fine')
        self.assertEqual(self.client.post(url, again).status_code, 302)
        self.assertEqual((self.fresh().state, self.fresh().internal_notes), (State.REVIEWED, 'Bill the late fee'))

    def test_a_second_tab_of_a_report_handed_in(self):
        self.event = event_at(State.HAPPENED, over=True)
        LeadFactory.create(event=self.event, crew_chief=self.user)
        url = reverse('my:report', args=[self.event.pk])
        page, tab = filled(self.client.get(url)), filled(self.client.get(url))
        first, second = 'The long night went well, thank you all.', 'The night went well enough, thank you.'
        self.assertEqual(self.client.post(url, dict(page, report=first)).status_code, 302)
        self.assertEqual(self.client.post(url, dict(page, report=first)).status_code, 302)  # pressed twice
        self.assertEqual(self.client.post(url, dict(page, report=first + ' Bye.')).status_code, 302)  # gone Back to
        self.assertEqual(self.client.post(url, dict(page, report=first)).status_code, 302)
        again = self.held_back(self.client.post(url, dict(tab, report=second)), first)
        self.assertEqual(CCReport.objects.get().report, first)
        self.assertEqual(self.client.post(url, again).status_code, 302)
        self.assertEqual(CCReport.objects.get().report, second)

    def test_a_draft_the_page_saved_itself_is_handed_in(self):
        self.event = event_at(State.HAPPENED, over=True)
        LeadFactory.create(event=self.event, crew_chief=self.user)
        CCReportFactory.create(event=self.event, crew_chief=self.user, report='Half', draft=True)
        url = reverse('my:report', args=[self.event.pk])
        page = filled(self.client.get(url))
        CCReport.objects.update(report='Half of it')
        self.assertEqual(self.client.post(url, dict(page, report='All of it, at last, and it went well.')).status_code, 302)
        self.assertFalse(CCReport.objects.get().draft)


class ServicesTests(ServicesPage, Stale):
    def test_a_change_to_a_line_or_an_extra(self):
        page = filled(self.client.get(self.url))
        lights = self.lines[self.lights.pk]
        ServiceInstance.objects.filter(pk=lights.pk).update(detail='Haze on stage')
        self.event.extrainstance_set.update(quant=5)
        page['line_%d_detail' % self.lines[self.desk.pk].pk] = ['Two desks']
        again = self.held_back(self.client.post(self.url, dict(page, **self.adding(self.sound, self.desk, 'A third'))),
                               'Haze on stage', 'Hazer is now: 5')
        self.assertEqual(self.event.serviceinstance_set.count(), 2)
        self.assertEqual(again['new_%d-0-detail' % self.sound.pk][0].strip(), 'A third')
        self.assertEqual(self.client.post(self.url, again).status_code, 302)
        self.assertEqual(sorted(self.event.serviceinstance_set.values_list('detail', flat=True)),
                         ['A third', 'Haze on stage', 'Two desks'])
        self.assertEqual(self.event.extrainstance_set.get().quant, 5)

    def test_an_extra_taken_off(self):
        page = filled(self.client.get(self.url))
        self.event.extrainstance_set.all().delete()
        self.held_back(self.client.post(self.url, page), 'Hazer is now: 0')

    def test_an_answer_typed_for_a_service_someone_swapped(self):
        lights = self.lines[self.lights.pk]
        prompt = self.lights.prompts.create(question='What color?')
        page = filled(self.client.get(self.url))
        page['line_%d_answer_%d' % (lights.pk, prompt.pk)] = ['Blue']
        ServiceInstance.objects.filter(pk=lights.pk).update(service=ServiceFactory.create(category=self.lighting))
        answer = self.client.post(self.url, page)
        self.held_back(answer, "What you typed for it isn&#x27;t saved.")
        # Without anything lost, nothing is said
        self.assertNotContains(self.client.post(self.url, filled(self.client.get(self.url)), follow=True), 'What you typed')


class MovedTests(Stale):
    def setUp(self):
        super().setUp()
        self.event = event_at(State.CONFIRMED)

    def move(self, days=3, **values):
        """Saves Edit with the event moved, and says what the next page says."""
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        for name in ('datetime_start', 'datetime_end'):
            day = timezone.localdate(getattr(self.event, name)) + datetime.timedelta(days=days)
            page[name + '_0'] = [day.isoformat()]
        answer = self.client.post(url, dict(page, **values))
        self.assertEqual(answer.status_code, 302, answer.context and answer.context['form'].errors)
        page = self.client.get(reverse('events:detail', args=[self.event.pk])).content.decode()
        said = re.search(r'<strong>(The event moved.*?)</strong>', page, re.S)
        return said.group(1) if said else ''

    def booked(self):
        at = self.event.datetime_start
        self.event.occurrences.create(name='Setup', start=at - datetime.timedelta(hours=2), end=at)
        chief = LeadFactory.create(event=self.event, crew_chief=self.user)
        self.event.positions.filter(person=self.user).update(call_time=at)
        for times in ({'arrives': at}, {'leaves': at}, {}):
            self.event.signups.create(person=UserFactory.create(), **times)
        return chief

    def test_says_what_stayed_with_a_link_to_each(self):
        self.booked()
        said = self.move()
        for name, words in (('occurrences', '1 part'), ('chiefs', '1 call time')):
            self.assertIn('href="%s">%s</a>' % (reverse('events:' + name, args=[self.event.pk]), words), said)
        self.assertIn('2 stagehand times</a>', said)

    def test_silent_when_nothing_stayed_or_the_day_is_the_same(self):
        self.assertEqual(self.move(), '')
        self.event = event_at(State.CONFIRMED)
        self.booked()
        self.assertEqual(self.move(days=0, description='More'), '')
        self.event = event_at(State.CANCELLED)
        self.booked()
        self.assertEqual(self.move(), '')

    def test_silent_about_what_is_at_the_new_times(self):
        """What was moved first, and what is right again when the event moves back."""
        self.booked()
        later = datetime.timedelta(days=3)
        self.event.occurrences.update(start=F('start') + later, end=F('end') + later)
        self.assertNotIn('part', self.move())
        self.event = self.fresh()
        said = self.move(days=-3)
        self.assertIn('1 part</a>.', said)
        self.assertNotIn('time</a>', said)

    def test_a_later_end_leaves_the_parts_alone(self):
        self.booked()
        day = timezone.localdate(self.event.datetime_end) + datetime.timedelta(days=1)
        self.assertEqual(self.move(days=0, datetime_end_0=[day.isoformat()]), '')

    def test_a_happened_event_put_in_the_future(self):
        self.event = event_at(State.HAPPENED, over=True)
        self.assertIn('href="%s"' % reverse('events:step', args=[self.event.pk, 'confirmed']), self.move(days=5))
        self.assertEqual(self.fresh().state, State.HAPPENED)

    def test_a_client_gets_only_the_links_they_may_open(self):
        self.booked()
        client, org = UserFactory.create(is_superuser=False), OrgFactory.create()
        org.associated_users.add(client)
        client.user_permissions.add(*Permission.objects.filter(codename='view_events'))
        BaseEvent.objects.filter(pk=self.event.pk).update(contact=client)
        self.event.org.add(org)
        self.client.force_login(client)
        said = self.move()
        for url in re.findall('href="([^"#]*)', said):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertNotIn('call time', said)


class KindTests(Stale):
    """The marks are of what the boxes hold, so a page just opened and sent back is never held back."""

    def test_an_untouched_page_saves(self):
        for kind in EventKind.objects.all():
            self.event = event_at(State.CONFIRMED, kind=kind, description='Line one\r\nLine two  ')
            self.event.org.add(OrgFactory.create())
            url = reverse('events:edit', args=[self.event.pk])
            answer = self.client.post(url, filled(self.client.get(url)))
            self.assertNotEqual(answer.status_code, 409, kind)
