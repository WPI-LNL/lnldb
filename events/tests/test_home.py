"""
Home ("my work", events/home.py): each person sees only what they can act on. Also what an event is missing: which
events need a chief (``lists.needs_chief``), and the sentence and tab flags on the event page (events/progress.py).
"""
import importlib
from decimal import Decimal
from unittest import mock
from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import MembershipSettings, Officer
from projection.models import FilmShowing, Night, PITLevel
from data.models import HomeSection
from events import home, terms, jobs, workflow
from events.models import (BaseEvent, CCReport, Category, CrewAttendanceRecord, EventKind, Hours, Term, CrewSignup,
                           Position)
from events.states import State
from events.visibility import Visibility
from meetings.models import Meeting, MeetingAnnounce, MeetingType, TargetEmailList
from events.progress import next_step, tab_flags
from events.tests.generators import (crew_row, LeadFactory, Event2019Factory, OrgFactory, ServiceFactory,
                                     ServiceInstanceFactory, UserFactory)
from events.lists import needs_chief, LISTS
from .util import DAY, over, person


def _member(*perms):
    user = UserFactory.create(password='x', is_superuser=False)
    user.groups.add(Group.objects.get_or_create(name='Active')[0])
    for codename in perms:
        user.user_permissions.add(Permission.objects.filter(codename=codename).first())
    return type(user).objects.get(pk=user.pk)   # drop cached permissions


def _keys(user):
    return [s.key for s in home.build(user)]


def _section(user, key):
    return [s for s in home.build(user) if s.key == key][0]


def _only_term_around_now(test):
    """ The one teaching term, around today, so the term section shows on any date, not only while the seeded terms run. """
    Term.objects.all().delete()
    today = timezone.localdate()
    Term.objects.create(term='A', year=today.year, classes_start=today - timedelta(days=10),
                        classes_end=today + timedelta(days=10))
    terms.forget()
    test.addCleanup(terms.forget)


class HomeTests(TestCase):
    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()

    def test_new_member_sees_their_empty_next_events_term_and_whats_on(self):
        _only_term_around_now(self)
        user = _member()
        sections = {s.key: s for s in home.build(user)}
        self.assertEqual(set(sections), {'next', 'term', 'soon'})
        self.assertEqual(sections['next'].rows, [])
        self.assertTrue(sections['next'].empty)
        self.assertEqual([n for label, n, url in sections['term'].counts], [0, 0.0, 0])

    def test_client_sees_only_their_requests(self):
        client = UserFactory.create(password='x', is_superuser=False)
        self.assertEqual(_keys(client), ['requests'])
        # It opens their requests, and nothing there asks for a new event
        self.assertEqual(home.build(client)[0].more_label, 'My requests')

    def test_a_client_sees_what_they_asked_for_and_what_their_client_has(self):
        client, org = UserFactory.create(password='x', is_superuser=False), OrgFactory.create()
        org.associated_users.add(client)
        for name in ('Asked for', "Their client's"):
            event = Event2019Factory(event_name=name, contact=client if name == 'Asked for' else None)
            event.org.add(org, OrgFactory.create(user_in_charge=client))
        section = home.build(client)[0]
        self.assertCountEqual([event.event_name for event in section.rows], ['Asked for', "Their client's"])
        self.assertEqual(section.total, 2)

    def test_next_events_keeps_a_show_until_its_strike_is_over(self):
        user = _member()
        event = Event2019Factory(event_name='Struck later', state=State.HAPPENED, datetime_start=self.now - timedelta(hours=9),
                                 datetime_end=self.now - timedelta(hours=5))
        event.occurrences.create(name='Strike', start=self.now + timedelta(hours=1), end=self.now + timedelta(hours=3))
        LeadFactory(event=event, crew_chief=user)
        rows = _section(user, 'next').rows
        self.assertEqual([row['event'].event_name for row in rows], ['Struck later'])

    def test_next_events_shows_chief_and_crew_roles(self):
        user = _member()
        chiefed = Event2019Factory(event_name='Chiefed', approved=True)
        LeadFactory(event=chiefed, crew_chief=user)
        crewed = Event2019Factory(event_name='Crewed', approved=True,
                                  datetime_start=self.now + timedelta(days=2),
                                  datetime_end=self.now + timedelta(days=2, hours=3))
        Hours.objects.create(event=crewed, user=user)
        Event2019Factory(event_name='Canceled', approved=True, cancelled=True)
        rows = _section(user, 'next').rows
        self.assertEqual([(r['event'].event_name, r['role']) for r in rows], [('Chiefed', 'Crew chief'), ('Crewed', 'Crew')])

    def test_report_owed_until_written(self):
        user = _member()
        event = Event2019Factory(event_name='Done', state=State.HAPPENED,
                                 datetime_start=self.now - timedelta(days=2),
                                 datetime_end=self.now - timedelta(days=2) + timedelta(hours=3))
        LeadFactory(event=event, crew_chief=user)
        Hours.objects.create(event=event, user=user, hours=3)
        owed = _section(user, 'owed').rows
        self.assertEqual([(r['event'].event_name, bool(r['report']), r['hours']) for r in owed], [('Done', True, False)])
        CCReport.objects.create(event=event, crew_chief=user, report='Everything went to plan tonight.')
        self.assertNotIn('owed', _keys(user))

    def test_nothing_owed_once_it_is_reviewed(self):
        user = _member()
        event = Event2019Factory(state=State.REVIEWED, datetime_start=self.now - timedelta(days=200),
                                 datetime_end=self.now - timedelta(days=200) + timedelta(hours=3))
        LeadFactory(event=event, crew_chief=user)
        self.assertNotIn('owed', _keys(user))

    def test_approvers_see_waiting_events_soonest_first(self):
        user = _member('approve_event')
        Event2019Factory(event_name='Later', datetime_start=self.now + timedelta(days=9),
                                 datetime_end=self.now + timedelta(days=9, hours=2))
        Event2019Factory(event_name='Sooner', datetime_start=self.now + timedelta(days=1),
                                  datetime_end=self.now + timedelta(days=1, hours=2))
        Event2019Factory(event_name='Approved', approved=True)
        section = _section(user, 'approve')
        self.assertEqual([e.event_name for e in section.rows], ['Sooner', 'Later'])

    def test_crew_without_permissions_see_no_tallies(self):
        self.assertNotIn('money', _keys(_member()))

    def test_billing_reviewer_sees_their_tally(self):
        user = _member('review_event')
        Event2019Factory(approved=True, datetime_start=self.now - timedelta(days=3),
                         datetime_end=self.now - timedelta(days=3) + timedelta(hours=2))
        money = _section(user, 'money')
        self.assertEqual(money.counts[0][:2], ('Waiting for billing review', 1))

    def test_home_page_renders(self):
        user = _member('approve_event', 'can_chief_event', 'view_events', 'review_event')
        self.client.force_login(user)
        user.onboarded = True
        user.save()
        response = self.client.get('/db/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your next events')
        self.assertContains(response, 'Requests waiting for an answer')


