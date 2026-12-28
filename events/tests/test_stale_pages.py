"""Pages two people can have open at once. On Edit and Services a box nobody touched keeps what someone else saved, and a
save comes back only when both changed the same box. Confirm, Review and a report come back over any change."""
import datetime
import re
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db.models import F, QuerySet
from django.urls import reverse
from django.utils import timezone
from lxml import html

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events import workflow
from events.models import (BaseEvent, CCReport, Discount, Event2019, EventDiscount, EventFee, EventGroup, EventKind, Extra, Fee,
                           ServiceInstance)
from events.states import State
from events.visibility import Visibility

from .generators import (CCReportFactory, crew_row, EventFactory, LeadFactory, LocationFactory, OrgFactory, ServiceFactory,
                         UserFactory)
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

    def edit_page(self):
        url = reverse('events:edit', args=[self.event.pk])
        return url, filled(self.client.get(url))

    def test_confirming_tells_of_any_change(self):
        url = reverse('events:approve', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='A bigger stage')
        page['internal_notes'] = ['Typed']
        again = self.held_back(self.client.post(url, page), 'Description is now: A bigger stage')
        self.assertNotEqual(self.fresh().internal_notes, 'Typed')
        # The box nobody touched holds what was saved, the other what was typed, and saving again goes through
        self.assertEqual((again['description'][0].strip(), again['internal_notes'][0].strip()), ('A bigger stage', 'Typed'))
        self.assertEqual(self.client.post(url, dict(again, note='The client agreed')).status_code, 302)
        self.assertEqual((self.fresh().description, self.fresh().internal_notes, self.fresh().state),
                         ('A bigger stage', 'Typed', State.CONFIRMED))

    def test_edit_keeps_every_kind_of_box_someone_else_changed(self):
        """Text, times, places, people, clients, choices, ticks and lists of ticks, all saved while the page was open."""
        self.event.lnl_contact = UserFactory.create()
        self.event.save()
        fee, place = Fee.objects.create(name='Late'), LocationFactory.create(show_in_wo_form=False)
        ticked, not_ticked = 'send_survey', 'billed_in_bulk'
        Event2019.objects.filter(pk=self.event.pk).update(**{ticked: True, not_ticked: False})
        url, page = self.edit_page()
        other, person = OrgFactory.create(name='Drama Club'), UserFactory.create()
        later = self.event.datetime_end.replace(second=0, microsecond=0) + datetime.timedelta(hours=1)
        kind = EventKind.objects.exclude(pk=self.event.kind_id).filter(priced_by_gear=False).first()
        theirs = {ticked: False, not_ticked: True, 'description': 'Theirs\nin two lines', 'datetime_end': later,
                  'datetime_setup_complete': self.event.datetime_start.replace(second=0, microsecond=0),
                  'location': place, 'contact': person, 'lnl_contact': None, 'billing_org': other, 'kind': kind,
                  'visibility': 'involved', 'reference_code': '2026-ABCDEF'}
        Event2019.objects.filter(pk=self.event.pk).update(**theirs)
        self.event.org.add(other)  # two now
        EventFee.objects.create(event=self.event, fee=fee)
        self.assertEqual(self.client.post(url, dict(page, event_name='Gala')).status_code, 302)
        event = self.fresh()
        self.assertEqual({name: getattr(event, name) for name in theirs}, theirs)
        self.assertEqual((event.event_name, set(event.org.all()), list(event.applied_fees.all())),
                         ('Gala', {self.org, other}, [fee]))

    def test_an_untouched_page_changes_nothing_and_says_nothing(self):
        url, page = self.edit_page()
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs', datetime_end=F('datetime_end'))
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.fresh().description, 'Theirs')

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
        url = reverse('events:approve', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), note='Fine')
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
        mended = dict(filled(wrong), event_name='Gala')
        self.assertEqual(mended['description'][0].strip(), 'Theirs')
        # A box the page kept once is still one nobody touched
        BaseEvent.objects.filter(pk=self.event.pk).update(description='A third')
        self.assertEqual(self.client.post(url, mended).status_code, 302)
        self.assertEqual(self.fresh().description, 'A third')
        wrong = self.client.post(url, dict(page, event_name='', description='Mine'))
        self.held_back(self.client.post(url, dict(filled(wrong), event_name='Gala')), 'Description is now: A third')

    def test_what_saves_at_once(self):
        """Nothing changed since, the same change made twice, and a page that says nothing or nonsense of what it held."""
        url = reverse('events:edit', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), description='Once')
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.client.post(url, page).status_code, 302)
        for opened in ('', 'nonsense', '[]', '3', '{"descri', '[' * 100000):  # the fifth is JSON cut short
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
            self.assertEqual(self.fresh().description, page['description'])
            page['description'] = description
        # Someone else's change still counts, and only theirs is named
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        answer = self.client.post(url, page)
        self.held_back(answer, 'Description is now: Theirs')
        self.assertNotContains(answer, 'Name is now', status_code=409)

    def test_back_to_a_page_that_was_held_back(self):
        """What a held back page didn't save isn't its own, even when someone else saves the same since."""
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        rows = BaseEvent.objects.filter(pk=self.event.pk)
        rows.update(event_name='Theirs')
        self.held_back(self.client.post(url, dict(page, event_name=['Mine'])), 'Theirs')
        rows.update(event_name='Mine')
        self.held_back(self.client.post(url, dict(page, event_name=['Another'])), 'Mine')

    def test_a_second_tab_doesnt_undo_the_first(self):
        url = reverse('events:edit', args=[self.event.pk])
        first, second = filled(self.client.get(url)), filled(self.client.get(url))
        self.assertEqual(self.client.post(url, dict(first, description='Mine')).status_code, 302)
        self.assertEqual(self.client.post(url, dict(second, event_name='Gala')).status_code, 302)
        self.assertEqual(self.fresh().description, 'Mine')
        self.held_back(self.client.post(url, dict(second, description='Mine too')), 'Description is now: Mine')

    def test_back_to_the_page_doesnt_undo_what_the_save_set(self):
        """Joining a group also sets the place, which the page still holds as it was."""
        group = EventGroup.objects.create(name='Spring show', location=LocationFactory.create(show_in_wo_form=True))
        url = reverse('events:edit', args=[self.event.pk])
        page = dict(filled(self.client.get(url)), group=str(group.pk))
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.fresh().location, group.location)
        self.assertEqual(self.client.post(url, page).status_code, 302)
        self.assertEqual(self.fresh().location, group.location)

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
        page = dict(filled(self.client.get(url)), description='Mine')
        BaseEvent.objects.filter(pk=self.event.pk).update(internal_notes='Between ourselves', description='Theirs')
        answer = self.client.post(url, page)
        self.held_back(answer, 'Theirs')
        self.assertNotContains(answer, 'Between ourselves', status_code=409)

    def test_a_2012_events_edit_holds_back_only_the_box_both_changed(self):
        self.event = EventFactory.create(state=State.CONFIRMED, description='Old')
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        BaseEvent.objects.filter(pk=self.event.pk).update(description='Theirs')
        self.held_back(self.client.post(url, dict(page, description='Mine')), 'Description is now: Theirs')
        self.assertEqual(self.client.post(url, dict(page, event_name='Gala')).status_code, 302)
        self.assertEqual((self.fresh().description, self.fresh().event_name), ('Theirs', 'Gala'))

    def test_a_page_opened_before_it_was_canceled_keeps_the_reason(self):
        url = reverse('events:edit', args=[self.event.pk])
        page = filled(self.client.get(url))
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CANCELLED, cancelled_reason='No room')
        self.assertEqual(self.client.post(url, dict(page, description='Typed')).status_code, 302)
        self.assertEqual((self.fresh().cancelled_reason, self.fresh().description), ('No room', 'Typed'))


