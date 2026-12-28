"""Copying events and groups: what comes along, where it lands, series, and rescheduling a canceled event."""
import datetime
import zoneinfo
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django.test import TestCase

from data.tests.util import ViewTestCase
from events import copying, crew, groups, pricing
from events.models import (Category, Event2019, EventArbitrary, EventAttachment, EventGroup, EventLocation,
                           Hours, Location, LocationRole, Pricelist, Rental, ServiceAnswer, ServiceInstance,
                           ServicePrice, ServicePrompt)
from events.places import call_rain_plan
from events.states import State

from .generators import crew_row, Event2019Factory, LocationFactory, OrgFactory, ServiceFactory, UserFactory
from .test_crew import on_now
from .util import person

EASTERN = zoneinfo.ZoneInfo('America/New_York')


class CopyTests(ViewTestCase):
    """A show on Friday, October 9, 2026, at 7 PM, with a bit of everything on it."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'add_raw_event', 'view_events', 'view_hidden_event', 'assign_positions', 'edit_event_groups')))
        self.old, self.new = (Pricelist.objects.create(name=name) for name in ('FY27', 'FY28'))
        self.new.is_default_pricelist = True
        self.new.save()
        self.service = ServiceFactory.create(category=Category.objects.create(name='Sound'), base_cost=1)
        for pricelist, cost in ((self.old, 100), (self.new, 120)):
            ServicePrice.objects.create(pricelist=pricelist, service=self.service, cost=cost)
        self.chief = UserFactory.create(email='cc@example.com', is_superuser=False)
        Group.objects.create(name='Active').user_set.add(self.chief)
        self.place, self.rain = LocationFactory.create(show_in_wo_form=True), LocationFactory.create()
        # The days here are fixed, and a day far from today is asked about once more
        self.enterContext(mock.patch('events.forms.basics._far_off', return_value=None))
        self.event = self.show(datetime.datetime(2026, 10, 9, 19, 0, tzinfo=EASTERN))
        mail.outbox = []

    def show(self, start, **values):
        event = Event2019Factory.create(**(dict(
            event_name='Gala', state=State.HAPPENED, pricelist=self.old, uses_new_discounts=True, location=self.place,
            datetime_start=start, datetime_end=start + datetime.timedelta(hours=3),
            internal_notes='Mind the piano') | values))
        event.org.add(OrgFactory.create())
        line = ServiceInstance.objects.create(event=event, service=self.service, detail='Quiet')
        prompt = ServicePrompt.objects.get_or_create(service=self.service, question='How many microphones?')[0]
        ServiceAnswer.objects.create(line=line, prompt=prompt, text='4')
        Rental.objects.create(event=event, name='Lift', cost=200)
        EventArbitrary.objects.create(event=event, key_name='Tape', key_value=5)
        EventLocation.objects.create(event=event, location=self.rain, role=LocationRole.objects.get(purpose='rain'))
        setup = event.occurrences.create(name='Setup', start=start - datetime.timedelta(hours=5), end=start)
        position = crew_row(event=event, tier='chief', person=self.chief, call_time=start - datetime.timedelta(hours=5))
        position.occurrences.add(setup)
        Hours.objects.create(event=event, user=self.chief, hours=3)
        pricing.freeze(event)
        return event

    #: What the browser sends with every box as it starts
    TICKED = {'name': 'Gala', 'starts_as': 'requested', 'times': 'on', 'occurrences': 'on', 'places': 'on', 'lines': 'on',
              'positions': 'open', 'notes': 'on', 'repeat': '0'}

    def copy(self, event=None, **data):
        event = event or self.event
        before = set(Event2019.objects.values_list('pk', flat=True))
        values = {**self.TICKED, 'location': event.location_id, 'date': '2027-10-08', **data}
        response = self.client.post(reverse('events:duplicate', args=[event.pk]),
                                    {key: value for key, value in values.items() if value is not None})
        self.assertEqual(response.status_code, 302)
        return list(Event2019.objects.exclude(pk__in=before).order_by('datetime_start'))

    def test_next_year_on_the_same_weekday(self):
        page = self.client.get(reverse('events:duplicate', args=[self.event.pk]))
        self.assertEqual(page.context['form'].fields['date'].initial, datetime.date(2027, 10, 8))
        copy, = self.copy()
        self.assertEqual(timezone.localtime(copy.datetime_start, EASTERN).strftime('%a %H:%M'), 'Fri 19:00')
        self.assertEqual((copy.state, copy.visibility, copy.copied_from.pk, copy.rescheduled, copy.internal_notes),
                         (State.REQUESTED, 'officers', self.event.pk, False, 'Mind the piano'))
        self.assertEqual(list(copy.org.all()), list(self.event.org.all()))
        self.assertEqual(copy.places.get().location, self.rain)
        line = copy.serviceinstance_set.get()
        self.assertEqual((line.detail, line.answers.get().text), ('Quiet', '4'))
        self.assertEqual((copy.rentals.get().name, copy.arbitraryfees.get().key_name), ('Lift', 'Tape'))
        self.assertFalse(copy.hours.exists())

    def test_priced_from_todays_list(self):
        copy, = self.copy()
        self.assertEqual((copy.pricelist, copy.prices_frozen_on, copy.serviceinstance_set.get().cost), (self.new, None, 120))
        self.assertEqual(self.event.serviceinstance_set.get().cost, 100)
        ServicePrice.objects.filter(pricelist=self.new).delete()
        self.assertEqual(copying.not_on_the_list(copy), [str(self.service)])

    def test_a_show_keeps_its_hour_across_a_clock_change(self):
        copy, = self.copy(date='2026-12-04')
        self.assertEqual(timezone.localtime(copy.datetime_start, EASTERN).hour, 19)
        setup = copy.occurrences.get()
        self.assertEqual(timezone.localtime(setup.start, EASTERN).strftime('%b %d %H'), 'Dec 04 14')

    def test_positions_open_or_filled(self):
        position = self.copy()[0].positions.get()
        self.assertEqual((position.person, position.is_chief), (None, True))
        self.assertEqual(position.occurrences.get().event_id, position.event_id)
        self.assertEqual(mail.outbox, [])
        with self.captureOnCommitCallbacks(execute=True):
            copies = self.copy(positions='people', repeat='7', count='3')
        self.assertEqual([copy.positions.get().person for copy in copies], [self.chief] * 3)
        self.assertEqual([(m.to, m.body.count('Crew chief for Gala')) for m in mail.outbox], [(['cc@example.com'], 3)])

    def test_someone_who_left_is_not_put_back(self):
        self.chief.groups.clear()
        self.assertIsNone(self.copy(positions='people')[0].positions.get().person)

    def test_leaving_things_behind(self):
        copy, = self.copy(times=None, occurrences=None, places=None, lines=None, positions='', notes=None)
        self.assertTrue(copy.time_unknown)
        self.assertEqual(timezone.localtime(copy.datetime_start).date(), datetime.date(2027, 10, 8))
        for related in (copy.occurrences, copy.places, copy.serviceinstance_set, copy.rentals, copy.positions):
            self.assertFalse(related.exists())
        self.assertFalse(copy.internal_notes)

    def test_files_are_copies(self):
        attachment = EventAttachment.objects.create(event=self.event, attachment=SimpleUploadedFile('plot.txt', b'plot'))
        attachment.for_service.add(self.service)
        self.assertFalse(self.copy()[0].attachments.exists())
        copied = self.copy(files='on')[0].attachments.get()
        self.assertEqual((copied.file_name, list(copied.for_service.all())), ('plot.txt', [self.service]))
        self.assertNotEqual(copied.attachment.name, attachment.attachment.name)
        with self.captureOnCommitCallbacks(execute=True):
            attachment.delete()
        with copied.attachment.open('rb') as stored:
            self.assertEqual(stored.read(), b'plot')

    def test_a_series(self):
        copies = self.copy(repeat='7', count='4', date='2026-10-16')
        self.assertEqual([timezone.localtime(copy.datetime_start, EASTERN).strftime('%b %d %H') for copy in copies],
                         ['Oct 16 19', 'Oct 23 19', 'Oct 30 19', 'Nov 06 19'])
        page = self.client.post(reverse('events:duplicate', args=[self.event.pk]), dict(
            self.TICKED, location=self.place.pk, date='2026-10-16', repeat='7'))
        self.assertContains(page, 'Say how many there are.')

    def test_confirming_needs_the_permission(self):
        url = reverse('events:duplicate', args=[self.event.pk])
        data = dict(self.TICKED, location=self.place.pk, date='2026-10-16', starts_as='confirmed')
        self.assertContains(self.client.post(url, data), 'Select a valid choice')
        self.user.user_permissions.add(Permission.objects.get(codename='approve_event'))
        copy, = self.copy(starts_as='confirmed')
        self.assertEqual((copy.state, copy.approved, copy.visibility), (State.CONFIRMED, True, 'public'))

    def test_rescheduling(self):
        self.assertNotIn('rescheduled', self.client.get(
            reverse('events:duplicate', args=[self.event.pk])).context['form'].fields)
        cancelled = self.show(datetime.datetime(2026, 10, 10, 19, 0, tzinfo=EASTERN), state=State.CANCELLED)
        copy, = self.copy(cancelled, rescheduled='on', date='2026-11-07')
        self.assertTrue(copy.rescheduled)
        self.assertContains(self.client.get(reverse('events:detail', args=[copy.pk])), 'Rescheduled from')
        self.assertContains(self.client.get(reverse('events:detail', args=[cancelled.pk])), 'Rescheduled to')

    def test_a_group_and_its_events(self):
        group = EventGroup.objects.create(name='NSO 2026', payer=OrgFactory.create())
        start = datetime.datetime(2026, 8, 20, 19, 0, tzinfo=EASTERN)
        shows = [self.show(start + datetime.timedelta(days=number)) for number in (0, 2)]
        gone = self.show(start + datetime.timedelta(days=1), state=State.CANCELLED)
        for event in (*shows, gone):
            groups.join(event, group, self.user)
        designer = UserFactory.create(is_superuser=False)
        crew.save_group_position(crew_row(group=group, roles=['LD'], person=designer), new=True)
        url = reverse('events:group-duplicate', args=[group.pk])
        self.assertEqual(self.client.get(url).context['form'].fields['date'].initial, datetime.date(2027, 8, 19))
        self.assertContains(self.client.get(group.get_absolute_url()), url)
        response = self.client.post(url, dict(self.TICKED, name='NSO 2027', date='2027-08-19'))
        copy = EventGroup.objects.get(name='NSO 2027')
        self.assertRedirects(response, copy.get_absolute_url())
        events = list(copy.events.order_by('datetime_start'))
        self.assertEqual([timezone.localtime(event.datetime_start, EASTERN).day for event in events], [19, 21])
        self.assertEqual([event.billing_org for event in events], [group.payer] * 2)
        for event in events:
            self.assertCountEqual([position.job for position in event.positions.all()], ['Crew chief', 'LD'])
            self.assertEqual(event.positions.get(role='LD').from_group, copy.positions.get())

    def test_the_page_starts_at_the_usual_place_while_the_rain_plan_is_on(self):
        Location.objects.filter(pk=self.place.pk).update(show_in_wo_form=False)  # still offered: it is where the show is
        call_rain_plan(self.event, self.user, True)
        page = self.client.get(reverse('events:duplicate', args=[self.event.pk]))
        box = page.context['form'].fields['location']
        self.assertEqual(box.initial, self.place.pk)
        self.assertTrue({self.place, self.rain} <= set(box.queryset))

    def test_a_copied_group_leaves_off_who_was_taken_off_one_night(self):
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        shows = [self.show(datetime.datetime(2026, 10, day, 19, tzinfo=EASTERN)) for day in (1, 2)]
        for event in shows:
            groups.join(event, group, self.user)
        designer = UserFactory.create(is_superuser=False)
        crew.save_group_position(crew_row(group=group, roles=['LD'], person=designer), new=True)
        shows[1].positions.filter(person=designer).delete()
        what = copying.What(positions=copying.WITH_PEOPLE)
        with self.captureOnCommitCallbacks(execute=True):
            _, events = copying.copy_group(group, 364, what, self.user, 'NSO 2027')
        self.assertEqual([event.positions.filter(person=designer).count() for event in events], [1, 0])
        self.assertEqual([event.billed_in_bulk for event in events], [True, True])
        self.assertEqual(mail.outbox, [])  # they hear once, from copying.tell

    def test_a_copy_of_a_group_leaves_each_event_where_it_was(self):
        harrington, alden = LocationFactory.create(name='Harrington'), LocationFactory.create(name='Alden')
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create(), location=harrington)
        here, there = (self.show(datetime.datetime(2026, 10, day, 19, tzinfo=EASTERN), event_name=name)
                       for day, name in ((1, 'Session 1'), (2, 'Session 2')))
        for event in (here, there):
            groups.join(event, group, self.user)
        there.location = alden
        there.save()
        _, events = copying.copy_group(group, 364, copying.What(), self.user, 'NSO 2027')
        self.assertEqual([event.location for event in events], [harrington, alden])

    def test_only_the_first_of_a_series_replaces_the_cancelled_event(self):
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CANCELLED)
        made = self.copy(rescheduled='on', repeat='7', count=3)
        self.assertEqual([event.rescheduled for event in made], [True, False, False])

    def test_choosing_who_can_see_the_copy(self):
        page = reverse('events:duplicate', args=[self.event.pk])
        self.assertNotIn('visibility', self.client.get(page).context['form'].fields)
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_visibility'))
        field = self.client.get(page).context['form'].fields['visibility']
        self.assertEqual((field.initial, field.choices[0]), ('', ('', "The usual for Event: public, once it's confirmed")))
        copy, = self.copy(visibility='members')
        self.assertEqual((copy.visibility, copy.visibility_by_hand), ('members', True))

        # One an officer hid starts hidden, and can be let go
        self.event.set_visibility('involved')
        self.event.save()
        self.assertEqual(self.client.get(page).context['form'].fields['visibility'].initial, 'involved')
        copy, = self.copy(visibility='')
        self.assertEqual((copy.visibility, copy.visibility_by_hand), ('officers', False))

    def test_choosing_who_can_see_a_copied_group(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_visibility'))
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        hidden = self.show(datetime.datetime(2026, 10, 2, 19, tzinfo=EASTERN), event_name='Surprise')
        for event in (self.event, hidden):
            groups.join(event, group, self.user)
        hidden.set_visibility('involved')
        hidden.save()
        page = self.client.get(reverse('events:group-duplicate', args=[group.pk]))
        self.assertContains(page, '<option value="as-it-was" selected>')  # so nothing is un-hidden by not looking
        data = {key: value for key, value in self.TICKED.items() if key != 'repeat'}
        for choice, expected in (('as-it-was', ['involved', 'officers']), ('', ['officers', 'officers']),
                                 ('members', ['members', 'members'])):
            before = set(Event2019.objects.values_list('pk', flat=True))
            self.assertRedirects(self.client.post(reverse('events:group-duplicate', args=[group.pk]), dict(
                data, name='NSO again', date='2027-10-01', visibility=choice)), EventGroup.objects.latest('pk').get_absolute_url())
            made = Event2019.objects.exclude(pk__in=before).order_by('datetime_start')
            self.assertEqual([event.visibility for event in made], expected, choice)

    def test_a_hidden_event_is_copied_hidden(self):
        self.event.set_visibility('involved')
        self.event.save()
        copy, = self.copy()
        self.assertEqual((copy.visibility, copy.visibility_by_hand), ('involved', True))
        # One shown to more people than usual isn't: its copy isn't confirmed yet
        self.event.set_visibility('public')
        self.event.save()
        copy, = self.copy()
        self.assertEqual((copy.visibility, copy.visibility_by_hand), ('officers', False))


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
