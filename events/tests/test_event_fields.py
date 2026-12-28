"""Stage 1.3's fields: dates with no times, the rain plan, who an event belongs to, and LNL's own events. Also the event
form itself: its date boxes, places taken off the forms, its sections, what a client and a crew chief can't change on
it, and how much the event page asks the database."""
import datetime
import json
import re
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from lxml import html

from data.models import ClubDetails
from accounts.models import Officer
from data.tests.util import ViewTestCase
from events import checkin, forms, surveys, workflow
from events.fields import GroupedModelChoiceField
from events.models import (BaseEvent, Category, Discount, Event2019, EventGroup, EventKind, EventLocation, Extra,
                           Location, LocationRole, Pricelist, Program)
from events.places import call_rain_plan
from events.states import State
from finance.models import Billing, ClientType, NoBillNeeded, client_type_for

from .generators import (BuildingFactory, EventFactory, LeadFactory, Event2019Factory, LocationFactory, OrgFactory,
                         ServiceInstanceFactory, UserFactory)
from .util import EventViewTestCase


def local(*parts):
    return timezone.make_aware(datetime.datetime(*parts))


#: A day the forms don't ask about: more than two years ahead they ask whether it is right.
NEXT_YEAR = timezone.localdate().year + 1
SPRING = '%d-04-05' % NEXT_YEAR


def role(purpose):
    return LocationRole.objects.get(purpose=purpose)


def without_footer(page):
    """A page's words but the footer's, whose time it was drawn at could be 11:59."""
    return re.sub(r'generated [^<]*', '', page.content.decode())


class DateBoxTests(TestCase):
    """ The date and time boxes: the hour that comes twice in fall, and an end before its start. """

    def test_the_hour_that_comes_twice_is_its_first(self):
        field = forms.CrewCheckoutForm().fields['checkout']
        self.assertEqual(field.clean(['2025-11-02', '01:30']).astimezone(datetime.timezone.utc),
                         datetime.datetime(2025, 11, 2, 5, 30, tzinfo=datetime.timezone.utc))
        self.assertEqual(field.clean(['2025-11-02', '02:30']), local(2025, 11, 2, 2, 30))
        with self.assertRaises(ValidationError):  # skipped in spring
            field.clean(['2025-03-09', '02:30'])

    def test_a_part_or_slot_ends_after_it_starts(self):
        event = Event2019Factory.create()
        part = event.occurrences.create(name='Setup', start=local(2026, 5, 2, 9), end=local(2026, 5, 1, 9))

        def errors(**sent):
            return forms.EventOccurrenceForm({**dict(
                name='Setup', start_0='2026-05-02', start_1='09:00', end_0='2026-05-01', end_1='09:00'), **sent},
                instance=part).errors
        self.assertFalse(errors(name='Load-in'))  # an old backwards one can still be renamed
        self.assertIn('end', errors(end_1='08:00'))
        self.assertFalse(errors(end_0='2026-05-02'))
        slot = dict(day=1, location=LocationFactory.create(setup_only=True).pk, hour_start='22:00')
        self.assertIn('11:59', str(forms.OfficeHoursForm(dict(slot, hour_end='00:00')).errors))
        self.assertTrue(forms.OfficeHoursForm(dict(slot, hour_end='23:59')).is_valid())

    def test_an_event_ends_after_it_starts(self):
        year = timezone.localdate().year  # a day more than a year back is asked about
        event = Event2019Factory.create(datetime_start=local(year, 5, 1, 19), datetime_end=local(year, 5, 1, 23))

        def ends(day, time):
            return forms.EventApprovalForm(dict(datetime_start_0='%d-05-01' % year, datetime_start_1='19:00',
                                                datetime_end_0='%d-%s' % (year, day), datetime_end_1=time), instance=event).errors
        self.assertIn('It ends before it starts', str(ends('05-01', '01:00')['datetime_end']))
        self.assertNotIn('datetime_end', ends('05-02', '01:00'))


class RetiredPlaceTests(TestCase):
    """ A place that was taken off the forms stays on what is there, and is offered nowhere else. """

    def test_it_stays_where_it_is(self):
        retired, offered = LocationFactory.create(show_in_wo_form=False), LocationFactory.create()
        event = Event2019Factory.create(location=retired)
        user = UserFactory.create()
        for form, blank in (
                (forms.InternalEventForm2019(user, instance=event), forms.InternalEventForm2019(user)),
                (forms.EventGroupForm(instance=EventGroup(pk=1, location=retired)), forms.EventGroupForm()),
                (forms.EventLocationForm(instance=EventLocation(event=event, location=retired)), forms.EventLocationForm()),
                (forms.EventOccurrenceForm(instance=event.occurrences.model(event=event, location=retired)),
                 forms.EventOccurrenceForm())):
            with self.subTest(type(form).__name__):
                self.assertEqual(form.fields['location'].clean(retired.pk), retired)
                self.assertEqual(blank.fields['location'].clean(offered.pk), offered)
                with self.assertRaises(ValidationError):
                    blank.fields['location'].clean(retired.pk)


