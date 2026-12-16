"""One calendar for everything: who sees what, personal feeds, and the page."""
import datetime
import json
import zoneinfo

from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import cal, entries
from accounts.models import Officer
from events.models import BaseEvent, CalendarNote, CrewSignup, EventGroup, EventKind, OfficeHour, Term
from events.states import State
from meetings.models import Meeting, MeetingType

from .generators import clear_academic_calendar, term_around, crew_row, Event2019Factory, LocationFactory, UserFactory

HOUR = datetime.timedelta(hours=1)


class CalendarTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        cache.clear()
        self.start = timezone.now().replace(microsecond=0) + datetime.timedelta(days=10)
        self.public = self.show('Gala')
        self.public.occurrences.create(name='Setup', start=self.start - 3 * HOUR, end=self.start)
        self.public.occurrences.create(name='Secret meeting', start=self.start, end=self.start, display_on_cal=False)
        self.show('Training', visibility='members')
        self.show('Surprise', visibility='involved', visibility_by_hand=True)
        self.show('Maybe', state=State.REQUESTED, visibility='officers')
        self.show('Called off', state=State.CANCELLED)
        self.show('Never agreed', state=State.CANCELLED, visibility='officers')
        Meeting.objects.create(meeting_type=MeetingType.objects.create(name='General'), datetime=self.start)
        today = timezone.localdate()
        CalendarNote.objects.create(title='No classes', start=today, end=today, audience='members')

    def show(self, name, **values):
        return Event2019Factory.create(**dict(dict(event_name=name, state=State.CONFIRMED, datetime_start=self.start,
                                                   datetime_end=self.start + 2 * HOUR), **values))

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        self.user = type(self.user).objects.get(pk=self.user.pk)

    def names(self, found):
        return {entry.cal_name() for entry in found}

    def test_who_sees_what(self):
        everyone = self.names(entries.for_everyone())
        self.assertIn('Gala', everyone)
        self.assertTrue(any('Setup' in name for name in everyone) and any('General' in name for name in everyone))
        for hidden in ('Training', 'Surprise', 'Maybe', 'Called off', 'No classes', 'Secret meeting'):
            self.assertFalse(any(hidden in name for name in everyone), hidden)

        self.assertEqual(entries.for_members(self.user), [])
        self.allow('view_events')
        members = self.names(entries.for_members(self.user))
        # A cancelled one stays on members' calendars, marked
        self.assertTrue({'Gala', 'Training', 'No classes', 'Cancelled: Called off'} <= members)
        self.assertFalse(members & {'Surprise', 'Maybe', 'Called off'})
        self.assertFalse(any('General' in name for name in members))  # meetings are for those who can list them
        self.assertEqual(entries.for_exec(self.user), [])

        self.allow('approve_event', 'view_hidden_event', 'list_mtgs')
        everything = self.names(entries.for_exec(self.user))
        self.assertTrue({'Gala', 'Training', 'Surprise', 'Maybe'} <= everything)
        self.assertNotIn('Cancelled: Never agreed', everything)
        self.assertTrue(any('General' in name for name in everything))

    def test_a_closed_event_stays_on_the_public_feed_for_a_year(self):
        for name, days in (('Last month', 30), ('Years ago', 800)):
            start = timezone.now() - datetime.timedelta(days=days)
            self.show(name, state=State.CLOSED, datetime_start=start, datetime_end=start + HOUR)
        everyone = self.names(entries.for_everyone())
        self.assertIn('Last month', everyone)
        self.assertNotIn('Years ago', everyone)

    def test_one_lnl_is_not_doing_is_not_coloured_as_waiting(self):
        self.allow('view_events')
        self.show('Band night', state=State.REQUESTED, kind=EventKind.for_purpose('not-ours'), visibility='members')
        rows = json.loads(self.client.get(reverse('cal:api-everything')).content)
        self.assertIn('cal-status-other', {row['title']: row['className'] for row in rows}['Band night'].split())

    def test_an_event_shown_early_is_on_the_members_calendar(self):
        self.allow('view_events')
        self.show('Homecoming', state=State.EXPECTED, visibility='members', visibility_by_hand=True)
        self.show('Said no', state=State.DECLINED, visibility='members', visibility_by_hand=True)
        members = self.names(entries.for_members(self.user))
        self.assertIn('Homecoming', members)
        self.assertNotIn('Said no', members)

    def test_the_page_and_the_feed_agree_about_a_call(self):
        """ With no call time and no parts of their own, someone is expected from the event's first part. """
        crew_row(event=self.public, roles=['A1'], person=self.user)
        call, = self.client.get(reverse('my:calls')).context['calls']
        entry, = entries.my_calls(self.user)
        self.assertEqual((call.start, call.end), (entry.start, entry.end))
        self.assertEqual(call.start, self.start - 3 * HOUR)

    def test_office_hours_fall_on_their_day_and_keep_their_hour(self):
        officer = UserFactory.create()
        Officer.objects.create(user=officer, title='President')
        term = Term.objects.create(term='B', year=2026, classes_start=datetime.date(2026, 10, 19),
                                   classes_end=datetime.date(2026, 12, 11))
        OfficeHour.objects.create(officer=officer, term=term, day=3, location=LocationFactory.create(),
                                  hour_start=datetime.time(13), hour_end=datetime.time(14))
        found = entries.office_hours(datetime.date(2026, 10, 25), datetime.date(2026, 11, 7))
        eastern = zoneinfo.ZoneInfo('America/New_York')
        self.assertEqual([entry.start.astimezone(eastern).strftime('%a %b %d %H') for entry in found],
                         ['Wed Oct 28 13', 'Wed Nov 04 13'])

    def test_office_hours_are_only_on_their_terms_classes_and_only_for_exec(self):
        officer, former = UserFactory.create(), UserFactory.create()
        Officer.objects.create(user=officer, title='President')
        a = Term.objects.create(term='A', year=2026, classes_start=datetime.date(2026, 8, 20),
                                classes_end=datetime.date(2026, 10, 9))
        b = Term.objects.create(term='B', year=2026, classes_start=datetime.date(2026, 10, 19),
                                classes_end=datetime.date(2026, 12, 11))
        for person, term, day in ((officer, a, 1), (officer, b, 2), (former, a, 1), (officer, None, 3)):
            OfficeHour.objects.create(officer=person, term=term, day=day, location=LocationFactory.create(),
                                      hour_start=datetime.time(13), hour_end=datetime.time(14))
        found = entries.office_hours(datetime.date(2026, 9, 28), datetime.date(2026, 10, 25))
        eastern = zoneinfo.ZoneInfo('America/New_York')
        # A's Mondays until its classes end, nothing in fall break, then B's Tuesday
        found.sort(key=lambda entry: entry.start)
        self.assertEqual([entry.start.astimezone(eastern).strftime('%a %b %d') for entry in found],
                         ['Mon Sep 28', 'Mon Oct 05', 'Tue Oct 20'])

    def test_my_calls(self):
        call = self.start - 4 * HOUR
        crew_row(event=self.public, roles=['A1'], person=self.user, call_time=call)
        CrewSignup.objects.create(event=self.public, person=self.user)  # the position says more
        other = self.show('Training day')
        CrewSignup.objects.create(event=other, person=self.user)
        crew_row(event=self.show('Later off', state=State.CANCELLED), person=self.user, roles=['A1'])
        self.assertEqual([(entry.name, entry.start) for entry in entries.my_calls(self.user)],
                         [('A1: Gala', call), ('Coming to Training day', self.start)])

    def feed(self, which, key=None):
        cache.clear()
        key = key or type(self.user).objects.get(pk=self.user.pk).preferences.calendar_key
        return self.client.get(reverse('cal:feed-personal', args=[self.user.pk, key, which]))

    def test_personal_addresses(self):
        page = reverse('events:calendar')
        self.assertEqual(self.client.get(page).status_code, 403)
        self.allow('view_events')
        response = self.client.get(page)
        self.assertEqual([name for name, _ in response.context['feeds']], ['My calls', 'What LNL is doing', 'Office hours'])
        crew_row(event=self.public, roles=['A1'], person=self.user)
        self.client.logout()  # a calendar app never signs in
        self.assertContains(self.feed('calls'), 'A1: Gala')
        members = self.feed('members')
        self.assertContains(members, 'Training')
        self.assertNotContains(members, 'Surprise')
        self.assertNotContains(self.feed('exec'), 'Gala')
        self.assertEqual(self.feed('calls', 'wrong').status_code, 404)

    def test_a_feed_follows_the_persons_permissions(self):
        self.allow('view_events')
        self.client.get(reverse('events:calendar'))
        self.assertContains(self.feed('members'), 'Training')
        self.user.user_permissions.clear()
        self.assertNotContains(self.feed('members'), 'Training')
        type(self.user).objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.feed('members').status_code, 404)

    def test_new_addresses_stop_the_old_ones(self):
        self.allow('view_events')
        self.client.get(reverse('events:calendar'))
        old = type(self.user).objects.get(pk=self.user.pk).preferences.calendar_key
        self.client.post(reverse('events:calendar'))
        self.assertEqual(self.feed('members', old).status_code, 404)
        self.assertEqual(self.feed('members').status_code, 200)

    def test_nobody_without_a_key_has_a_feed(self):
        other = UserFactory.create()
        self.assertEqual(self.client.get('/list/my/%d/x/calls.ics' % other.pk).status_code, 404)

    def test_the_pages_json(self):
        self.allow('view_events')
        url = reverse('cal:api-everything')
        first, last = (self.start + datetime.timedelta(days=days) for days in (-1, 1))
        ask = {'start': first.isoformat(), 'end': last.isoformat()}
        rows = json.loads(self.client.get(url, ask).content)
        self.assertEqual({row['title'] for row in rows if 'Setup' not in row['title']}, {'Gala', 'Training', 'Cancelled: Called off'})
        self.assertEqual(next(row for row in rows if row['title'] == 'Gala')['url'],
                         reverse('events:detail', args=[self.public.pk]))
        Officer.objects.create(user=self.user, title='President')
        OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self), day=first.isoweekday() % 7,
                                  location=LocationFactory.create(), hour_start=datetime.time(13), hour_end=datetime.time(14))
        self.assertNotIn('Office hours', self.client.get(url, ask).content.decode())
        self.assertIn('Office hours', self.client.get(url, dict(ask, hours=1)).content.decode())
        self.assertContains(self.feed('hours', self.client.get(reverse('events:calendar')).context['feeds'][0][1].split('/')[-2]),
                            'Office hours')
        self.assertNotIn('Maybe', self.client.get(url, dict(ask, undecided=1)).content.decode())

    def rows(self, name, *args, **ask):
        return json.loads(self.client.get(reverse(name, args=args), ask).content)

    def test_what_each_calendar_offers(self):
        def chips(which):
            return {kind: on for kind, _, on in cal.offered(self.user, which)}
        self.assertEqual(chips('public'), {'event': True, 'part': True, 'academic': True})
        self.assertNotIn('meeting', chips('list'))  # only for those who can list meetings
        self.allow('list_mtgs')
        self.assertEqual((chips('list')['meeting'], chips('list')['hours'], chips('everything')['meeting']),
                         (False, False, True))
        self.assertNotIn(cal.UNDECIDED, chips('everything'))
        self.allow('approve_event')
        self.assertIs(chips('everything')[cal.UNDECIDED], False)
        self.assertNotIn(cal.UNDECIDED, chips('list'))

    def test_each_entry_says_what_it_is_and_show_picks_the_kinds(self):
        self.allow('view_events', 'list_mtgs')
        Officer.objects.create(user=self.user, title='President')
        OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self), day=1,
                                  location=LocationFactory.create(), hour_start=datetime.time(13), hour_end=datetime.time(14))
        CalendarNote.objects.create(title='No classes', start=timezone.localdate(), end=timezone.localdate(), audience='members')
        # From yesterday to the day after the term's classes end, as dates (a time's + would need quoting)
        ask = {'start': (timezone.localdate() - datetime.timedelta(days=1)).isoformat(),
               'end': (timezone.localdate() + datetime.timedelta(days=31)).isoformat()}
        kinds = {}
        for row in self.rows('cal:api-everything', show=','.join(cal.KINDS), **ask):
            kinds.setdefault(row['kind'], set()).add(row['title'])
        self.assertEqual(kinds.keys(), set(cal.KINDS))
        self.assertIn('Setup for Gala', kinds['part'])
        self.assertIn('General meeting', kinds['meeting'])  # named by its type on the site's calendars
        self.assertNotIn('hours', {row['kind'] for row in self.rows('cal:api-everything', **ask)})  # off at first
        self.assertEqual({row['kind'] for row in self.rows('cal:api-everything', show='meeting,nonsense', **ask)},
                         {'meeting'})
        self.assertEqual(self.rows('cal:api-everything', show='', **ask), [])

        # An event list on the calendar offers the same, meetings and office hours off at first; a note is an academic date
        self.assertIn('No classes', kinds['academic'])
        listed = {row['kind'] for row in self.rows('cal:api-everything', status='all', **ask)}
        self.assertTrue({'event', 'part', 'academic'} <= listed and not listed & {'meeting', 'hours'}, listed)
        self.assertEqual({row['kind'] for row in self.rows('cal:api-everything', status='all', show='meeting,hours', **ask)},
                         {'meeting', 'hours'})

    def test_undecided_events_are_chosen_beside_the_kinds_by_exec_only(self):
        self.allow('view_events')

        def names(**ask):
            return {row['title'] for row in self.rows('cal:api-everything', **ask)}
        self.assertNotIn('Maybe', names(show='event,undecided'))
        self.allow('approve_event', 'view_hidden_event')
        self.assertNotIn('Maybe', names())
        self.assertIn('Maybe', names(show='event,undecided'))
        self.assertIn('Maybe', names(undecided=1))  # the Calendar page's old address
        # Each says whether members see it, so the calendar can show or hide them without asking again
        marked = {row['title']: row.get('undecided') for row in self.rows('cal:api-everything', show='event,undecided')}
        self.assertEqual((marked['Maybe'], marked['Surprise'], marked['Gala']), (True, True, None))

    def test_the_public_calendar_gives_parts_and_nothing_else_new(self):
        self.allow('view_events', 'list_mtgs', 'approve_event', 'view_hidden_event')
        rows = self.rows('cal:api-public', show=','.join(cal.KINDS) + ',undecided')
        self.assertEqual({row['title'] for row in rows if row['kind'] in ('event', 'part')}, {'Gala', 'Setup for Gala'})
        self.assertFalse({row['kind'] for row in rows} & {'meeting', 'hours'})

    def test_the_show_filter_follows_the_address_on_every_calendar(self):
        self.allow('view_events', 'approve_event')

        def ticked(**ask):
            chips = self.client.get(reverse('events:calendar'), ask).context['calendar_show']
            return {kind for kind, _, on in chips if on}
        self.assertEqual(ticked(), {'event', 'part', 'academic'})  # no meetings: they can't list them
        self.assertEqual(ticked(hours=1, undecided=1), {'event', 'part', 'academic', 'hours', cal.UNDECIDED})
        self.assertEqual(ticked(show='meeting,hours'), {'hours'})
        page = self.client.get(reverse('events:calendar'))
        self.assertContains(page, 'data-lnl-calendar="%s"' % reverse('cal:api-everything'))
        self.assertContains(page, 'Undecided and hidden')
        self.assertContains(self.client.get(reverse('cal:list')), 'data-lnl-calendar-show')

    def test_one_calendar_page_for_the_members_calendar_and_every_list(self):
        self.allow('view_events', 'approve_event', 'view_hidden_event')
        # An event list's Calendar switch opens the Calendar page with that list, keeping where it was
        switch = self.client.get(reverse('events:list'), {'status': 'requested', 'view': 'calendar', 'from': '2027-03-01',
                                                          'projection': 'show', 'show': 'event'})
        self.assertRedirects(switch, reverse('events:calendar') + '?projection=show&show=event&date=2027-03-01&status=requested',
                             fetch_redirect_response=False)
        page = self.client.get(reverse('events:calendar'), {'status': 'requested'})
        self.assertEqual(page.context['chosen'], 'requested')
        self.assertContains(page, 'data-lnl-calendar="%s?status=requested"' % reverse('cal:api-everything'))
        self.assertNotContains(page, 'data-lnl-calendar-list')  # the list and the calendar aren't switched between
        self.assertEqual(page.context['events_note'], 'Requested')  # said on the Events chip, not hidden in its menu
        # The list decides which events: Undecided and hidden waits out of sight, for choosing the members' calendar again
        self.assertContains(page, ' hidden><input class="form-check-input" type="checkbox" value="undecided"')
        self.assertIn(('requested', 'Requested'), page.context['lists'])
        # Its feed holds what the list does: an undecided event, which the members' calendar leaves out
        self.assertIn('Maybe', {row['title'] for row in self.rows('cal:api-everything', status='requested')})
        self.assertNotIn('Maybe', {row['title'] for row in self.rows('cal:api-everything')})
        # A list they can't open, or one that doesn't exist, leaves the members' calendar
        self.assertIsNone(self.client.get(reverse('events:calendar'), {'status': 'nonsense'}).context['chosen'])
        self.assertEqual(self.client.get(reverse('cal:api-everything'), {'status': 'nonsense'}).status_code, 404)
        # The side chosen in the menu is said on the chip too (last: choosing it is remembered for the next request)
        self.assertEqual(self.client.get(reverse('events:calendar'), {'status': 'requested', 'projection': 'only'})
                         .context['events_note'], 'Requested · Projection')

    def test_the_feed_asks_the_database_the_same_however_many_events(self):
        self.allow('view_events', 'list_mtgs', 'approve_event', 'view_hidden_event')

        def queries():
            with CaptureQueriesContext(connection) as asked:
                self.client.get(reverse('cal:api-everything'), {'show': ','.join(cal.KINDS) + ',undecided'})
            return len(asked)
        queries()  # the first also fills the permission cache
        before = queries()
        for name in ('Invented Recital', 'Invented Play'):
            self.show(name).occurrences.create(name='Load in', start=self.start - HOUR, end=self.start)
        self.assertEqual(queries(), before)

    def test_an_event_its_parts_and_its_group_go_together(self):
        self.allow('view_events')
        rows = {row['title']: row for row in self.rows('cal:api-everything')}
        gala, setup = rows['Gala'], rows['Setup for Gala']
        self.assertEqual(gala['together'], setup['together'])
        self.assertEqual((gala['parts'], setup['partName'], setup['eventName']), (1, 'Setup', 'Gala'))  # one is hidden
        self.assertEqual((gala['className'].split()[0], setup['className'].split()[0]), ('cal-kind-event', 'cal-kind-part'))
        self.assertTrue(setup['description'].startswith('Occurrence of Gala\n'), setup['description'])
        self.assertTrue(gala['description'].startswith('1 occurrence\n'), gala['description'])
        self.assertNotEqual(gala['together'], rows['Training']['together'])
        self.assertNotIn('parts', rows['Training'])

        BaseEvent.objects.filter(event_name__in=['Gala', 'Training']).update(
            group=EventGroup.objects.create(name='Spring Weekend'))
        rows = {row['title']: row for row in self.rows('cal:api-everything')}
        self.assertEqual({rows[name]['together'] for name in ('Gala', 'Setup for Gala', 'Training')},
                         {rows['Gala']['together']})
        self.assertEqual(rows['Setup for Gala']['groupName'], 'Spring Weekend')
        self.assertTrue(rows['Training']['description'].startswith('In Spring Weekend\n'))
        self.assertFalse(any('groupName' in row for row in self.rows('cal:api-public')))  # the group's name is ours