class HomeSectionAdminTests(TestCase):
    """ The admin's Home sections (data.HomeSection) switch sections off, order them, and keep them to groups. """

    def setUp(self):
        # Terms are cached for the whole process, and another test's rollback can leave its own in the cache.
        terms.forget()

    def test_every_section_is_seeded(self):
        self.assertEqual(HomeSection.objects.count(), 11)  # the ten first ones and Radios, from data/reference.json

    def test_switched_off_section_is_not_built(self):
        HomeSection.objects.filter(key='term').update(active=False)
        self.assertNotIn('term', _keys(_member()))

    def test_section_kept_to_a_group(self):
        _only_term_around_now(self)
        officers = Group.objects.get_or_create(name='Officer')[0]
        HomeSection.objects.get(key='term').groups.add(officers)
        self.assertNotIn('term', _keys(_member()))
        officer = _member()
        officer.groups.add(officers)
        self.assertIn('term', _keys(officer))

    def test_groups_never_skip_the_permission(self):
        HomeSection.objects.get(key='approve').groups.add(Group.objects.get_or_create(name='Active')[0])
        self.assertNotIn('approve', _keys(_member()))

    def test_order_and_place(self):
        HomeSection.objects.filter(key='next').update(order=99)
        main = [s.key for s in home.build(_member('can_chief_event', 'view_events'))
                if s.place == 'main' and s.key in ('chief', 'next')]
        self.assertEqual(main, ['chief', 'next'])

    def test_admin_lists_open(self):
        self.client.force_login(UserFactory.create(password='x', is_superuser=True, is_staff=True))
        for url in ('/admin/data/homesection/', '/admin/data/homesection/?o=3', '/admin/data/quicklink/'):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_section_without_a_row_still_shows(self):
        _only_term_around_now(self)
        HomeSection.objects.filter(key='term').delete()
        self.assertIn('term', _keys(_member()))


class RoleSectionTests(TestCase):
    """ A section tied to officer positions is that role's: its holders and stand-ins get it, in the role block, and
    nobody else does (docs/plans/home-by-role.md). """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.vp = Officer.objects.create(title='Vice President')
        HomeSection.objects.get(key='approve').positions.add(self.vp)

    def _holding(self, position, *perms):
        user = _member(*perms)
        position.user = user
        position.save()
        return type(user).objects.get(pk=user.pk)

    def test_only_the_role_sees_it_in_the_role_block(self):
        self.assertNotIn('approve', _keys(_member('approve_event')))
        holder = self._holding(self.vp, 'approve_event')
        self.assertEqual([s.place for s in home.build(holder) if s.key == 'approve'], ['role'])

    def test_a_stand_in_sees_it_too(self):
        elect = Officer.objects.create(title='Vice President-Elect', stands_in_for=self.vp)
        self._holding(self.vp, 'approve_event')
        self.assertIn('approve', _keys(self._holding(elect, 'approve_event')))

    def test_the_role_still_needs_the_permission(self):
        self.assertNotIn('approve', _keys(self._holding(self.vp)))

    def test_untied_sections_stay_where_they_were(self):
        holder = self._holding(self.vp, 'approve_event', 'can_chief_event', 'view_events')
        self.assertEqual([s.place for s in home.build(holder) if s.key == 'chief'], ['main'])

    def test_home_draws_the_role_block_under_the_position_title(self):
        HomeSection.objects.get(key='money').positions.add(self.vp)
        holder = self._holding(self.vp, 'approve_event', 'review_event')
        holder.onboarded = True
        holder.save()
        self.client.force_login(holder)
        response = self.client.get('/db/')
        self.assertContains(response, '<p class="lnl-role-title" id="home-role-title-1">Vice President</p>', html=True)
        self.assertContains(response, 'Requests waiting for an answer')
        self.assertContains(response, 'Waiting for billing review')

    def test_the_migration_links_interim_and_elect_positions_by_title(self):
        covered = importlib.import_module('accounts.migrations.0016_production_rows').covered
        self.assertEqual([covered(t) for t in ('Interim Treasurer', 'Treasurer-Elect', 'Treasurer')],
                         ['Treasurer', 'Treasurer', None])