class TimeUnknownTests(ViewTestCase):
    """ An event whose date is known and times aren't fills its whole days, and every page says so. """
    DAY = datetime.date(timezone.localdate().year + 2, 4, 5)

    def at(self, *time):
        return local(self.DAY.year, 4, 5, *time)

    def setUp(self):
        super().setUp()
        cache.clear()
        self.event = Event2019Factory.create(
            event_name='Spring Gala', time_unknown=True, state=State.CONFIRMED,
            datetime_start=self.at(13), datetime_end=self.at(14))
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))

    def test_stored_as_the_whole_day(self):
        self.assertEqual((self.event.datetime_start, self.event.datetime_end),
                         (self.at(0, 0), self.at(23, 59)))
        self.assertEqual(self.event.datetime_nice, self.DAY.strftime('%a, Apr 5, %Y · time TBD'))

    def test_pages_show_the_date_only(self):
        for url in (reverse('events:detail', args=[self.event.pk]), reverse('events:list') + '?status=upcoming',
                    reverse('cal:list')):
            page = self.client.get(url, follow=True)
            self.assertContains(page, 'time TBD', msg_prefix=url)
            self.assertNotIn('11:59', without_footer(page), url)

    def test_the_clients_page_shows_the_date_only(self):
        client = OrgFactory.create(name='Drama Club')
        self.event.org.add(client)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_org', 'list_org_events')))
        page = self.client.get(reverse('orgs:detail', args=[client.pk]))
        self.assertContains(page, 'time TBD')
        self.assertNotIn('11:59', without_footer(page))

    def test_calendars_make_it_all_day(self):
        feed = self.client.get(reverse('cal:feed'))
        self.assertContains(feed, 'DTSTART;VALUE=DATE:%d0405' % self.DAY.year)
        self.assertContains(feed, 'DTEND;VALUE=DATE:%d0406' % self.DAY.year)
        shown = json.loads(self.client.get(reverse('cal:api-public')).content)[0]
        self.assertEqual((shown['allDay'], shown['start'], shown['end']), (True, '%d-04-05' % self.DAY.year, '%d-04-06' % self.DAY.year))

    def test_the_api_says_so(self):
        self.assertIs(self.client.get('/api/v1/events').json()[0]['time_unknown'], True)

    def test_check_in_is_open_all_day(self):
        self.assertTrue(checkin.open_events(self.at(0, 30)).filter(pk=self.event.pk).exists())
        self.assertFalse(checkin.open_events(self.at(0) - datetime.timedelta(minutes=30)).filter(pk=self.event.pk).exists())

    def test_confirming_warns_on_kinds_that_need_times(self):
        for name, warned in (('Event', True), ('Placeholder', False)):
            event = Event2019Factory.create(state=State.REQUESTED, time_unknown=True,
                                            kind=EventKind.objects.get(name=name))
            texts = [caution.text for caution in workflow.warnings_for(event, State.CONFIRMED)]
            self.assertEqual("Its times aren't known yet." in texts, warned)


class EventFormTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.location = LocationFactory.create(show_in_wo_form=True)

    def data(self, **values):
        return dict({
            'event_name': 'Spring Gala', 'location': self.location.pk, 'org': '', 'reference_code': '',
            'datetime_start_0': SPRING, 'datetime_start_1': '19:00',
            'datetime_end_0': SPRING, 'datetime_end_1': '21:00',
            'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0}, **values)

    def make(self, **values):
        response = self.client.post(reverse('events:new'), self.data(**values))
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        return Event2019.objects.get(), response

    def test_the_25live_link_waits_for_the_events_number_there(self):
        event, _ = self.make(reference_code='2030-ABCDEF')
        self.assertNotContains(self.client.get(event.get_absolute_url()), 'Open in 25Live')
        Event2019.objects.filter(pk=event.pk).update(event_id=77)
        self.assertContains(self.client.get(event.get_absolute_url()), '/home/event/77/details')

    def test_attaching_to_a_film_showing_is_in_the_more_menu(self):
        event, _ = self.make()
        page = html.fromstring(self.client.get(event.get_absolute_url()).content)
        self.assertEqual([link.text_content().strip() for link in page.xpath('//ul[contains(@class, "dropdown-menu")]//a')
                          if 'film showing' in link.text_content()], ['Attach to a film showing'])
        self.assertEqual(len(page.xpath('//a[contains(., "film showing")]')), 1)  # and nowhere else

    def test_setup_deadline_is_optional(self):
        event, _ = self.make()
        self.assertIsNone(event.datetime_setup_complete)
        self.assertOk(self.client.get(reverse('events:detail', args=[event.pk])))
        self.assertOk(self.client.get(reverse('events:edit', args=[event.pk])))

    def test_a_date_with_no_times(self):
        event, _ = self.make(time_unknown='on', datetime_start_1='', datetime_end_0='', datetime_end_1='')
        self.assertEqual((event.time_unknown, event.datetime_start, event.datetime_end),
                         (True, local(NEXT_YEAR, 4, 5), local(NEXT_YEAR, 4, 5, 23, 59)))
        self.client.post(reverse('events:edit', args=[event.pk]), self.data())
        event.refresh_from_db()
        self.assertEqual((event.time_unknown, event.datetime_start), (False, local(NEXT_YEAR, 4, 5, 19)))

    def test_the_lnl_contact_comes_from_the_kind(self):
        vice = Officer.objects.create(title='Vice President', user=UserFactory.create())
        kind = EventKind.objects.get(name='Event')
        kind.default_lnl_contact_position = vice
        kind.save()
        event, _ = self.make()
        self.assertEqual(event.lnl_contact, vice.user)
        # It never changes by itself afterwards
        vice.user = UserFactory.create()
        vice.save()
        self.client.post(reverse('events:edit', args=[event.pk]), self.data(lnl_contact=event.lnl_contact_id))
        self.assertNotEqual(Event2019.objects.get().lnl_contact, vice.user)

    def test_the_payer_comes_from_the_kind_or_the_program(self):
        usual, terms, chosen = OrgFactory.create(), OrgFactory.create(), OrgFactory.create()
        rental = EventKind.objects.get(name='Rental')
        rental.default_payer = usual
        rental.save()
        program = Program.objects.create(name='C27 Films', default_payer=terms)
        for values, payer in (({'kind': rental.pk}, usual), ({'kind': rental.pk, 'program': program.pk}, terms),
                              ({'kind': rental.pk, 'billing_org': chosen.pk}, chosen),
                              ({'kind': rental.pk, 'lnl_own': 'on'}, None), ({}, None)):
            event, _ = self.make(**values)
            self.assertEqual(event.billing_org, payer, values)
            NoBillNeeded.objects.all().delete()
            event.delete()

    def test_a_new_events_page_knows_each_programs_payer_and_contact(self):
        terms, contact = OrgFactory.create(name='A & B Films'), UserFactory.create()
        program = Program.objects.create(name='C27 Films', default_payer=terms, lnl_contact=contact)
        usual = self.client.get(reverse('events:new')).context['programs'][program.pk]
        self.assertEqual((usual['billing_org'][0], usual['lnl_contact'][0]), (terms.pk, contact.pk))
        self.assertIn('A &amp; B Films', usual['billing_org'][1])  # as the picker shows it, escaped

    def test_a_placeholder_is_on_the_calendar_at_once(self):
        event, _ = self.make(kind=EventKind.objects.get(name='Placeholder').pk)
        self.assertEqual((event.state, event.visibility), (State.REQUESTED, 'members'))

    def test_a_new_event_in_a_group_keeps_the_place_it_was_given(self):
        hall = LocationFactory.create(show_in_wo_form=True)
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create(), location=hall)
        page = self.client.get(reverse('events:new'), {'group': group.pk})
        self.assertEqual(page.context['form'].initial['location'], hall.pk)
        event, _ = self.make(group=group.pk)
        self.assertEqual((event.group, event.billing_org, event.location), (group, group.payer, self.location))

    def test_the_page_is_one_page_in_sections(self):
        """Every part is on the page, with nothing a new event can't have yet and no time chosen for it."""
        page = self.client.get(reverse('events:new'))
        self.assertEqual([section['key'] for section in page.context['sections']],
                         ['event', 'when', 'people', 'billing', 'notes'])
        form = page.context['form']
        self.assertNotIn('cancelled_reason', form.fields)
        self.assertNotIn('entered_into_workday', form.fields)
        self.assertIsNone(form['datetime_start'].value())
        self.assertContains(page, 'Add event</button>')
        self.assertNotContains(page, 'id="services"')  # services have their own page
        self.assertNotContains(page, 'nav-tabs')
        self.assertContains(page, '<details class="lnl-fold">')  # billing folded on a new event
        event, _ = self.make()
        page = self.client.get(reverse('events:edit', args=[event.pk]))
        self.assertIn('entered_into_workday', page.context['form'].fields)
        self.assertContains(page, '<details class="lnl-fold" open>')

    def test_people_and_billing_someone_cannot_change_are_gray_on_their_form(self):
        self.user.user_permissions.set(Permission.objects.filter(codename__in=(
            'view_events', 'view_hidden_event', 'edit_event_text', 'view_event_billing')))
        self.user.is_superuser = False
        self.user.save()
        event = Event2019Factory.create(datetime_setup_complete=None)
        page = self.client.get(reverse('events:edit', args=[event.pk]))
        self.assertContains(page, 'id="people"')
        fields = page.context['form'].fields
        self.assertEqual([name for name in ('contact', 'org', 'lnl_contact', 'billing_org') if not fields[name].disabled], [])
        self.assertContains(page, 'Only if you need LNL set up by a certain time.')  # not a member

    def test_a_crew_chiefs_save_keeps_what_they_cannot_change(self):
        client = OrgFactory.create()
        contact = UserFactory.create()
        event = Event2019Factory.create(billing_org=client, lnl_contact=contact, location=self.location,
                                        pricelist=Pricelist.objects.create(name='FY27'), is_sga_funded=True)
        event.org.add(client)
        LeadFactory.create(event=event, crew_chief=self.user)
        self.user.is_superuser = False
        self.user.save()
        address = reverse('events:edit', args=[event.pk])
        self.assertTrue(self.client.get(address).context['form'].fields['billing_org'].disabled)
        response = self.client.post(address, self.data(event_name='Renamed by its chief', billing_org='', lnl_contact='',
                                                       pricelist='', org=''))
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        saved = Event2019.objects.get(pk=event.pk)
        self.assertEqual(saved.event_name, 'Renamed by its chief')
        self.assertEqual((saved.billing_org, saved.lnl_contact, saved.pricelist, saved.is_sga_funded, list(saved.org.all())),
                         (client, contact, event.pricelist, True, [client]))

    def test_the_page_says_where_to_fix(self):
        response = self.client.post(reverse('events:new'), self.data(datetime_start_0='', location='',
                                                                     reference_code='not a code'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual({section['key']: section['errors'] for section in response.context['trouble']}, {'when': 3})
        self.assertContains(response, '3 boxes need fixing', status_code=400)
        # A mistake in billing opens it
        response = self.client.post(reverse('events:new'), self.data(pricelist='999'))
        self.assertContains(response, '<details class="lnl-fold" open>', status_code=400)

    def test_cancel_goes_back_where_the_event_was_started(self):
        group = EventGroup.objects.create(name='NSO')
        page = self.client.get(reverse('events:new'), {'group': group.pk})
        self.assertEqual((page.context['back_url'], page.context['back_label']),
                         (reverse('events:group', args=[group.pk]), 'NSO'))
        page = self.client.get(reverse('events:new'))
        self.assertEqual(page.context['back_url'], reverse('events:list'))

    def test_a_new_25live_code_lets_go_of_the_old_link(self):
        event, _ = self.make(reference_code='2030-ABCDEF')
        Event2019.objects.filter(pk=event.pk).update(event_id=42)
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_hidden_event', 'edit_event_times', 'edit_event_text')))
        self.client.post(reverse('events:edit', args=[event.pk]), self.data(reference_code='2030-GHIJKL'))
        event = Event2019.objects.get()
        self.assertEqual((event.reference_code, event.event_id), ('2030-GHIJKL', None))

    def test_the_requester_is_never_added_to_a_client_without_asking(self):
        person, org, theirs = UserFactory.create(), OrgFactory.create(), OrgFactory.create()
        theirs.associated_users.add(person)
        event, response = self.make(contact=person.pk, org='|%d|%d|' % (org.pk, theirs.pk))
        # A new event goes on to its services once this is answered
        ask = reverse('events:add-to-clients', args=[event.pk]) + '?then=services'
        self.assertRedirects(response, ask)
        page = self.client.get(ask)
        self.assertEqual(list(page.context['form'].fields['clients'].queryset), [org])
        self.assertContains(page, 'href="%s"' % reverse('events:services', args=[event.pk]))  # Not now
        self.client.post(ask, {})
        self.assertFalse(org.associated_users.filter(pk=person.pk).exists())
        self.assertRedirects(self.client.post(ask, {'clients': [org.pk]}), reverse('events:services', args=[event.pk]))
        self.assertTrue(org.associated_users.filter(pk=person.pk).exists())
        # Nothing left to ask
        self.assertRedirects(self.client.get(ask), reverse('events:services', args=[event.pk]))
        self.assertRedirects(self.client.get(reverse('events:add-to-clients', args=[event.pk])),
                             reverse('events:detail', args=[event.pk]))


class WholeCodeTests(ViewTestCase):
    def test_nothing_may_follow_a_worktag_or_a_25live_code(self):
        for form in (forms.WorkdayForm, forms.ExternalOrgUpdateForm):
            for typed, good in (('1234-CC', True), ('1234-CC x', False), ('1234-CCX', False)):
                self.assertEqual('worktag' not in form({'worktag': typed}).errors, good, (form, typed))
        code = forms.InternalEventForm2019.base_fields['reference_code']
        self.assertEqual(code.clean('2026-ABCDEF'), '2026-ABCDEF')
        for typed in ('2026-ABCDEFG', 'x 2026-ABCDEF'):
            with self.assertRaises(ValidationError):
                code.clean(typed)

    def test_a_calendar_entry_with_no_client_doesnt_say_requested_by_nobody(self):
        event = Event2019Factory.create(event_name='Show', description='Bring gloves')
        self.assertEqual(event.cal_desc(), 'Bring gloves\n')
        event.org.add(OrgFactory.create(name='Drama'), OrgFactory.create(name='Band'))
        self.assertIn('Requested by ', event.cal_desc())
        self.assertIn('.\n', event.cal_desc())


class EventPageQueryTests(ViewTestCase):
    def test_more_hours_take_no_more_queries(self):
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(event_name='Show', state=State.CONFIRMED)
        category = Category.objects.create(name='Lighting')

        def count(people):
            for _ in range(people):
                event.hours.create(user=UserFactory.create(), category=category, hours=2, typed_by=UserFactory.create())
            ContentType.objects.clear_cache()
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(event.get_absolute_url()))
            return len(queries)
        count(1)  # the first view of the page fills the caches
        self.assertEqual(count(0), count(5))

    def test_more_services_extras_and_crew_take_no_more_queries(self):
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(event_name='Show', state=State.CONFIRMED,
                                        pricelist=Pricelist.objects.create(name='FY27'))

        def add(count):
            for _ in range(count):
                service = ServiceInstanceFactory.create(event=event).service
                extra = Extra.objects.create(name='Hazer', cost=1, desc='', category=service.category)
                event.extrainstance_set.create(extra=extra, quant=1)
                LeadFactory.create(event=event, crew_chief=UserFactory.create(), departments=[service.category])
        for url in (event.get_absolute_url(), reverse('events:services', args=[event.pk])):
            with self.subTest(url=url):
                self.assertQueriesHold(url, add)


class GroupedChoicesTests(TestCase):
    def test_choices_and_their_groups_come_in_one_query(self):
        """Every form that asks where an event is lists the places under their buildings."""
        for name in ('Alden', 'Campus Center'):
            LocationFactory.create(name='Hall', building=BuildingFactory.create(name=name))
        field = GroupedModelChoiceField(queryset=Location.objects.filter(name='Hall'), group_by_field='building')
        with self.assertNumQueries(1):
            groups = [str(label) for label, _ in field.choices if label]
        self.assertEqual(groups, ['Alden', 'Campus Center'])


class ReadOnlyFormTests(ViewTestCase):
    def test_someone_who_can_change_nothing_cant_save(self):
        event = Event2019Factory.create(event_name='Spring Gala', state=State.CONFIRMED)
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertOk(self.client.post(reverse('events:edit', args=[event.pk]), {'event_name': 'Mine now'}), 403)
        self.assertEqual((BaseEvent.objects.get(pk=event.pk).event_name, mail.outbox), ('Spring Gala', []))


class FarDayTests(ViewTestCase):
    """A day more than two years ahead or more than a year back is probably a slip in the year, so it is asked about once.
    Sending the same days again goes through."""
    ASKS = "press the button again"

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.today = timezone.localdate()

    def day(self, days):
        return self.today + datetime.timedelta(days=days)

    def ask(self, url, sent, done):
        """Sends the page, which asks and saves nothing. Another far day is asked about too, and the same one goes through."""
        page = self.client.post(url, sent)
        self.assertContains(page, self.ASKS, count=1, status_code=page.status_code)
        sent = dict(sent, far_days=html.fromstring(page.content).xpath('//input[@name="far_days"]/@value')[0])
        other = {name: self.day(1300).isoformat() for name in ('datetime_start_0', 'datetime_end_0', 'date') if name in sent}
        self.assertContains(self.client.post(url, dict(sent, **other)), self.ASKS, status_code=page.status_code)
        self.assertFalse(done())
        page = self.client.post(url, sent)
        self.assertEqual(page.status_code, 302, page.context and page.context['form'].errors)
        self.assertTrue(done())

    def boxes(self, day, **values):
        return dict({'event_name': 'Spring Gala', 'location': LocationFactory.create(show_in_wo_form=True).pk,
                     'datetime_start_0': day.isoformat(), 'datetime_start_1': '19:00',
                     'datetime_end_0': day.isoformat(), 'datetime_end_1': '21:00'}, **values)

    def test_a_new_event(self):
        for days in (1000, -500):
            Event2019.objects.all().delete()
            self.ask(reverse('events:new'), self.boxes(self.day(days)), Event2019.objects.exists)
        for days in (700, -300):
            self.assertEqual(self.client.post(reverse('events:new'), self.boxes(self.day(days))).status_code, 302, days)

    def test_editing_either_kind_of_event(self):
        for make in (Event2019Factory, EventFactory):
            event = make.create(state=State.CONFIRMED, datetime_start=timezone.now(), datetime_end=timezone.now())
            url = reverse('events:edit', args=[event.pk])
            self.ask(url, self.boxes(self.day(1000)),
                     lambda: BaseEvent.objects.get(pk=event.pk).datetime_start > timezone.now() + datetime.timedelta(days=900))

    def test_an_old_event_whose_day_nobody_changed(self):
        long_ago = timezone.now() - datetime.timedelta(days=3000)
        for make in (Event2019Factory, EventFactory):
            event = make.create(state=State.CONFIRMED, datetime_start=long_ago, datetime_end=long_ago)
            for sent in (self.boxes(timezone.localdate(long_ago)),
                         self.boxes(timezone.localdate(long_ago), datetime_start_1='18:00')):  # nor for another hour
                self.assertEqual(self.client.post(reverse('events:edit', args=[event.pk]), sent).status_code, 302)

    def test_confirming(self):
        event = Event2019Factory.create(state=State.REQUESTED, datetime_start=timezone.now(), datetime_end=timezone.now())
        self.ask(reverse('events:approve', args=[event.pk]), self.boxes(self.day(1000), note='By email'),
                 lambda: BaseEvent.objects.get(pk=event.pk).state == State.CONFIRMED)

    def test_a_refused_page_is_headed_by_the_event_as_saved(self):
        event = Event2019Factory.create(event_name='Winter Gala', state=State.REQUESTED,
                                        datetime_start=timezone.now(), datetime_end=timezone.now())
        far = self.boxes(self.day(1000), note='By email')
        page = html.fromstring(self.client.post(reverse('events:approve', args=[event.pk]), far).content)
        self.assertNotIn(str(self.day(1000).year), page.find_class('lnl-page-sub')[0].text_content())
        page = html.fromstring(self.client.post(reverse('events:edit', args=[event.pk]), far).content)
        self.assertIn('Winter Gala', page.find_class('lnl-page-back')[0].text_content())

    def test_a_copy(self):
        event = Event2019Factory.create(datetime_start=timezone.now(), datetime_end=timezone.now())
        self.ask(reverse('events:duplicate', args=[event.pk]), {
            'name': 'Encore', 'date': self.day(1000).isoformat(), 'location': event.location_id, 'starts_as': State.REQUESTED,
            'repeat': '0'}, Event2019.objects.filter(event_name='Encore').exists)


class ClientEditTests(ViewTestCase):
    """ What an event's own client and payer can and can't change on its form. """

    def setUp(self):
        super().setUp()
        self.org = OrgFactory.create()
        self.org.associated_users.add(self.user)
        self.event = Event2019Factory.create(event_name='Spring Gala', state=State.CONFIRMED, contact=self.user,
                                             billing_org=self.org)
        self.url = reverse('events:edit', args=[self.event.pk])

    def save(self, **values):
        response = self.client.post(self.url, dict({
            'event_name': 'Spring Gala', 'location': self.event.location_id, 'reference_code': '',
            'datetime_start_0': SPRING, 'datetime_start_1': '19:00',
            'datetime_end_0': SPRING, 'datetime_end_1': '21:00'}, **values))
        return response, Event2019.objects.get(pk=self.event.pk)

    def test_entered_into_workday_is_the_treasurers(self):
        self.assertNotIn('entered_into_workday', self.client.get(self.url).context['form'].fields)
        self.assertIs(self.save(entered_into_workday='on')[1].entered_into_workday, False)
        self.user.user_permissions.add(Permission.objects.get(codename='bill_event'))
        self.assertIs(self.save(entered_into_workday='on')[1].entered_into_workday, True)

    def test_why_it_was_canceled_is_for_who_sees_internal_notes(self):
        Event2019.objects.filter(pk=self.event.pk).update(state=State.CANCELLED, cancelled_reason='Between ourselves')
        self.assertNotContains(self.client.get(self.url), 'Between ourselves')
        self.user.user_permissions.add(Permission.objects.get(codename='event_view_sensitive'))
        self.assertContains(self.client.get(self.url), 'Between ourselves')

    def test_a_description_has_a_longest(self):
        long = 'a line\n' * 4000
        response, event = self.save(description=long)
        self.assertContains(response, 'Keep it under 20,000', status_code=400)
        self.assertFalse(event.description)
        # One that is already there can be saved again, whichever way its lines end
        Event2019.objects.filter(pk=self.event.pk).update(description=long)
        response, event = self.save(event_name='Renamed', description=long.replace('\n', '\r\n'))
        self.assertEqual((response.status_code, event.event_name), (302, 'Renamed'))
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_text'))
        self.assertEqual(self.save(description=long + 'more')[0].status_code, 302)

    def test_a_services_notes_have_a_longest_too(self):
        line = ServiceInstanceFactory.create(event=self.event)
        page = self.client.post(reverse('events:services', args=[self.event.pk]),
                                {'line_%d_detail' % line.pk: 'a' * 20001})
        self.assertContains(page, 'Keep it under 20,000', status_code=400)

    def test_so_do_a_2012_events_requests(self):
        event = EventFactory.create(state=State.CONFIRMED, contact=self.user)
        self.url = reverse('events:edit', args=[event.pk])
        self.assertContains(self.save(sound_reqs='a' * 20001)[0], 'Keep it under 20,000', status_code=400)

    def test_an_event_that_has_started_keeps_its_start(self):
        started = timezone.now() - datetime.timedelta(hours=3)
        Event2019.objects.filter(pk=self.event.pk).update(datetime_start=started,
                                                          datetime_end=started + datetime.timedelta(hours=8))
        day = timezone.localdate() + datetime.timedelta(days=30)
        sent = {'datetime_start_0': day, 'datetime_end_0': day}
        event = self.save(**sent)[1]
        self.assertEqual((event.datetime_start, event.datetime_end), (started, local(day.year, day.month, day.day, 21)))
        self.assertEqual(self.save(time_unknown='on', **sent)[1].datetime_start, started)
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.assertEqual(self.save(**sent)[1].datetime_start, started)  # nor its crew chief: officers move it


class PriceFieldTests(ViewTestCase):
    """ The price list, fees, discounts and SGA-funded decide what a client pays, and the payer, billed in bulk, the
    requester and the clients who pays it, so they are for officers. """

    def setUp(self):
        super().setUp()
        self.lists = [Pricelist.objects.create(name=name) for name in ('FY26', 'FY27')]
        self.discount = Discount.objects.create(name='Friends')
        self.event = Event2019Factory.create(pricelist=self.lists[0], uses_new_discounts=True)
        self.elsewhere = OrgFactory.create(user_in_charge=UserFactory.create(is_superuser=False))
        self.stranger = UserFactory.create(is_superuser=False)

    def save(self):
        self.client.post(reverse('events:edit', args=[self.event.pk]), {
            'event_name': 'Renamed', 'location': self.event.location_id, 'reference_code': '',
            'org': '|%d|' % self.elsewhere.pk, 'contact': self.stranger.pk, 'billing_org': self.elsewhere.pk,
            'billed_in_bulk': 'on',
            'pricelist': self.lists[1].pk, 'applied_discounts': [self.discount.pk], 'is_sga_funded': 'on',
            'datetime_start_0': SPRING, 'datetime_start_1': '19:00', 'datetime_end_0': SPRING,
            'datetime_end_1': '21:00', 'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0})
        event = Event2019.objects.get(pk=self.event.pk)
        return event.event_name, (event.pricelist, event.applied_discounts.count(), event.is_sga_funded), (
            event.billing_org == self.elsewhere, event.billed_in_bulk, self.elsewhere in event.org.all(),
            event.contact == self.stranger)

    def test_not_the_client_the_submitter_or_a_crew_chief(self):
        org = OrgFactory.create(user_in_charge=self.user)
        org.associated_users.add(self.user)
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)  # submitting one counts while they are a member
        for tie in ('contact', 'submitted_by', 'org', 'chief'):
            with self.subTest(tie):
                self.event = Event2019Factory.create(pricelist=self.lists[0], uses_new_discounts=True)
                if tie == 'org':
                    self.event.org.add(org)
                elif tie == 'chief':
                    LeadFactory.create(event=self.event, crew_chief=self.user)
                else:
                    setattr(self.event, tie, self.user)
                    self.event.save()
                self.assertEqual(self.save(), ('Renamed', (self.lists[0], 0, False), (False, False, False, False)))

    def test_officers(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'edit_event_text', 'view_event_billing', 'edit_event_fund',
                          'adjust_event_owner')))
        self.assertEqual(self.save(), ('Renamed', (self.lists[1], 1, True), (True, True, True, True)))


class StandInTests(TestCase):
    def test_who_acts_for_a_position(self):
        vice = Officer.objects.create(title='Vice President')
        self.assertIsNone(vice.acting())
        vice.user = UserFactory.create()
        self.assertEqual(vice.acting(), vice.user)
        elect = Officer.objects.create(title='Vice President-Elect', stands_in_for=vice, order=20,
                                       user=UserFactory.create())
        self.assertEqual(vice.acting(), elect.user)
        interim = Officer.objects.create(title='Interim Vice President', stands_in_for=vice, order=10)
        self.assertEqual(vice.acting(), elect.user)
        interim.user = UserFactory.create()
        interim.save()
        self.assertEqual(vice.acting(), interim.user)


class RainPlanTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.quad, self.hall = LocationFactory.create(name='Quad'), LocationFactory.create(name='Alden Hall')
        self.event = Event2019Factory.create(location=self.quad, state=State.CONFIRMED)
        self.url = reverse('events:rain-plan', args=[self.event.pk])
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))

    def plan(self):
        return EventLocation.objects.create(event=self.event, location=self.hall, role=role('rain'))

    def where(self):
        return BaseEvent.objects.get(pk=self.event.pk).location

    def test_there_and_back(self):
        self.plan()
        call_rain_plan(self.event, self.user, True)
        self.assertEqual(self.where(), self.hall)
        self.assertEqual(self.event.status_changes.first().note, 'Rain plan called: now in Alden Hall.')
        call_rain_plan(self.event, self.user, True)  # twice changes nothing
        self.assertEqual(self.event.status_changes.count(), 1)
        call_rain_plan(self.event, self.user, False)
        self.assertEqual(self.where(), self.quad)

    def test_goes_back_to_where_the_event_had_moved_to(self):
        self.plan()
        call_rain_plan(self.event, self.user, True)
        call_rain_plan(self.event, self.user, False)
        field = LocationFactory.create(name='Field')
        self.event.location = field
        self.event.save()
        call_rain_plan(self.event, self.user, True)
        call_rain_plan(self.event, self.user, False)
        self.assertEqual(self.where(), field)

    def test_only_officers_and_the_lnl_contact_can_call_it(self):
        self.plan()
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.assertEqual(self.client.post(self.url, {'on': '1'}).status_code, 403)
        self.event.lnl_contact = self.user
        self.event.contact = UserFactory.create(email='client@example.com')
        self.event.save()
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'Call the rain plan')
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {'on': '1'})
        self.assertEqual(self.where(), self.hall)
        told = [address for message in mail.outbox for address in message.recipients()]
        self.assertCountEqual(told, [self.user.email, ClubDetails().vp_list_email])  # the crew, and a change of place

    def test_calling_it_off_asks_first_too(self):
        self.plan()
        self.user.user_permissions.add(Permission.objects.get(codename='call_rain_plan'))
        call_rain_plan(self.event, self.user, True)
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'data-confirm="Move the event back out of Alden Hall? The crew will be told. '
                                  "The client won't.\">Call off the rain plan</button>")

    def test_nothing_to_call(self):
        self.user.user_permissions.add(Permission.objects.get(codename='call_rain_plan'))
        self.client.post(self.url, {'on': '1'})
        self.assertEqual(self.where(), self.quad)

    def test_editing_the_places(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_text'))
        url = reverse('events:places', args=[self.event.pk])
        self.hall.show_in_wo_form = True
        self.hall.save()

        def post(*roles, **extra):
            data = {'places-TOTAL_FORMS': len(roles), 'places-INITIAL_FORMS': 0}
            for index, purpose in enumerate(roles):
                data.update({'places-%d-role' % index: role(purpose).pk, 'places-%d-location' % index: self.hall.pk})
            return self.client.post(url, dict(data, **extra))
        self.assertContains(post('rain', 'rain'), 'one rain location')
        self.assertEqual(post('rain').status_code, 302)
        place = self.event.places.get()
        call_rain_plan(self.event, self.user, True)
        response = self.client.post(url, {
            'places-TOTAL_FORMS': 1, 'places-INITIAL_FORMS': 1, 'places-0-id': place.pk,
            'places-0-role': place.role_id, 'places-0-location': place.location_id, 'places-0-DELETE': 'on'})
        self.assertContains(response, 'Call the rain plan off first')

    def test_converting_the_old_made_up_locations(self):
        building = BuildingFactory.create()
        for place in (self.quad, self.hall):
            place.building = building
            place.save()
        made_up = LocationFactory.create(name='Quad (RAIN LOCATION: Alden Hall)', building=building)
        LocationFactory.create(name='Moon (RAIN LOCATION: Mars)', building=building)
        self.event.location = made_up
        self.event.save()

        def run(*args):
            out = StringIO()
            call_command('convert_rain_locations', *args, stdout=out)
            return out.getvalue()
        run('--dry-run')
        self.assertEqual(self.where(), made_up)
        self.assertIn('Fix by hand: "Moon', run())
        self.assertEqual(self.where(), self.quad)
        made_up.refresh_from_db()
        self.assertFalse(made_up.show_in_wo_form)
        call_rain_plan(BaseEvent.objects.get(pk=self.event.pk), self.user, True)
        call_rain_plan(BaseEvent.objects.get(pk=self.event.pk), self.user, False)
        run('--undo')
        self.assertEqual(self.where(), made_up)
        self.assertFalse(self.event.places.exists())


class LnlOwnTests(EventViewTestCase):
    """ LNL's own event bills nobody, whatever client it is on. """

    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create(state=State.CONFIRMED)
        ServiceInstanceFactory.create(event=self.event)
        self.url = reverse('events:edit', args=[self.event.pk])
        self.allow('view_events', 'edit_event_flags')

    def tick(self, on):
        response = self.client.post(self.url, {'lnl_own': 'on'} if on else {})
        self.event = Event2019.objects.get(pk=self.event.pk)
        return response

    def test_ticking_records_no_bill_needed_and_unticking_takes_it_back(self):
        self.tick(True)
        record = self.event.no_bill_needed
        self.assertEqual((record.reason, record.automatic, record.decided_by), ('lnl', True, self.user))
        self.tick(False)
        self.assertFalse(NoBillNeeded.objects.filter(event=self.event).exists())

    def test_the_treasurers_own_decision_is_never_removed(self):
        NoBillNeeded.objects.create(event=self.event, reason='lnl', decided_by=self.user)
        self.tick(True)
        self.tick(False)
        self.assertTrue(NoBillNeeded.objects.filter(event=self.event).exists())

    def test_refused_once_there_is_a_bill(self):
        Billing.objects.create(event=self.event, amount=5, date_billed=timezone.localdate())
        self.assertContains(self.tick(True), 'already has a bill', status_code=400)
        self.assertFalse(self.event.lnl_own)

    def test_needs_the_site_wide_permission(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='edit_event_flags'))
        self.event.submitted_by = self.user
        self.event.save()
        self.tick(True)
        self.assertFalse(self.event.lnl_own)

    def test_what_it_changes(self):
        org = OrgFactory.create(workday_fund=810)
        self.event.org.add(org)
        self.assertEqual(client_type_for(self.event), ClientType.STUDENT_ORG)
        self.event.lnl_own = True
        self.assertEqual(client_type_for(self.event), ClientType.INTERNAL)
        self.event.state = State.ACCEPTED
        self.assertFalse(any('payer' in c.text for c in workflow.warnings_for(self.event, State.CONFIRMED)))

        over = timezone.now() - datetime.timedelta(days=1)
        done = Event2019Factory.create(state=State.HAPPENED, datetime_start=over, datetime_end=over, lnl_own=True,
                                       contact=UserFactory.create())
        self.assertFalse(surveys.due().filter(pk=done.pk).exists())

    def test_undoing_a_review_keeps_the_record(self):
        self.tick(True)
        workflow.move(self.event, State.REVIEWED, self.user)
        workflow.move(self.event, State.CONFIRMED, self.user)
        self.assertTrue(NoBillNeeded.objects.filter(event=self.event).exists())

    def test_reports_file_it_apart(self):
        from finance.calculators import client_type_breakdown

        self.assertEqual(client_type_breakdown(rows=[
            {'event': Event2019Factory.create(lnl_own=True), 'amount': Decimal(10)}])[0]['label'], "LNL's own")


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