class CalendarNotePageTests(ViewTestCase):
    """Adding, changing and deleting calendar notes from the Calendar page."""

    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def rows(self, *rows):
        data = {'notes-TOTAL_FORMS': len(rows), 'notes-INITIAL_FORMS': 0}
        for index, row in enumerate(rows):
            data.update({'notes-%d-%s' % (index, key): value for key, value in row.items()})
        return self.client.post(reverse('events:calendar-note-new'), data)

    def test_adding_several_notes(self):
        url = reverse('events:calendar-note-new')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow('view_events', 'add_calendarnote')
        self.assertContains(self.client.get(reverse('events:calendar')), 'Add notes')
        self.assertEqual(len(self.client.get(url).context['formset'].forms), 3)
        answer = self.rows({'title': 'Spring break', 'start': '2027-03-06', 'end': '2027-03-14', 'audience': 'public'},
                           {'title': 'Reading day', 'start': '2027-02-23', 'audience': 'members'},
                           {'audience': 'public'})  # an empty row, as the page starts with
        self.assertRedirects(answer, reverse('events:calendar') + '?date=2027-02-23', fetch_redirect_response=False)
        self.assertEqual([(n.title, n.start, n.end, n.audience) for n in CalendarNote.objects.all()],
                         [('Reading day', datetime.date(2027, 2, 23), datetime.date(2027, 2, 23), 'members'),
                          ('Spring break', datetime.date(2027, 3, 6), datetime.date(2027, 3, 14), 'public')])

    def test_a_bad_row_saves_none(self):
        self.allow('view_events', 'add_calendarnote')
        answer = self.rows({'title': 'Fine', 'start': '2027-03-01', 'audience': 'public'},
                           {'title': 'Backwards', 'start': '2027-03-14', 'end': '2027-03-10', 'audience': 'public'})
        self.assertContains(answer, "can&#x27;t be before the first")
        self.assertFalse(CalendarNote.objects.exists())
        # A row taken out with its X is left out.
        self.rows({'title': 'Kept', 'start': '2027-03-01', 'audience': 'public'},
                  {'title': 'Dropped', 'start': '2027-03-02', 'audience': 'public', 'DELETE': 'on'})
        self.assertEqual([note.title for note in CalendarNote.objects.all()], ['Kept'])

    def test_changing_and_deleting_one(self):
        note = CalendarNote.objects.create(title='Spring break', start=datetime.date(2027, 3, 6),
                                           end=datetime.date(2027, 3, 14), audience='public')
        url = reverse('events:calendar-note', args=[note.pk])
        self.allow('view_events')
        feed = reverse('cal:api-everything') + '?start=2027-03-01&end=2027-03-31'
        self.assertEqual({row['title']: row['url'] for row in json.loads(self.client.get(feed).content)}['Spring break'],
                         '')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow('change_calendarnote')
        self.assertEqual({row['title']: row['url'] for row in json.loads(self.client.get(feed).content)}['Spring break'],
                         url)
        page = self.client.get(url)
        self.assertNotContains(page, 'name="delete"')
        self.client.post(url, {'title': 'Spring recess', 'start': '2027-03-06', 'end': '2027-03-14', 'audience': 'public'})
        note.refresh_from_db()
        self.assertEqual(note.title, 'Spring recess')
        self.assertEqual(self.client.post(url, {'delete': ''}).status_code, 403)
        self.allow('delete_calendarnote')
        self.assertContains(self.client.get(url), 'name="delete"')
        self.assertRedirects(self.client.post(url, {'delete': ''}), reverse('events:calendar'),
                             fetch_redirect_response=False)
        self.assertFalse(CalendarNote.objects.exists())

    def test_back_to_the_calendar_it_came_from(self):
        note = CalendarNote.objects.create(title='Spring break', start=datetime.date(2027, 3, 6),
                                           end=datetime.date(2027, 3, 14), audience='public')
        self.allow('view_events', 'change_calendarnote')
        url = reverse('events:calendar-note', args=[note.pk])
        came_from = reverse('events:list') + '?status=upcoming&view=calendar&date=2027-03-01'
        page = self.client.get(url, {'next': came_from})
        self.assertContains(page, 'href="%s"' % came_from.replace('&', '&amp;'))
        row = {'title': 'Spring recess', 'start': '2027-03-06', 'end': '2027-03-14', 'audience': 'public'}
        self.assertRedirects(self.client.post(url, dict(row, next=came_from)), came_from, fetch_redirect_response=False)
        # Only back into the site.
        self.assertRedirects(self.client.post(url, dict(row, next='https://example.com/')), reverse('events:calendar'),
                             fetch_redirect_response=False)
        # A note on the Calendar page is drawn as a note, and opens its edit page.
        feed = reverse('cal:api-everything') + '?start=2027-03-01&end=2027-03-31'
        rows = {row['title']: row for row in json.loads(self.client.get(feed).content)}
        self.assertEqual(set(rows['Spring recess']['className'].split()), {'cal-note', 'cal-kind-academic'})
