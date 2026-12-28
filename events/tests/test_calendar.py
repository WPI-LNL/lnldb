"""One calendar for everything: who sees what, the feed, and the page."""
import datetime
import json
import zoneinfo
from urllib.parse import parse_qsl, urlsplit

import icalendar
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.test import TestCase

from data.tests.util import ViewTestCase
from events import cal, entries, terms
from accounts.models import Officer
from events.models import BaseEvent, CalendarNote, EventGroup, EventKind, OfficeHour, Term, with_bills
from events.lists import LISTS
from events.states import State
from finance.models import Billing, MultiBilling, NoBillNeeded
from meetings.models import Meeting, MeetingType

from .generators import clear_academic_calendar, term_around, Event2019Factory, LocationFactory, UserFactory
from .util import EventViewTestCase

HOUR = datetime.timedelta(hours=1)
DAY = datetime.timedelta(days=1)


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
        return Event2019Factory.create(**{'event_name': name, 'state': State.CONFIRMED, 'datetime_start': self.start,
                                          'datetime_end': self.start + 2 * HOUR, **values})

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        self.user = type(self.user).objects.get(pk=self.user.pk)

    def names(self, found):
        return {entry.cal_name() for entry in found}

    def test_a_strike_in_another_month_brings_its_event(self):
        self.allow('view_events')
        strike = self.start + 40 * DAY
        self.public.occurrences.create(name='Strike', start=strike, end=strike + HOUR)
        setup = self.start - 8 * DAY
        self.public.occurrences.create(name='Load-in', start=setup, end=setup + HOUR)
        for page in ('cal:api-everything', 'cal:api-public'):
            for name, day in (('Strike', strike), ('Load-in', setup)):
                found = json.loads(self.client.get(reverse(page), {
                    'start': (day - DAY).date().isoformat(), 'end': (day + 2 * DAY).date().isoformat()}).content)
                self.assertTrue(any(name in entry['title'] for entry in found), (page, name))

    def test_who_sees_what(self):
        feed = self.names(entries.for_feed())
        # Production's one feed: confirmed events members see, their shown parts, and every meeting
        self.assertTrue({'Gala', 'Training'} <= feed)
        self.assertTrue(any('Setup' in name for name in feed) and any('General' in name for name in feed))
        for hidden in ('Surprise', 'Maybe', 'Called off', 'Never agreed', 'No classes', 'Secret meeting'):
            self.assertFalse(any(hidden in name for name in feed), hidden)

        self.assertEqual(entries.for_members(self.user), [])
        self.allow('view_events')
        members = self.names(entries.for_members(self.user))
        # A canceled one stays on members' calendars, marked
        self.assertTrue({'Gala', 'Training', 'No classes', 'Canceled: Called off'} <= members)
        self.assertFalse(members & {'Surprise', 'Maybe', 'Called off'})
        self.assertFalse(any('General' in name for name in members))  # meetings are for those who can list them
        self.assertEqual(entries.for_exec(self.user), [])

        self.allow('approve_event', 'view_hidden_event', 'list_mtgs')
        everything = self.names(entries.for_exec(self.user))
        self.assertTrue({'Gala', 'Training', 'Surprise', 'Maybe'} <= everything)
        self.assertNotIn('Canceled: Never agreed', everything)
        self.assertTrue(any('General' in name for name in everything))

    def test_a_closed_event_stays_on_the_feed_for_a_year(self):
        for name, days in (('Last month', 30), ('Years ago', 800)):
            start = timezone.now() - datetime.timedelta(days=days)
            self.show(name, state=State.CLOSED, datetime_start=start, datetime_end=start + HOUR)
        feed = self.names(entries.for_feed())
        self.assertIn('Last month', feed)
        self.assertNotIn('Years ago', feed)

    def test_the_feed_leaves_out_tests_old_meetings_and_what_isnt_lnls_events(self):
        self.show('Trial run', kind=EventKind.for_purpose('test'))
        self.show('Billed anyway', state=State.CANCELLED, costs_billed=True)
        long_ago = timezone.now() - datetime.timedelta(days=800)
        Meeting.objects.create(meeting_type=MeetingType.objects.create(name='Ancient'), datetime=long_ago)
        Meeting.objects.create(meeting_type=MeetingType.objects.create(name='Interviews', public_calendar=False),
                               datetime=self.start)
        Officer.objects.create(user=self.user, title='President')
        OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self),
                                  day=timezone.localdate().isoweekday() % 7, location=LocationFactory.create(),
                                  hour_start=datetime.time(13), hour_end=datetime.time(14))
        CalendarNote.objects.create(title='Open house', start=timezone.localdate(), end=timezone.localdate(),
                                    audience='public')
        feed = self.client.get(reverse('cal:feed')).content.decode()
        self.assertIn('Interviews', feed)  # every meeting type
        for left_out in ('Trial run', 'Billed anyway', 'Ancient', 'Office hours', 'Open house', 'No classes', ' begins'):
            self.assertNotIn(left_out, feed)

    def test_one_lnl_is_not_doing_is_not_colored_as_waiting(self):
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

    def test_every_feed_entry_has_its_link_in_the_description(self):
        """Most calendars hide the URL field, so a subscriber only sees the link if the description has it (#602)."""
        feed = icalendar.Calendar.from_ical(self.client.get(reverse('cal:feed')).content)
        entries_found = feed.walk('VEVENT')
        self.assertTrue(entries_found)
        for entry in entries_found:
            self.assertIn(str(entry['url']), str(entry['description']), entry['summary'])

    def test_an_entry_with_no_page_of_its_own_gets_no_link(self):
        """A term, a break and a calendar note only have the site's home address, which says nothing."""
        term_around(timezone.localdate(), test=self)
        without = terms.calendar_entries() + [CalendarNote.objects.create(
            title='Open house', start=timezone.localdate(), end=timezone.localdate(), audience='public')]
        self.assertGreater(len(without), 2)
        for entry in without:
            self.assertNotIn('http', cal.described(entry), entry.cal_name())
        event = self.show('Concert')
        self.assertIn(event.cal_link(), cal.described(event))

    def test_only_the_calendar_page_offers_the_feed(self):
        self.allow('view_events')
        page = self.client.get(reverse('events:calendar'))
        self.assertContains(page, 'value="http://testserver/list/feed.ics"')
        self.assertNotContains(self.client.get(reverse('cal:list')), 'calInfoModal')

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

    def test_the_calendar_json_has_what_members_see_and_office_hours_when_asked(self):
        self.allow('view_events')
        url = reverse('cal:api-everything')
        first, last = (self.start + datetime.timedelta(days=days) for days in (-1, 1))
        ask = {'start': first.isoformat(), 'end': last.isoformat()}
        rows = json.loads(self.client.get(url, ask).content)
        self.assertEqual({row['title'] for row in rows if 'Setup' not in row['title']}, {'Gala', 'Training', 'Canceled: Called off'})
        self.assertEqual(next(row for row in rows if row['title'] == 'Gala')['url'],
                         reverse('events:detail', args=[self.public.pk]))
        Officer.objects.create(user=self.user, title='President')
        OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self), day=first.isoweekday() % 7,
                                  location=LocationFactory.create(), hour_start=datetime.time(13), hour_end=datetime.time(14))
        self.assertNotIn('Office hours', self.client.get(url, ask).content.decode())
        self.assertIn('Office hours', self.client.get(url, dict(ask, hours=1)).content.decode())
        self.assertNotIn('Maybe', self.client.get(url, dict(ask, undecided=1)).content.decode())

    def rows(self, name, *args, **ask):
        return json.loads(self.client.get(reverse(name, args=args), ask).content)

    def test_a_calendar_page_comes_with_its_first_months(self):
        """The months the page opens on are in the page, as the feed would answer for them, so the first drawing waits
        for no second request. The script uses them only when they were asked for the choices it would ask for."""
        self.allow('view_events')
        day = timezone.localtime(self.start).date()
        pages = (('events:calendar', 'cal:api-everything', 'everything'), ('cal:list', 'cal:api-public', 'public'))
        for page, feed, which in pages:
            response = self.client.get(reverse(page), {'date': day.isoformat()})
            came = response.context['opening']
            self.assertContains(response, '<script id="lnl-calendar-opening" type="application/json">', count=1)
            self.assertEqual(came['show'], sorted(choice for choice, _, _ in cal.offered(self.user, which)))
            first, last = (cal._month(day.year, day.month, by) for by in (-1, 1))
            self.assertEqual((came['first'], came['last']), ('%04d-%02d' % first, '%04d-%02d' % last))
            ask = {'start': came['first'] + '-01', 'end': '%04d-%02d-01' % cal._month(day.year, day.month, 2),
                   'show': ','.join(came['show'])}
            self.assertEqual(came['entries'], json.loads(self.client.get(reverse(feed), ask).content))
            self.assertIn('Gala', {entry['title'] for entry in came['entries']})
        # A day that isn't one opens on today, and December's months run into the next year.
        self.assertEqual(self.client.get(reverse('events:calendar'), {'date': 'soon'}).status_code, 200)
        self.assertEqual([cal._month(2026, 12, by) for by in (-1, 1, 2)], [(2026, 11), (2027, 1), (2027, 2)])
        self.assertEqual(cal._month(2027, 1, -1), (2026, 12))

    def test_what_each_calendar_offers(self):
        def chips(which):
            return {kind: on for kind, _, on in cal.offered(self.user, which)}
        # No stages to choose, and meetings for anyone (one type here, so no menu of types)
        self.assertEqual(chips('public'), {'event': True, 'part': True, 'meeting': True, 'academic': True})
        self.assertNotIn('meeting', chips('everything'))  # only for those who can list meetings
        self.allow('list_mtgs')
        self.assertEqual((chips('everything')['meeting'], chips('everything')['hours']), (True, False))
        # Every stage on at first; the one still being decided is exec's alone
        self.assertEqual({stage for stage in cal.STAGES if chips('everything').get(stage)}, set(cal.STAGES) - {cal.UNDECIDED})
        self.assertNotIn(cal.UNDECIDED, chips('everything'))
        self.assertIs(chips('everything')[cal.NEEDS_CHIEF], False)
        self.allow('approve_event')
        self.assertIs(chips('everything')[cal.UNDECIDED], True)

    def test_each_event_says_its_stage_and_whether_it_needs_a_chief(self):
        self.allow('view_events', 'approve_event', 'view_hidden_event')
        rows = {row['title']: row for row in self.rows('cal:api-everything', show='event,part,' + ','.join(cal.STAGES))}
        self.assertEqual({name: rows[name]['stage'] for name in ('Gala', 'Maybe', 'Canceled: Called off')},
                         {'Gala': 'confirmed', 'Maybe': cal.UNDECIDED, 'Canceled: Called off': 'off'})
        self.assertEqual(rows['Setup for Gala']['stage'], 'confirmed')  # a part takes its event's
        self.assertTrue(rows['Gala'].get('needsChief') and rows['Setup for Gala'].get('needsChief'))  # nobody leads it
        self.assertNotIn('needsChief', next(row for row in self.rows('cal:api-public') if row['kind'] == 'event'))
        for state, stage in ((State.EXPECTED, cal.UNDECIDED), (State.ACCEPTED, cal.UNDECIDED), (State.HAPPENED, 'review'),
                             (State.REVIEWED, 'done'), (State.CLOSED, 'done'), (State.DECLINED, 'off')):
            self.public.state = state
            self.assertEqual(cal.stage_of(self.public), stage, state)
        self.public.costs_billed = True  # canceled with its costs billed: titled "Canceled", so off with the rest
        self.assertEqual(cal.stage_of(self.public), 'off')
        self.public.kind, self.public.state = EventKind.for_purpose(EventKind.Purpose.NOT_OURS), State.REQUESTED
        self.assertEqual(cal.stage_of(self.public), 'other')  # one LNL turned out not to be doing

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
        self.assertIn('No classes', kinds['academic'])  # a note is an academic date

    def test_a_range_no_calendar_reaches_is_no_range(self):
        self.assertIsNone(cal.moment_from('0001-01-01'))
        self.assertIsNone(cal.moment_from('9999-12-31'))
        self.assertEqual(cal.moment_from('2026-03-02').year, 2026)
        self.assertOk(self.client.get(reverse('cal:api-public'), {'start': '0001-01-01', 'end': '0001-02-01'}))

    def test_events_still_being_decided_are_ticked_by_exec_only(self):
        self.allow('view_events')

        def names(**ask):
            return {row['title'] for row in self.rows('cal:api-everything', **ask)}
        self.assertNotIn('Maybe', names(show='event,' + cal.UNDECIDED))
        self.allow('approve_event', 'view_hidden_event')
        self.assertIn('Maybe', names())  # ticked at first for exec
        self.assertNotIn('Maybe', names(show='event'))
        self.assertIn('Maybe', names(show='event,' + cal.UNDECIDED))
        self.assertIn('Maybe', names(show='event,undecided'))  # the old word
        self.assertIn('Maybe', names(undecided=1))  # the Calendar page's old address

    def test_the_public_calendar_gives_parts_and_meetings_and_nothing_else_new(self):
        self.allow('view_events', 'list_mtgs', 'approve_event', 'view_hidden_event')
        rows = self.rows('cal:api-public', show=','.join(cal.KINDS) + ',' + ','.join(cal.STAGES))
        self.assertEqual({row['title'] for row in rows if row['kind'] in ('event', 'part')}, {'Gala', 'Setup for Gala'})
        self.assertNotIn('hours', {row['kind'] for row in rows})
        meeting = next(row for row in rows if row['kind'] == 'meeting')
        self.assertEqual((meeting['title'], meeting['url']), ('General meeting', ''))  # its page is for members

    def test_the_public_calendar_stops_at_confirmed(self):
        """Where an event is with its review and its bill is for members. The public calendar keeps it confirmed, and its
        parts with it."""
        self.allow('view_events')
        billed = self.show('Billed early', state=State.REVIEWED)
        Billing.objects.create(event=billed, amount=100, date_billed=timezone.localdate())
        self.show('Reviewed early', state=State.REVIEWED).occurrences.create(
            name='Load in', start=self.start - HOUR, end=self.start)
        self.show('Marked early', state=State.HAPPENED)
        public = {row['title']: row for row in self.rows('cal:api-public')}
        members = {row['title']: row for row in self.rows('cal:api-everything', show='event,part,' + ','.join(cal.STAGES))}
        for name, stage, color in (('Billed early', 'done', 'cal-status-awaiting-payment'),
                                   ('Reviewed early', 'done', 'cal-status-to-be-billed'),
                                   ('Load in for Reviewed early', 'done', 'cal-status-to-be-billed'),
                                   ('Marked early', 'review', 'cal-status-happened')):
            with self.subTest(name):
                self.assertEqual(public[name]['stage'], 'confirmed')
                self.assertEqual(public[name]['className'].split()[1:], ['cal-status-confirmed'])
                self.assertEqual((members[name]['stage'], members[name]['className'].split()[1]), (stage, color))
        self.assertLessEqual({row['stage'] for row in public.values() if 'stage' in row}, set(cal.PUBLIC_STAGES))

    def test_the_meetings_menu_and_which_meetings_are_public(self):
        self.allow('view_events', 'list_mtgs')
        MeetingType.objects.filter(name='General').update(public_name='General Body Meetings', public_order=1)
        board = MeetingType.objects.create(name='Exec', public_name='Open Exec Meetings', public_order=2)
        brc = MeetingType.objects.create(name='BRC')
        private = MeetingType.objects.create(name='Interviews', public_calendar=False)
        for kind in (board, brc, private):
            Meeting.objects.create(meeting_type=kind, datetime=self.start)
        general = MeetingType.objects.get(name='General')
        boxes = ['meeting-%d' % general.pk, 'meeting-%d' % board.pk, cal.OTHER_MEETINGS]
        # A box per type with a public name, then Other, all ticked at first, on both calendars
        for which in ('everything', 'public'):
            self.assertEqual([(kind, on) for kind, _, on in cal.offered(self.user, which) if kind.startswith('meeting-')],
                             [(box, True) for box in boxes])

        def meetings(name, **ask):
            return {row['title']: row['meetingType'] for row in self.rows(name, **ask) if row['kind'] == 'meeting'}
        members = meetings('cal:api-everything', show='meeting')  # an old link with no types: every type
        self.assertEqual(members, {'General meeting': boxes[0], 'Exec meeting': boxes[1], 'BRC meeting': boxes[2],
                                   'Interviews meeting': boxes[2]})
        self.assertEqual(meetings('cal:api-public'), {'General meeting': boxes[0], 'Exec meeting': boxes[1],
                                                      'BRC meeting': boxes[2]})  # not the type kept to members
        Meeting.objects.create(meeting_type=brc, datetime=timezone.now() - datetime.timedelta(days=2))
        ask = {'start': (timezone.localdate() - datetime.timedelta(days=7)).isoformat(),
               'end': (timezone.localdate() + datetime.timedelta(days=30)).isoformat()}
        self.assertEqual(len([row for row in self.rows('cal:api-public', **ask) if row['title'] == 'BRC meeting']), 1)  # gone once past
        # The page draws Meetings as a split chip, its boxes grayed with it
        page = self.client.get(reverse('events:calendar'), {'show': 'event,meeting,' + boxes[0]})
        self.assertContains(page, 'aria-label="Which meetings"')
        self.assertContains(page, 'value="%s" data-lnl-calendar-under="meeting" checked' % boxes[0])
        self.assertContains(page, 'value="%s" data-lnl-calendar-under="meeting">' % boxes[1])

    def test_the_show_filter_follows_the_address_on_every_calendar(self):
        self.allow('view_events', 'approve_event')

        def ticked(**ask):
            chips = self.client.get(reverse('events:calendar'), ask).context['calendar_show']
            return {chip.kind for chip in chips if chip.ticked and (chip.kind not in cal.STAGES or chip.kind == cal.UNDECIDED)}
        self.assertEqual(ticked(), {'event', 'part', 'academic', cal.UNDECIDED})  # no meetings: they can't list them
        self.assertEqual(ticked(hours=1, undecided=1), {'event', 'part', 'academic', 'hours', cal.UNDECIDED})
        self.assertEqual(ticked(show='meeting,hours'), {'hours'})
        page = self.client.get(reverse('events:calendar'))
        self.assertContains(page, 'data-lnl-calendar="%s"' % reverse('cal:api-everything'))
        # One menu of tick boxes: the stages, which are the key to the colors, so there is no key under it
        self.assertContains(page, 'data-kind="event" data-stage="%s"' % cal.UNDECIDED)
        self.assertContains(page, 'Only ones that need a chief')
        self.assertNotContains(page, 'lnl-cal-key')
        self.assertNotContains(page, '<select')
        public = self.client.get(reverse('cal:list'))
        self.assertContains(public, 'data-lnl-calendar-show')
        self.assertNotContains(public, 'data-kind="event" data-stage')  # no stages to choose in its menu
        # Its key has only the colors a public event can have, never the billing ones
        self.assertContains(public, 'lnl-cal-key')
        self.assertEqual([stage for stage, _ in public.context['calendar_key']], list(cal.PUBLIC_STAGES))
        self.assertNotContains(public, 'Waiting for billing review')

    def test_the_public_list_shows_a_dash_when_every_part_is_kept_off_it(self):
        self.assertContains(self.client.get(reverse('cal:list')), 'Setup')
        self.public.occurrences.get(name='Setup').delete()
        page = self.client.get(reverse('cal:list')).content.decode()
        self.assertNotIn('Secret meeting', page)
        self.assertRegex(page, r'data-label="Schedule">\s*<span class="lnl-na"')

    def test_the_public_calendar_sends_names_as_plain_text(self):
        self.public.event_name = 'Rock & Roll'
        self.public.save()
        rows = self.rows('cal:api-public')
        self.assertIn('Rock & Roll', {row['title'] for row in rows})
        self.assertNotIn('Rock &amp; Roll', json.dumps(rows))

    def test_an_old_link_to_a_lists_calendar_ticks_its_stage(self):
        self.allow('view_events', 'approve_event', 'view_hidden_event')
        # An event list's old Calendar link opens the Calendar page, keeping where it was
        switch = self.client.get(reverse('events:list'), {'status': 'requested', 'view': 'calendar', 'from': '2027-03-01',
                                                          'projection': 'show'})
        self.assertEqual(switch.status_code, 302)
        address = urlsplit(switch['Location'])
        self.assertEqual(address.path, reverse('events:calendar'))
        asks = dict(parse_qsl(address.query))  # where it was and what to tick, and nothing else
        self.assertEqual((asks.pop('projection'), asks.pop('date'), list(asks)), ('show', '2027-03-01', ['show']))
        landed = self.client.get(switch['Location'])  # in one step: the address says which stage to tick already
        self.assertEqual(landed.status_code, 200)
        self.assertEqual({chip.kind for chip in landed.context['calendar_show'] if chip.ticked} & set(cal.STAGES),
                         {cal.UNDECIDED})
        page = self.client.get(reverse('events:calendar'), {'status': 'requested', 'date': '2027-03-01'}, follow=True)
        shown = {chip.kind for chip in page.context['calendar_show'] if chip.ticked}
        self.assertEqual(shown & set(cal.STAGES), {cal.UNDECIDED})  # that list's stage alone
        self.assertIn('date=2027-03-01', page.request['QUERY_STRING'])
        chiefs = self.client.get(reverse('events:calendar'), {'status': 'needs-chief'}, follow=True)
        self.assertEqual(chiefs.context['events_note'], 'Need a chief')  # said on the Events chip, not hidden in its menu
        # A list that isn't a stage, or one that doesn't exist, opens the members' calendar as it starts
        for key in ('upcoming', 'nonsense'):
            self.assertRedirects(self.client.get(reverse('events:calendar'), {'status': key}), reverse('events:calendar'),
                                 fetch_redirect_response=False)
        self.assertEqual(set(cal.LIST_TICKS) - set(LISTS), set())
        # The side chosen in the menu is said on the chip too (last: choosing it is remembered for the next request)
        self.assertEqual(self.client.get(reverse('events:calendar'), {'projection': 'only'}).context['events_note'],
                         'Projection')

    def test_the_feed_asks_the_database_the_same_however_many_events(self):
        self.allow('view_events', 'list_mtgs', 'approve_event', 'view_hidden_event')

        def queries():
            with CaptureQueriesContext(connection) as asked:
                self.client.get(reverse('cal:api-everything'), {'show': ','.join(cal.KINDS) + ',' + cal.UNDECIDED})
            return len(asked)
        queries()  # the first also fills the permission cache
        before = queries()
        for name in ('Invented Recital', 'Invented Play'):
            self.show(name).occurrences.create(name='Load in', start=self.start - HOUR, end=self.start)
        self.assertEqual(queries(), before)

    def billed(self, name, paid=None, no_bill=False, multi=False):
        """A reviewed event with one bill (paid or not) or a multi-bill, or a *No bill needed* record."""
        event = self.show(name, state=State.REVIEWED, datetime_start=self.start - 20 * DAY,
                          datetime_end=self.start - 20 * DAY + HOUR, visibility='members')
        if no_bill:
            NoBillNeeded.objects.create(event=event, reason='lnl', decided_by=self.user)
        elif multi:
            MultiBilling.objects.create(date_billed=timezone.localdate(), amount=100, date_paid=paid).events.add(event)
        elif paid is not None:
            Billing.objects.create(event=event, amount=100, date_billed=timezone.localdate(), date_paid=paid or None)
        return event

    def test_the_bills_loaded_with_a_list_say_the_same_status(self):
        today = timezone.localdate()
        made = {'Paid': self.billed('One', paid=today), 'Awaiting payment': self.billed('Two', paid=False),
                'No bill needed': self.billed('Three', no_bill=True), 'To be billed': self.billed('Four'),
                'Paid ': self.billed('Five', paid=today, multi=True)}
        loaded = {event.pk: event for event in with_bills(BaseEvent.objects.filter(pk__in=[e.pk for e in made.values()]))}
        for words, event in made.items():
            with self.subTest(words):
                fresh = BaseEvent.objects.get(pk=event.pk)
                self.assertEqual((fresh.status, loaded[event.pk].status), (words.strip(), words.strip()))
        with self.assertNumQueries(0):
            [event.status for event in loaded.values()]

    def test_reviewed_events_cost_the_calendar_and_the_list_nothing_more(self):
        self.allow('view_events', 'approve_event', 'view_hidden_event')
        ask = {'start': (self.start - 30 * DAY).isoformat(), 'end': (self.start + DAY).isoformat()}

        def queries(address, **more):
            with CaptureQueriesContext(connection) as asked:
                self.assertEqual(self.client.get(address, dict(ask, **more)).status_code, 200)
            return len(asked)
        feed, listed = reverse('cal:api-everything'), reverse('events:list')
        queries(feed)  # the first of each also fills the permission cache
        queries(listed, status='all')
        self.billed('Reviewed first', paid=timezone.localdate())
        before = queries(feed), queries(listed, status='all')
        self.billed('Owed', paid=False)
        self.billed('Not billed')
        self.billed('Waived', no_bill=True)
        self.assertEqual((queries(feed), queries(listed, status='all')), before)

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

    def test_drawing_the_events_a_calendar_loaded_asks_nothing_more(self):
        """ Which are films and how many parts each shows come with the events. Only a group's name is asked for. """
        film = self.show('Movie night', kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        both = BaseEvent.objects.filter(pk__in=[film.pk, self.public.pk])
        found = entries.with_occurrences(both)
        with self.assertNumQueries(0):
            rows = {row['title']: row for row in cal._fields(found, public=True)}
        self.assertEqual((rows['Movie night'].get('projection'), rows['Gala'].get('projection'), rows['Gala']['parts']),
                         (True, None, 1))
        self.assertNotIn('parts', rows['Movie night'])
        both.update(group=EventGroup.objects.create(name='Spring Weekend'))
        found = entries.with_occurrences(both)
        with self.assertNumQueries(1):
            rows = {row['title']: row for row in cal._fields(found)}
        self.assertEqual(rows['Movie night']['groupName'], 'Spring Weekend')


class CalendarNotePageTests(EventViewTestCase):
    """Adding, changing and deleting calendar notes from the Calendar page."""

    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)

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
        self.assertEqual(len(self.client.get(url).context['formset'].forms), 1)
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


class CalledOffNeedsNoChiefTests(TestCase):
    def test_the_calendar_does_not_ask_for_one(self):
        for state, costs_billed, asks in ((State.CONFIRMED, False, True), (State.CANCELLED, False, False),
                                          (State.REVIEWED, True, False)):
            with self.subTest(state=state):
                event = Event2019Factory.create(state=state, costs_billed=costs_billed)
                event.parts_shown = 0
                drawn, = cal._fields([event], chiefs=True)
                self.assertEqual('needsChief' in drawn, asks)