class MeetingTermAndCheckInSectionTests(TestCase):
    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()
        self.general = MeetingType.objects.get_or_create(name='General')[0]
        self.exec_board = MeetingType.objects.get_or_create(name='Exec')[0]
        MembershipSettings.objects.update_or_create(pk=1, defaults={'meeting_type': self.general})

    def test_next_meeting_defaults_to_the_kind_that_keeps_a_member_active(self):
        Meeting.objects.create(meeting_type=self.general, datetime=self.now + timedelta(days=3))
        Meeting.objects.create(meeting_type=self.exec_board, datetime=self.now + timedelta(days=2))
        Meeting.objects.create(meeting_type=self.general, datetime=self.now + timedelta(days=30))
        rows = _section(_member(), 'meeting').rows
        self.assertEqual([r['meeting'].meeting_type for r in rows], [self.general])
        for kind, shown in ((self.exec_board, [self.exec_board]), (None, [self.exec_board, self.general])):
            MembershipSettings.objects.update(meeting_type=kind)
            rows = _section(_member(), 'meeting').rows
            self.assertEqual([r['meeting'].meeting_type for r in rows], shown)

    def test_next_meeting_follows_the_kinds_you_attend(self):
        user = _member()
        past = Meeting.objects.create(meeting_type=self.exec_board, datetime=self.now - timedelta(days=7))
        past.attendance.add(user)
        Meeting.objects.create(meeting_type=self.general, datetime=self.now + timedelta(days=3))
        Meeting.objects.create(meeting_type=self.exec_board, datetime=self.now + timedelta(days=2))
        rows = _section(user, 'meeting').rows
        self.assertEqual([r['meeting'].meeting_type for r in rows], [self.exec_board])

    def test_no_meeting_section_without_a_meeting(self):
        self.assertNotIn('meeting', _keys(_member()))

    def test_no_term_section_when_no_term_covers_today(self):
        Term.objects.all().delete()
        terms.forget()
        self.addCleanup(terms.forget)
        self.assertNotIn('term', _keys(_member()))

    def test_this_term_counts_events_hours_and_general_meetings(self):
        _only_term_around_now(self)
        user = _member()
        event = Event2019Factory(approved=True, datetime_start=self.now - timedelta(hours=5),
                                 datetime_end=self.now - timedelta(hours=2))
        Hours.objects.create(event=event, user=user, hours=2.5)
        meeting = Meeting.objects.create(meeting_type=self.general, datetime=self.now - timedelta(hours=1))
        meeting.attendance.add(user)
        term = _section(user, 'term')
        self.assertEqual([n for label, n, url in term.counts], [1, 2.5, 1])
        with self.assertNumQueries(3):  # their events and hours, which kind of meeting counts, and their meetings
            home._this_term(user, self.now)

    def test_check_in_bar_while_an_event_is_on(self):
        user = _member()
        self.assertNotIn('checkin', _keys(user))
        event = Event2019Factory(approved=True, datetime_start=self.now - timedelta(hours=1),
                                 datetime_end=self.now + timedelta(hours=2))
        LeadFactory(event=event, crew_chief=_member())
        bar = _section(user, 'checkin')
        self.assertEqual(bar.place, 'banner')
        self.assertEqual(bar.rows[0]['events'], [event])

    def test_check_out_once_checked_in(self):
        user = _member()
        event = Event2019Factory(approved=True)
        CrewAttendanceRecord.objects.create(user=user, event=event)
        bar = _section(user, 'checkin')
        self.assertEqual(bar.rows[0], {'checked_in': event})

    def test_home_page_draws_them(self):
        _only_term_around_now(self)
        user = _member()
        user.onboarded = True
        user.save()
        CrewAttendanceRecord.objects.create(user=user, event=Event2019Factory(event_name='Gig', approved=True))
        Meeting.objects.create(meeting_type=self.general, datetime=self.now + timedelta(days=3))
        self.client.force_login(user)
        response = self.client.get('/db/')
        self.assertContains(response, 'Check out')
        self.assertContains(response, 'General meeting')
        self.assertContains(response, 'This term')