class ReviewAndReportTests(Stale):
    def test_review_holds_back_over_any_change(self):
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
    def line(self, service, box):
        return 'line_%d_%s' % (self.lines[service.pk].pk, box)

    def test_boxes_nobody_touched_keep_what_someone_else_saved(self):
        page = filled(self.client.get(self.url))
        ServiceInstance.objects.filter(pk=self.lines[self.lights.pk].pk).update(detail='Haze on stage', order=9)
        self.event.extrainstance_set.update(quant=5)
        page[self.line(self.desk, 'detail')] = ['Two desks']
        self.assertEqual(self.client.post(self.url, page).status_code, 302)
        self.assertEqual(sorted(self.event.serviceinstance_set.values_list('detail', flat=True)), ['Haze on stage', 'Two desks'])
        self.assertTrue(self.event.serviceinstance_set.filter(order=9).exists())
        self.assertEqual(self.event.extrainstance_set.get().quant, 5)

    def test_removing_a_service_someone_else_changed(self):
        """Removing it would write over their notes, so it asks once more."""
        page = dict(filled(self.client.get(self.url)), **{self.line(self.lights, 'remove'): ['on']})
        ServiceInstance.objects.filter(pk=self.lines[self.lights.pk].pk).update(detail='Haze on stage')
        again = self.held_back(self.client.post(self.url, page), 'Notes is now: Haze on stage')
        self.assertIn(self.line(self.lights, 'remove'), again)
        self.assertEqual(self.client.post(self.url, again).status_code, 302)
        self.assertFalse(self.event.serviceinstance_set.filter(service=self.lights).exists())

    def test_the_order_is_one_box(self):
        lights, desk = self.line(self.lights, 'order'), self.line(self.desk, 'order')
        page = filled(self.client.get(self.url))
        rows = self.event.serviceinstance_set
        rows.filter(service=self.lights).update(order=8)
        rows.filter(service=self.desk).update(order=7)
        again = self.held_back(self.client.post(self.url, dict(page, **{desk: ['30']})), 'The order is now: changed')
        self.assertEqual((again[desk], again[lights]), (['30'], page[lights]))
        self.assertEqual(self.client.post(self.url, again).status_code, 302)
        self.assertEqual(rows.get(service=self.desk).order, 30)

    def test_an_extra_booked_since_that_had_no_box(self):
        page = filled(self.client.get(self.url))
        odd = Extra.objects.create(cost=1, name='Odd', category=self.lighting, disappear=True, checkbox=False)
        self.event.extrainstance_set.create(extra=odd, quant=3)
        self.assertEqual(self.client.post(self.url, page).status_code, 302)
        self.assertEqual(self.event.extrainstance_set.get(extra=odd).quant, 3)

    def test_a_removed_service_is_only_missed_when_something_was_typed_for_it(self):
        page = filled(self.client.get(self.url))
        ServiceInstance.objects.filter(service=self.lights).delete()
        self.assertNotContains(self.client.post(self.url, page, follow=True), 'What you typed')
        answer = self.client.post(self.url, dict(page, **{self.line(self.lights, 'detail'): ['Six & a spare']}), follow=True)
        self.assertContains(answer, 'isn&#x27;t saved. &quot;Six &amp; a spare&quot;')

    def test_both_changed_a_line_and_an_extra(self):
        page = filled(self.client.get(self.url))
        lights = self.lines[self.lights.pk]
        ServiceInstance.objects.filter(pk=lights.pk).update(detail='Haze on stage')
        extra = self.event.extrainstance_set.get().extra_id
        self.event.extrainstance_set.update(quant=5)
        page['line_%d_detail' % self.lines[self.desk.pk].pk] = ['Two desks']
        page['line_%d_detail' % lights.pk] = ['No haze']
        page['extra_%d' % extra] = ['7']
        again = self.held_back(self.client.post(self.url, dict(page, **self.adding(self.sound, self.desk, 'A third'))),
                               'Haze on stage', 'Hazer is now: 5')
        self.assertEqual(self.event.serviceinstance_set.count(), 2)
        self.assertEqual(again['new_%d-0-detail' % self.sound.pk][0].strip(), 'A third')
        self.assertEqual(self.client.post(self.url, again).status_code, 302)
        self.assertEqual(sorted(self.event.serviceinstance_set.values_list('detail', flat=True)),
                         ['A third', 'No haze', 'Two desks'])
        self.assertEqual(self.event.extrainstance_set.get().quant, 7)

    def test_an_extra_taken_off(self):
        page = filled(self.client.get(self.url))
        extra = self.event.extrainstance_set.get().extra_id
        self.event.extrainstance_set.all().delete()
        self.held_back(self.client.post(self.url, dict(page, **{'extra_%d' % extra: ['9']})), 'Hazer is now: 0')
        self.assertEqual(self.client.post(self.url, page).status_code, 302)
        self.assertFalse(self.event.extrainstance_set.exists())

    def test_an_answer_typed_for_a_service_someone_swapped(self):
        lights = self.lines[self.lights.pk]
        prompt = self.lights.prompts.create(question='What color?')
        page = filled(self.client.get(self.url))
        page['line_%d_answer_%d' % (lights.pk, prompt.pk)] = ['Blue']
        ServiceInstance.objects.filter(pk=lights.pk).update(service=ServiceFactory.create(category=self.lighting))
        answer = self.client.post(self.url, page, follow=True)
        self.assertContains(answer, "What you typed for it isn&#x27;t saved. &quot;Blue&quot;")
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

    def times(self):
        """When everything that goes with the event is, each as a local day and time."""
        return [at and timezone.localtime(at).replace(tzinfo=None) for row in (
            *self.event.occurrences.values_list('start', 'end'), *self.event.positions.values_list('call_time'),
            *self.event.signups.order_by('pk').values_list('arrives', 'leaves')) for at in row]

    def test_its_parts_and_its_crews_times_move_with_it(self):
        """By the same number of days, there and back, each at its own time of day even across a clock change."""
        self.booked()
        was = self.times()
        for days in (3, -3, 200, -200):
            before = self.times()
            said = self.move(days)
            self.assertEqual(self.times(), [at and at + datetime.timedelta(days=days) for at in before])
            self.assertIn('The event moved %d days %s.' % (abs(days), 'later' if days > 0 else 'earlier'), said)
            for name, words in (('occurrences', '1 occurrence'), ('chiefs', '1 call time')):
                self.assertIn('href="%s">%s</a>' % (reverse('events:' + name, args=[self.event.pk]), words), said)
            self.assertIn('2 stagehand times</a>.', said)
            self.assertNotIn('times of day', said)
            self.event = self.fresh()
        self.assertEqual(self.times(), was)

    def test_silent_when_nothing_moved_with_it(self):
        self.assertEqual(self.move(), '')
        self.event = event_at(State.CONFIRMED)
        self.booked()
        was = self.times()
        self.assertEqual(self.move(days=0, description='More'), '')
        self.assertEqual(self.move(days=0, datetime_start_1=['00:01']), '')
        self.assertEqual(self.times(), was)

    def test_a_new_hour_as_well_moves_them_only_by_the_days(self):
        self.booked()
        was = self.times()
        self.assertIn('They keep their times of day.', self.move(days=3, datetime_start_1=['00:01']))
        self.assertEqual(self.times(), [at and at + datetime.timedelta(days=3) for at in was])

    def test_a_canceled_events_go_too_and_nobody_is_told(self):
        self.event = event_at(State.CANCELLED)
        self.booked()
        was = self.times()
        with self.captureOnCommitCallbacks(execute=True):
            self.move()
        self.assertEqual(self.times(), [at and at + datetime.timedelta(days=3) for at in was])
        self.assertFalse([message for message in mail.outbox if 'moved' in message.subject])

    def test_everyone_on_its_crew_hears_once(self):
        """Assigned, a chief or signed up, however many parts moved, but not whoever moved it. A chief who follows the
        event's time hears in the message about the edit instead. Nobody hears of a save that moved nothing, or of an old
        event put right."""
        chief, follower, hand, assigned, neither = (
            UserFactory.create(is_superuser=False, email='%s@example.com' % name)
            for name in ('chief', 'follower', 'hand', 'assigned', 'neither'))
        for person in (chief, follower):
            LeadFactory.create(event=self.event, crew_chief=person)
        crew_row(event=self.event, person=assigned)
        crew_row(event=self.event, person=self.user)
        for person in (hand, neither):
            self.event.signups.create(person=person)
        for number in range(3):
            self.event.occurrences.create(name='Night %d' % number, start=self.event.datetime_start,
                                          end=self.event.datetime_end)
        for person in (chief, follower, hand, assigned, neither, self.user):
            prefs = UserPreferences.objects.get_or_create(user=person)[0]
            prefs.cc_add_subscriptions = [] if person == neither else ['email']
            prefs.event_edited_field_subscriptions = ['datetime_start'] if person == follower else []
            prefs.event_edited_notification_methods = 'email'
            prefs.save()

        def heard(**values):
            mail.outbox.clear()
            with self.captureOnCommitCallbacks(execute=True):
                self.move(**values)
            self.event = self.fresh()
            return {message.subject: message for message in mail.outbox}

        messages = heard()
        moved = [message for subject, message in messages.items() if subject.endswith(' moved')]
        self.assertEqual([sorted(message.to + message.bcc) for message in moved],
                         [['assigned@example.com', 'chief@example.com', 'hand@example.com']])
        self.assertIn(' moved from ', moved[0].body)
        self.assertIn('to %s.' % self.event.datetime_nice, moved[0].body)
        edited = [message for message in messages.values() if 'follower@example.com' in message.to + message.bcc]
        self.assertEqual(len(edited), 1)
        self.assertIn('It moved from ', edited[0].body)
        self.assertTrue([subject for subject in heard(days=0, datetime_start_1=['00:01']) if subject.endswith(' moved')])
        self.assertFalse([subject for subject in heard(days=0, description='More') if subject.endswith(' moved')])
        self.event = event_at(State.HAPPENED, over=True)
        crew_row(event=self.event, person=assigned)
        self.assertFalse([subject for subject in heard(days=-1) if subject.endswith(' moved')])

    def test_two_saves_at_once_wait_for_each_other(self):
        """Or both would move the parts from where they were."""
        with mock.patch.object(QuerySet, 'select_for_update', autospec=True, side_effect=QuerySet.select_for_update) as lock:
            self.client.get(reverse('events:edit', args=[self.event.pk]))
            self.assertFalse(lock.called)
            self.move()
        self.assertIs(lock.call_args_list[0].args[0].model, BaseEvent)

    def test_nobody_hears_of_an_event_hidden_from_them(self):
        """Someone who signed up before it was hidden doesn't. Someone in a position still sees it, and does."""
        hand, assigned = (UserFactory.create(is_superuser=False, email='%s@example.com' % name) for name in ('hand', 'assigned'))
        self.event.signups.create(person=hand)
        crew_row(event=self.event, person=assigned)
        for person in (hand, assigned):
            UserPreferences.objects.update_or_create(user=person, defaults={'cc_add_subscriptions': ['email']})
        for visibility, told in ((Visibility.PUBLIC, {hand.email, assigned.email}), (Visibility.OFFICERS, {assigned.email})):
            BaseEvent.objects.filter(pk=self.event.pk).update(visibility=visibility)
            self.event = self.fresh()
            mail.outbox.clear()
            with self.captureOnCommitCallbacks(execute=True):
                self.move()
            self.assertEqual({to for message in mail.outbox if message.subject.endswith(' moved')
                              for to in message.recipients()}, told)

    def test_confirming_with_another_day_moves_them_and_tells_the_crew(self):
        self.event = event_at(State.REQUESTED)
        self.booked()
        was = self.times()
        hand = self.event.signups.first().person
        url = reverse('events:approve', args=[self.event.pk])
        page = filled(self.client.get(url))
        for name in ('datetime_start', 'datetime_end'):
            day = timezone.localdate(getattr(self.event, name)) + datetime.timedelta(days=2)
            page[name + '_0'] = [day.isoformat()]
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, dict(page, note='No client yet'))
        self.assertEqual(answer.status_code, 302, answer.context and answer.context['form'].errors)
        self.assertEqual(self.fresh().state, State.CONFIRMED)
        self.assertEqual(self.times(), [at and at + datetime.timedelta(days=2) for at in was])
        self.assertTrue([message for message in mail.outbox
                         if message.subject.endswith(' moved') and hand.email in message.to + message.bcc])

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