class PresidentAndVPSectionTests(TestCase):
    """ Phase 2 of docs/plans/home-by-role.md: the VP's missing a chief this week and crew wanted, the President's card
    access. Untied in a fresh database, so each shows to whoever has its page's permission. Also the Repeater Manager's
    radios, kept to that group, and the question about the repeater guidelines (docs/plans/radios.md). """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()
        self.vp = _member('view_events', 'can_chief_event')

    def _event(self, name, days, **fields):
        event = Event2019Factory(event_name=name, state=State.CONFIRMED, datetime_start=self.now + timedelta(days=days),
                                 datetime_end=self.now + timedelta(days=days, hours=3), **fields)
        ServiceInstanceFactory(event=event)
        return event

    def test_missing_a_chief_this_week_is_event_productions(self):
        self._event('Soon', 2)
        self._event('Later', 10)
        self._event('Film night', 2, kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        quad = self._event('Movie on the quad', 3)
        projector = ServiceFactory(category=Category.objects.create(name='Projection', is_projection=True))
        ServiceInstanceFactory(event=quad, service=projector)
        section = _section(self.vp, 'chief-week')
        self.assertEqual([e.event_name for e in section.rows], ['Soon', 'Movie on the quad'])
        self.assertTrue(section.rows[0].gaps)
        self.assertIn('Later', [e.event_name for e in _section(self.vp, 'chief').rows])

    def test_a_chief_gap_says_whether_it_is_posted_to_whoever_may_post_it(self):
        self._event('Soon', 2)
        row, = _section(self.vp, 'chief-week').rows
        self.assertEqual((len(row.posting.to_post), row.posting.may_post), (1, False))
        poster = _member('view_events', 'can_chief_event', 'assign_positions')
        row, = _section(poster, 'chief-week').rows
        self.assertTrue(row.posting.may_post)
        from events.interest import missing_chief
        missing_chief(row, row.posting.to_post[0])
        row, = _section(poster, 'chief-week').rows
        self.assertEqual((row.posting.to_post, row.posting.posted), ([], 1))

    def test_crew_wanted_lists_wanted_rows_not_missing_chiefs(self):
        wanted = self._event('Wanted', 4)
        crew_row(event=wanted, departments=[Category.objects.create(name='Sound')])
        self._event('Only a chief missing', 4)
        self._event('Film wanted', 4, kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        section = _section(self.vp, 'crew')
        self.assertEqual([row['event'].event_name for row in section.rows], ['Wanted'])
        self.assertEqual(section.rows[0]['asked'], 0)

    def test_radios_show_only_to_the_repeater_manager(self):
        """The Radios tally is the Repeater Manager's, in their own block at the top (data/reference.json)."""
        from accounts.models import Radio, RadioMove
        from accounts import radios
        someone = _member('edit_mdc', 'use_radio')
        type(someone).objects.filter(pk=someone.pk).update(repeater_agreement='agreed')
        someone = type(someone).objects.get(pk=someone.pk)
        self.assertNotIn('radios', _keys(someone))
        someone.groups.add(Group.objects.get(name='Repeater Manager'))
        out = Radio.objects.create(name='Spare 1', mdc='0101', checkout=True)
        Radio.objects.create(name='Spare 2', mdc='0102', checkout=True)
        Radio.objects.create(name='Shop', mdc='01010')  # shares Spare 1's ID
        radios.move(out, RadioMove.OUT, someone, [])  # Spare 2 not ticked, so missing
        section = _section(type(someone).objects.get(pk=someone.pk), 'radios')
        self.assertEqual((section.place, section.block), ('role', 'Repeater Manager'))  # its own block at the top
        type(someone).objects.filter(pk=someone.pk).update(onboarded=True)
        self.client.force_login(someone)
        self.assertContains(self.client.get(reverse('home')),
                            '<p class="lnl-role-title" id="home-role-title-1">Repeater Manager</p>', html=True)
        self.assertEqual([(label, n) for label, n, url in section.counts][:4],
                         [("Members' radios to approve", 0), ('Out of the charger', 1), ('Missing from the charger', 1),
                          ('Radio IDs two share', 1)])

    def test_home_asks_about_the_repeater_guidelines_until_answered(self):
        """R17: a member still Not asked is prompted at every visit; Not now or agreeing ends it."""
        someone = _member()
        type(someone).objects.filter(pk=someone.pk).update(onboarded=True)
        self.client.force_login(someone)
        self.assertTrue(self.client.get(reverse('home')).context['ask_repeater'])
        self.assertTrue(self.client.get(reverse('home')).context['ask_repeater'])  # again, next visit
        self.assertRedirects(self.client.post(reverse('accounts:radio-agreement'), {'answer': 'not-now'}),
                             reverse('home'))
        self.assertFalse(self.client.get(reverse('home')).context['ask_repeater'])

    def test_card_access_counts_only_what_each_may_do(self):
        self.assertNotIn('access', _keys(_member()))
        counts = _section(_member('change_access'), 'access').counts
        self.assertEqual([label for label, n, url in counts], ['Access to send to the SAO'])
        counts = _section(_member('change_access', 'approve_tempidrequest'), 'access').counts
        self.assertEqual([label for label, n, url in counts], ['Access to send to the SAO', 'Temp IDs to approve'])

    def test_home_page_draws_them(self):
        soon = self._event('Soon', 2)
        crew_row(event=soon, departments=[Category.objects.create(name='Sound')])
        user = _member('view_events', 'can_chief_event', 'change_access')
        user.onboarded = True
        user.save()
        self.client.force_login(user)
        response = self.client.get('/db/')
        for text in ('Missing a chief this week', 'Crew wanted', 'Access to send to the SAO'):
            self.assertContains(response, text)
        self.assertContains(response, 'Nobody asked yet')
        self.assertContains(response, ' · ' + '; '.join(_section(user, 'chief-week').rows[0].gaps))


class TreasurerSectionTests(TestCase):
    """ Phase 3 of docs/plans/home-by-role.md: the Treasurer's no payer yet, unpaid bills and this fiscal year.
    Untied in a fresh database, so each shows to whoever has its page's permission. The money comes from finance's
    own calculators, tested there; here they are stubbed to check what Home does with them. """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()

    def test_no_payer_yet_is_the_weekly_emails_rule(self):
        for name, days in (('No payer', 5), ('Too far', 30)):
            Event2019Factory(event_name=name, state=State.CONFIRMED, datetime_start=self.now + timedelta(days=days),
                             datetime_end=self.now + timedelta(days=days, hours=2))
        section = _section(_member('view_events'), 'payers')
        self.assertEqual([e.event_name for e in section.rows], ['No payer'])
        self.assertNotIn('payers', _keys(_member()))

    def test_unpaid_bills_and_the_year_need_the_books(self):
        self.assertFalse({'unpaid', 'year'} & set(_keys(_member())))

    def test_the_queue_count_asks_what_the_queue_asks(self):
        self.assertNotIn('money', _keys(_member('edit_subledger')))
        section = _section(_member('view_subledger', 'edit_subledger'), 'money')
        self.assertEqual([label for label, n, url in section.counts], ['Workday lines to settle'])

    def test_unpaid_bills_count_all_and_list_the_five_owed_longest(self):
        event = Event2019Factory(event_name='Owed')
        rows = [{'event': event, 'client': 'Example Club', 'owed': Decimal('10.00'), 'days_owed': 90 - n}
                for n in range(7)]
        with mock.patch('finance.calculators.billing_receivables', return_value=rows):
            section = _section(_member('view_subledger'), 'unpaid')
        self.assertEqual((section.total, len(section.rows), section.note), (7, 5, '$70.00 owed, longest first'))

    def test_the_year_adds_up_billed_received_and_owed(self):
        totals = {'billed': Decimal('170'), 'owed': Decimal('90'), 'unpaid': 2, 'oldest': 0}
        with mock.patch('finance.calculators.billing_totals', return_value=totals), \
                mock.patch('finance.calculators.billing_receivables', return_value=[]):
            section = _section(_member('view_subledger'), 'year')
        self.assertEqual([(label, n) for label, n, url in section.counts],
                         [('Billed', Decimal('170')), ('Received against bills', Decimal('80')),
                          ('Still owed', Decimal('90'))])

    def test_home_page_draws_them(self):
        event = Event2019Factory(event_name='Owed show')
        rows = [{'event': event, 'client': 'Example Club', 'owed': Decimal('25.00'), 'days_owed': 40}]
        user = _member('view_subledger')
        user.onboarded = True
        user.save()
        self.client.force_login(user)
        with mock.patch('finance.calculators.billing_receivables', return_value=rows), \
                mock.patch('finance.calculators.billing_totals',
                           return_value={'billed': Decimal('25'), 'owed': Decimal('0')}):
            response = self.client.get('/db/')
        for text in ('Unpaid bills', 'Owed show', 'owed 40 days', '$25.00', 'This fiscal year', 'Still owed'):
            self.assertContains(response, text)


class HeadProjectionistSectionTests(TestCase):
    """ Phase 4 of docs/plans/home-by-role.md: the Head Projectionist's films needing details, projectionists needed,
    film nights this week and films not advertised yet. Untied in a fresh database, so each shows to whoever has its
    page's permission. """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()
        self.film = EventKind.for_purpose(EventKind.Purpose.FILM)
        self.hp = _member('view_filmshowing', 'add_bulk_events', 'view_events')

    def _event(self, name, days, film=True, **fields):
        fields.setdefault('state', State.CONFIRMED)
        event = Event2019Factory(event_name=name, datetime_start=self.now + timedelta(days=days),
                                 datetime_end=self.now + timedelta(days=days, hours=3),
                                 **dict(fields, kind=self.film) if film else fields)
        ServiceInstanceFactory(event=event)
        return event

    def _showing(self, title, days, **fields):
        showing = FilmShowing.objects.create(title=title, **fields)
        Night.objects.create(film_showing=showing, event=self._event(title + ' night', days))
        return showing

    def test_films_needing_details(self):
        self._showing('Bare', 5)
        self._showing('Finished', 6, poster='films/example.jpg', year=1999, runtime=120, rating='PG')
        self._showing('Members only', 7, advertised=False)
        self._event('Film TBD #1', 8)
        rows = _section(self.hp, 'film-details').rows
        self.assertEqual([(row['title'], row['missing']) for row in rows],
                         [('Bare', ['poster', 'release year', 'runtime', 'rating']), ('A film to choose', ['title'])])

    def test_a_film_on_a_hidden_night_is_not_named(self):
        hidden = self._showing('Secret screening', 5)
        BaseEvent.objects.filter(night__film_showing=hidden).update(visibility=Visibility.OFFICERS)
        self.assertEqual(_section(self.hp, 'film-details').rows, [])
        self.assertEqual([row['title'] for row in _section(_member('view_filmshowing', 'view_hidden_event'),
                                                           'film-details').rows], ['Secret screening'])

    def test_placeholders_only_for_those_who_fill_them_in(self):
        self._event('Film TBD #1', 8)
        self.assertEqual(_section(_member('view_filmshowing'), 'film-details').rows, [])

    def test_not_advertised_needs_a_public_night(self):
        self._showing('Forgot to advertise', 5, advertised=False)
        members = self._showing('Club screening', 6, advertised=False)
        members.nights.update(event=self._event('Club screening night', 6, visibility=Visibility.MEMBERS))
        rows = _section(self.hp, 'unadvertised').rows
        self.assertEqual([row['title'] for row in rows], ['Forgot to advertise'])

    def test_projectionists_needed_are_films_in_three_weeks(self):
        wanted = self._event('Film with a gap', 5)
        crew_row(event=wanted, departments=[Category.objects.create(name='Projection')])
        self._event('Event, not a film', 5, film=False)
        self._event('Film too far', 30)
        rows = _section(self.hp, 'projectionists').rows
        self.assertEqual([row['event'].event_name for row in rows], ['Film with a gap'])
        self.assertIn('no crew chief', rows[0]['jobs'])
        self.assertEqual(len(rows[0]['jobs']), 2)

    def test_film_nights_this_week(self):
        self._event('Film soon', 3)
        self._event('Film later', 10)
        self._event('Event soon', 3, film=False)
        self.assertEqual([e.event_name for e in _section(self.hp, 'film-week').rows], ['Film soon'])

    def test_home_page_draws_them(self):
        self._showing('Bare', 5)
        self._showing('Forgot to advertise', 5, advertised=False)
        self.hp.onboarded = True
        self.hp.save()
        self.client.force_login(self.hp)
        response = self.client.get('/db/')
        for text in ('Films needing details', 'No poster, release year, runtime, rating', 'Advertise is off',
                     'Not on the films page yet', 'Projectionists needed in the next three weeks',
                     'Film nights this week', 'lnl-row-projection'):
            self.assertContains(response, text)


class SecretarySectionTests(TestCase):
    """ Phase 5 of docs/plans/home-by-role.md: the Secretary's meeting notices to write, attendance to record, minutes
    to write and active status changes. Untied in a fresh database, so each shows to whoever has its page's
    permission. """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.now = timezone.now()
        self.general = MeetingType.objects.create(name='Example general', notice_hours=24)
        self.informal = MeetingType.objects.create(name='Example informal', notice_hours=None)
        self.secretary = _member('send_mtg_notice', 'edit_mtg', 'change_membership')

    def _meeting(self, days, kind=None, **fields):
        return Meeting.objects.create(meeting_type=kind or self.general, datetime=self.now + timedelta(days=days),
                                      **fields)

    def test_notices_to_write_are_this_weeks_meetings_with_none(self):
        due = self._meeting(3)
        noticed = self._meeting(4)
        MeetingAnnounce.objects.create(meeting=noticed, subject='Example', message='x', email_to=TargetEmailList
                                       .objects.create(name='Example list', email='list@example.org'))
        self._meeting(3, self.informal)
        self._meeting(10)
        self.assertEqual(_section(self.secretary, 'notices').rows, [due])
        # A type that needs longer notice is listed as early as its reminder goes
        MeetingType.objects.filter(pk=self.general.pk).update(notice_hours=240)
        self.assertEqual(len(_section(self.secretary, 'notices').rows), 2)

    def test_attendance_and_minutes_from_the_last_30_days(self):
        bare = self._meeting(-2)
        done = self._meeting(-3, minutes='Minutes taken.')
        done.attendance.add(self.secretary)
        self._meeting(-40)
        self._meeting(-2, self.informal)
        self.assertEqual(_section(self.secretary, 'attendance').rows, [bare])
        self.assertEqual(_section(self.secretary, 'minutes').rows, [bare])

    def test_each_needs_its_pages_permission(self):
        self.assertFalse({'notices', 'attendance', 'minutes', 'membership'} & set(_keys(_member())))

    def test_active_status_counts_come_from_the_dashboard(self):
        counts = _section(self.secretary, 'membership').counts
        self.assertNotIn('Waiting on PIT1', [label for label, n, url in counts])  # no PIT is asked for
        MembershipSettings.objects.update_or_create(pk=1, defaults={
            'activation_level': PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=0)})
        counts = _section(self.secretary, 'membership').counts
        self.assertEqual([label for label, n, url in counts],
                         ['To activate', 'Waiting on PIT1', 'Missing a required category', 'To deactivate',
                          'To associate', 'On Away'])
        self.assertEqual({url for label, n, url in counts}, {reverse('accounts:secretary_dashboard')})

    def test_home_page_draws_them(self):
        self._meeting(3)
        self._meeting(-2)
        self.secretary.onboarded = True
        self.secretary.save()
        self.client.force_login(self.secretary)
        response = self.client.get('/db/')
        for text in ('Meeting notices to write', 'Write notice', 'Take attendance', 'Add minutes',
                     'Active status changes', 'To deactivate'):
            self.assertContains(response, text)


class OtherOfficerSectionTests(TestCase):
    """ Phase 7 of docs/plans/home-by-role.md: the Advisor's temp IDs to put in, the Technical Director's trainings
    expiring, and the Webmaster's scheduled jobs and members missing details. Untied in a fresh database, so each
    shows to whoever has its page's permission. """

    def setUp(self):
        terms.forget()  # see HomeSectionAdminTests.setUp
        self.today = timezone.localdate()

    def test_temp_ids_to_put_in_are_approved_ones_without_a_physical_card(self):
        from access.models import TempIDRequest
        advisor = _member('put_in_tempidrequest')
        made = dict(person=advisor, asked_by=advisor, starts=self.today, ends=self.today + timedelta(days=5),
                    status=TempIDRequest.APPROVED)
        waiting = TempIDRequest.objects.create(**made)
        TempIDRequest.objects.create(physical=True, **made)
        TempIDRequest.objects.create(**dict(made, status=TempIDRequest.ASKED))
        self.assertEqual([row['url'] for row in _section(advisor, 'put-in').rows], [waiting.get_absolute_url()])
        self.assertNotIn('put-in', _keys(_member()))

    def test_trainings_expiring_use_the_record_that_counts(self):
        from members.models import Trainee, Training, TrainingType
        td = _member('view_training')
        kind = TrainingType.objects.create(name='Example rigging', description='x')

        def record(person, expires):
            session = Training.objects.create(training_type=kind, date=self.today - timedelta(days=300),
                                              recorded_by=td, expiration_date=expires)
            return Trainee.objects.create(training=session, person=person, expiration_date=expires)
        soon = record(_member(), self.today + timedelta(days=10))
        renewed = _member()
        record(renewed, self.today + timedelta(days=10))
        record(renewed, self.today + timedelta(days=400))
        record(_member(), self.today - timedelta(days=1))
        record(_member(), self.today + timedelta(days=60))
        self.assertEqual([row['title'] for row in _section(td, 'trainings').rows], [str(soon.person)])

    def test_scheduled_jobs_say_when_they_stopped_and_what_failed(self):
        from data.models import JobRun
        webmaster = _member('view_jobrun')
        self.assertEqual([row['title'] for row in _section(webmaster, 'jobs').rows],
                         ['The scheduled jobs have stopped'])
        JobRun.objects.create(name='run_scheduled_jobs', started=timezone.now())
        JobRun.objects.create(name='send-surveys', failed=True, finished=timezone.now(), message='Mail down\nmore')
        rows = _section(webmaster, 'jobs').rows
        self.assertEqual([(row['title'], row['meta']) for row in rows], [('send-surveys failed', 'Mail down')])
        self.assertNotIn('jobs', _keys(_member()))

    def test_members_missing_details_say_what_is_missing(self):
        webmaster = _member('view_member')
        webmaster.first_name, webmaster.last_name, webmaster.student_id = 'Wes', 'Example', 123456789
        webmaster.save()
        missing = _member()
        missing.first_name, missing.last_name, missing.student_id, missing.email = 'Mo', 'Sample', None, ''
        missing.save()
        rows = _section(webmaster, 'member-details').rows
        self.assertEqual([(row['title'], row['meta']) for row in rows], [(str(missing), 'No WPI ID, email')])

    def test_home_page_draws_them(self):
        officer = _member('put_in_tempidrequest', 'view_training', 'view_jobrun', 'view_member')
        officer.onboarded = True
        officer.save()
        self.client.force_login(officer)
        response = self.client.get('/db/')
        for text in ('Temp IDs to put in', 'Trainings expiring in the next month', 'Scheduled jobs',
                     'The scheduled jobs have stopped', 'Members missing details', 'No WPI ID'):
            self.assertContains(response, text)



class HiddenEventTests(TestCase):
    """ Home shows hidden and test events only to those the event lists would show them to. """

    def setUp(self):
        self.now = timezone.now()
        self.user = _member('approve_event', 'can_chief_event', 'view_events', 'review_event')

    def _three(self, **fields):
        """ A plain, a hidden and a test event, each with one service and no chief. """
        for name, flags in (('Plain', {}), ('Hidden', {'sensitive': True}), ('Testing', {'test_event': True})):
            event = Event2019Factory(event_name=name, **dict(fields, **flags))
            ServiceInstanceFactory(event=event)

    def _allow(self):
        for codename in ('view_hidden_event', 'view_test_event'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.user = type(self.user).objects.get(pk=self.user.pk)

    def test_needs_a_chief_and_waiting_for_approval(self):
        for state in (State.CONFIRMED, State.REQUESTED):
            self._three(state=state, datetime_start=self.now + timedelta(days=2),
                        datetime_end=self.now + timedelta(days=2, hours=3))
        for key in ('chief', 'approve'):
            with self.subTest(section=key):
                section = _section(self.user, key)
                self.assertEqual([e.event_name for e in section.rows], ['Plain'])
                self.assertEqual(section.total, 1)
        self._allow()
        for key in ('chief', 'approve'):
            with self.subTest(section=key, allowed=True):
                self.assertEqual(_section(self.user, key).total, 3)

    def test_happening_soon_holds_what_is_on_now_and_only_what_they_may_see(self):
        self._three(approved=True, datetime_start=self.now + timedelta(hours=2),
                    datetime_end=self.now + timedelta(hours=4))
        self.assertEqual([e.event_name for e in _section(self.user, 'soon').rows], ['Plain'])
        # One that began before today and ends after these days is on now
        week = Event2019Factory(event_name='Festival', state=State.CONFIRMED, datetime_start=self.now - timedelta(days=5),
                                datetime_end=self.now + timedelta(days=9))
        self.assertIn(week, _section(self.user, 'soon').rows)
        week.delete()
        self._allow()
        self.assertEqual(len(_section(self.user, 'soon').rows), 3)

    def test_waiting_for_billing_review(self):
        self._three(approved=True, datetime_start=self.now - timedelta(days=3),
                    datetime_end=self.now - timedelta(days=3) + timedelta(hours=2))
        self.assertEqual(_section(self.user, 'money').counts[0][:2], ('Waiting for billing review', 1))
        self._allow()
        self.assertEqual(_section(self.user, 'money').counts[0][:2], ('Waiting for billing review', 3))


class NeedsChiefTests(TestCase):
    """ An event wants a chief in every department it books, and nobody still wanted in a chief's row. """

    def setUp(self):
        self.now = timezone.now()
        self.event = Event2019Factory(event_name='Half staffed', state=State.CONFIRMED,
                                      datetime_start=self.now + timedelta(days=3),
                                      datetime_end=self.now + timedelta(days=3, hours=3))
        ServiceInstanceFactory(event=self.event)
        ServiceInstanceFactory(event=self.event)     # a second category

    def _position(self, person=None):
        return crew_row(event=self.event, tier='chief', person=person)

    def test_chiefs_are_counted_once_each_whatever_the_services(self):
        self._position(_member())
        self._position()
        self.assertIn(self.event.pk, needs_chief(BaseEvent.objects.all()).values_list('pk', flat=True))
        self.assertEqual(needs_chief(BaseEvent.objects.all()).get(pk=self.event.pk).num_ccs, 1)
        user = _member('can_chief_event', 'view_events')
        self.assertEqual([e.event_name for e in _section(user, 'chief').rows], ['Half staffed'])

    def booked(self):
        from events.crew import booked
        return list(booked(self.event))

    def test_fully_staffed_drops_off(self):
        LeadFactory(event=self.event, crew_chief=_member(), departments=self.booked()[:1])
        self.assertIn(self.event.pk, needs_chief(BaseEvent.objects.all()).values_list('pk', flat=True))
        LeadFactory(event=self.event, crew_chief=_member(), departments=self.booked()[1:])
        self.assertNotIn(self.event.pk, needs_chief(BaseEvent.objects.all()).values_list('pk', flat=True))

    def test_the_event_page_says_how_many_chiefs_are_missing(self):
        self._position()
        second = self._position()
        tone, sentence = next_step(self.event, self.now)
        self.assertEqual(tone, 'attention')
        self.assertIn('Needs a CC: no crew chief; 2 crew chiefs still wanted.', sentence)
        second.person = _member()
        second.save()
        for category in self.booked():
            second.areas.create(category=category)
        self.assertIn('Needs a CC: a crew chief still wanted.', next_step(self.event, self.now)[1])
        self.event.positions.filter(person=None).delete()
        self.assertEqual(next_step(self.event, self.now)[0], 'waiting')

    def test_the_tabs_say_what_is_missing_when_it_is_missing(self):
        self.assertEqual(tab_flags(self.event, self.now), {'crew': 'chief needed'})
        LeadFactory(event=self.event, crew_chief=_member(), departments=self.booked()[:1])
        LeadFactory(event=self.event, crew_chief=_member(), departments=self.booked()[1:])
        self.assertEqual(tab_flags(self.event, self.now), {})
        after = self.now + timedelta(days=5)
        self.assertEqual(tab_flags(self.event, after), {'reports': '2 due'})
        self.event.state = State.REVIEWED
        self.assertEqual(tab_flags(self.event, after), {})

    def test_an_event_nobody_is_working_on_has_nothing_missing(self):
        for state in (State.REQUESTED, State.ACCEPTED, State.CANCELLED, State.CLOSED):
            event = BaseEvent.objects.get(pk=self.event.pk)
            event.state = state
            self.assertEqual(tab_flags(event, self.now), {}, state)

    def test_the_event_page_shows_it_on_the_tab(self):
        self.client.force_login(_member('view_events'))
        response = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(response, '<span class="lnl-tag lnl-tag-warn">chief needed</span>', html=True)
        self.assertContains(response, 'lnl-next-step lnl-status-attention')


class HoursOwedOnHomeTests(TestCase):
    def test_only_for_a_kind_that_needs_crew_and_never_a_test(self):
        chief = person()
        no_crew = EventKind.objects.create(name='Loan', needs_crew=False, needs_cc_report=False)
        events = [over(event_name='Gala'), over(event_name='Loan', kind=no_crew),
                  over(event_name='Trial', kind=EventKind.for_purpose(EventKind.Purpose.TEST))]
        for event in events:
            crew_row(tier='chief', person=chief, event=event)
        rows = home._owed_after_events(chief, timezone.now())
        self.assertEqual([row['event'].event_name for row in rows if row['hours']], ['Gala'])

    def test_the_job_and_home_ask_for_the_same_events(self):
        chief, test = person(), EventKind.for_purpose(EventKind.Purpose.TEST)
        EventKind.objects.filter(pk=test.pk).update(needs_crew=True, needs_cc_report=True)
        test.refresh_from_db()
        gala, _, _ = events = [over(), over(kind=test), over(state=State.REVIEWED, costs_billed=True)]
        for event in events:
            crew_row(tier='chief', person=chief, event=event)
        Hours.objects.create(event=gala, user=person(), hours=0)  # a row with no hours in it isn't hours
        self.assertEqual({owed.event for owed in jobs._owed(timezone.localdate() - 7 * DAY)}, {gala})
        rows = home._owed_after_events(chief, timezone.now())
        self.assertEqual([row['event'] for row in rows if row['hours']], [gala])


class StrikeStillOnTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.event = Event2019Factory.create(state=State.CONFIRMED, datetime_start=now - DAY / 8,
                                             datetime_end=now - DAY / 72)
        self.part = self.event.occurrences.create(name='Strike', start=now - DAY / 72, end=now + DAY / 12)
        crew_row(event=self.event, person=person(), tier=Position.CHIEF)

    def in_lists(self):
        return {name for name in ('upcoming', 'pending-review') if self.event in LISTS[name].events()}

    def test_it_is_not_over(self):
        self.assertEqual(self.in_lists(), {'upcoming'})
        self.assertTrue(next_step(self.event)[1].startswith('Confirmed. On now.'))
        self.assertNotIn('reports', tab_flags(self.event))
        self.assertIn("This event isn't over yet: its last occurrence is still to come or still going.",
                      [caution.text for caution in workflow.warnings_for(self.event, State.REVIEWED)])

    def test_it_is_once_the_strike_ends(self):
        self.part.end = timezone.now() - DAY / 100
        self.part.save()
        self.assertEqual(self.in_lists(), {'pending-review'})
        self.assertIn('Needs billing review.', next_step(self.event)[1])
        self.assertEqual(tab_flags(self.event), {'reports': '1 due'})


class StagehandsHomeTests(TestCase):
    def test_what_they_signed_up_for_is_on_it(self):
        user, now = person(), timezone.now()
        event = Event2019Factory.create(state=State.CONFIRMED, datetime_start=now + DAY, datetime_end=now + 2 * DAY)
        off = Event2019Factory.create(state=State.CANCELLED, datetime_start=now + DAY, datetime_end=now + 2 * DAY)
        for one in (event, off):
            CrewSignup.objects.create(event=one, person=user)
        rows, total = home._my_next_events(user, now)
        self.assertEqual([(row['event'], row['role']) for row in rows], [(event, 'Stagehand')])
        self.assertEqual(total, 1)
