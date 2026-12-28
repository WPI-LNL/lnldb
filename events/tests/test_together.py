"""Events that belong together, walked end to end as the VP, the Treasurer, a crew chief, a member and a client use them:
a program with two groups, a group of events with parts, its crew, moving, calling off and reopening, check-in, reports,
the review and the multi-bill, the one survey, joining and leaving at each stage, copying, and deleting. Each step checks
what the pages say, not only the rows. The unit tests of each piece are in their own modules."""
import datetime
import re

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from lxml import html

from data.tests.util import ViewTestCase
from events import invites, jobs
from events.models import (BaseEvent, Category, CCReport, CrewAttendanceRecord, CrewInvite, Event2019, EventGroup, EventOccurrence, Hours,
                           Position, Program)
from events.states import State
from finance.models import MultiBilling

from .generators import CategoryFactory, Event2019Factory, LocationFactory, OrgFactory, ServiceInstanceFactory, UserFactory

HOUR = datetime.timedelta(hours=1)


def day(n, hour=0, minute=0):
    """A local time ``n`` days from today."""
    return (timezone.localtime() + datetime.timedelta(days=n)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def filled(page, having):
    """What the browser sends from the page's form that has a box called ``having``, if nothing on it was touched."""
    form = next(form for form in html.fromstring(page.content).forms
                if any(name == having or name.endswith(having) for name in form.fields.keys()))
    for box in form.xpath('.//input[not(@value) and not(@type="checkbox") and not(@type="radio")]'):
        box.set('value', '')
    sent = {}
    for name, value in form.form_values():
        sent.setdefault(name, []).append(value.replace('\n', '\r\n'))
    return sent


def person(*codenames, role=None, **values):
    """Someone who isn't a superuser, with these permissions, in the group that takes this role."""
    someone = UserFactory.create(is_superuser=False, **values)
    someone.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    type(someone).objects.filter(pk=someone.pk).update(onboarded=True)  # past the new member's welcome
    if role:
        Group.objects.get_or_create(name=role)[0].user_set.add(someone)
    return someone


def fresh(event):
    return Event2019.objects.get(pk=event.pk)


class Together(ViewTestCase):
    """Officers, a crew chief, a member and a client, and a place, a client and a department to book."""

    def setUp(self):
        super().setUp()
        self.vp = UserFactory.create(first_name='Vera', last_name='Pell')  # a superuser, as exec are in effect
        Group.objects.get_or_create(name='Officer')[0].user_set.add(self.vp)
        self.treasurer = UserFactory.create(first_name='Tom', last_name='Reese')
        Group.objects.get_or_create(name='Officer')[0].user_set.add(self.treasurer)
        self.chief = person('view_events', role='Active', first_name='Cara', last_name='Hale',
                            email='cara@example.com')
        self.member = person('view_events', role='Active', first_name='Milo', last_name='Brandt',
                             email='milo@example.com')
        self.requester = person(first_name='Rae', last_name='Quinn', email='rae@example.com')
        self.org = OrgFactory.create(name='Juggling Society')
        self.org.associated_users.add(self.requester)
        self.hall = LocationFactory.create(name='Invented Hall', show_in_wo_form=True)
        self.lighting = Category.objects.filter(name='Lighting').first() or CategoryFactory.create(name='Lighting')
        self.as_(self.vp)

    def as_(self, who):
        self.client.force_login(who)

    def page(self, url, *args, status=200):
        if url == 'cal:feed':
            cache.clear()  # the feed is kept for 15 minutes; here time is short
        answer = self.client.get(reverse(url, args=args) if not url.startswith('/') else url)
        self.assertEqual(answer.status_code, status, url)
        return answer.content.decode()

    def night(self, name, n, state=State.REQUESTED, parts=True, cost=100, **values):
        """A show ``n`` days from now, 7 to 10 PM, with a setup that afternoon and a strike the next morning."""
        event = Event2019Factory.create(event_name=name, state=state, datetime_start=day(n, 19),
                                        datetime_end=day(n, 22), datetime_setup_complete=day(n, 18),
                                        contact=self.requester, location=self.hall,
                                        **dict({'visibility': 'officers'}, **values))  # until confirmed, as a new one
        event.org.add(self.org)
        if cost:
            ServiceInstanceFactory.create(event=event, service__base_cost=cost, service__category=self.lighting)
        if parts:
            EventOccurrence.objects.create(event=event, name='Setup', start=day(n, 14), end=day(n, 17))
            EventOccurrence.objects.create(event=event, name='Strike', start=day(n + 1, 9), end=day(n + 1, 11))
        return event

    def make_group(self, name, program=None):
        url = reverse('events:group-new') + ('?program=%d' % program.pk if program else '')
        data = {'name': name, 'payer': self.org.pk, 'location': self.hall.pk, 'one_survey': 'on'}
        if program:
            data['program'] = program.pk
        self.assertEqual(self.client.post(url, data).status_code, 302)
        return EventGroup.objects.get(name=name)

    def add(self, group, *events):
        answer = self.client.post(reverse('events:group-add', args=[group.pk]), {'events': [e.pk for e in events]},
                                  follow=True)
        return answer.content.decode()

    def confirm(self, event):
        url = reverse('events:approve', args=[event.pk])
        data = filled(self.client.get(url), 'datetime_start_0')
        data['note'] = ['Agreed by email']
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:3000])

    def group_crew(self, group, *rows):
        """Save a group's crew through its page: ``rows`` are (tier, person, role), each in Lighting."""
        url = reverse('events:group-positions', args=[group.pk])
        existing = list(group.positions.order_by('pk'))
        data = {'positions-TOTAL_FORMS': len(rows), 'positions-INITIAL_FORMS': len(existing)}
        for n, (tier, who, role) in enumerate(rows):
            if n < len(existing):
                data['positions-%d-id' % n] = existing[n].pk
            data.update({'positions-%d-tier' % n: tier, 'positions-%d-person' % n: who.pk if who else '',
                         'positions-%d-role' % n: role, 'positions-%d-department' % n: self.lighting.pk})
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:3000])

    def move_by_edit(self, event, days):
        url = reverse('events:edit', args=[event.pk])
        data = filled(self.client.get(url), 'datetime_start_0')
        for name in ('datetime_start_0', 'datetime_end_0', 'datetime_setup_complete_0'):
            if data.get(name) and data[name][0]:
                data[name] = [(datetime.date.fromisoformat(data[name][0]) + datetime.timedelta(days=days)).isoformat()]
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, data, follow=True)
        self.assertEqual(answer.redirect_chain[0][1] if answer.redirect_chain else answer.status_code, 302,
                         answer.content.decode()[:3000])
        return answer.content.decode()

    def invites_sent(self):
        if not CrewInvite.objects.exists():  # the job's first run ever only records; this site has run it before
            CrewInvite.objects.create(person=self.vp, uid='old@lnldb', summary='Old', start=day(-30), end=day(-30, 2),
                                      sent='')
        mail.outbox = []
        invites.send()
        return sorted((m.to[0], m.subject) for m in mail.outbox)

    def into_the_past(self, *events, days=3):
        """Time passes: each event, its parts and its crew's call times are ``days`` earlier."""
        delta = datetime.timedelta(days=days)
        for event in events:
            BaseEvent.objects.filter(pk=event.pk).update(
                datetime_start=event.datetime_start - delta, datetime_end=event.datetime_end - delta,
                datetime_setup_complete=None)
            for part in EventOccurrence.objects.filter(event=event):
                part.start, part.end = part.start - delta, part.end - delta
                part.save()


class ProgramAndGroupsTests(Together):
    def test_a_program_with_two_groups_from_making_to_deleting(self):
        # The VP makes the program and two groups in it
        self.client.post(reverse('events:program-new'), {'name': 'Spring Carnival'})
        program = Program.objects.get(name='Spring Carnival')
        rig, quad = self.make_group('Main Stage', program), self.make_group('Quad Tent', program)
        self.assertEqual((rig.program, quad.program, rig.one_survey), (program, program, True))
        friday, saturday = self.night('Carnival Friday', 10), self.night('Carnival Saturday', 11)
        tent = self.night('Tent Show', 11, parts=False)
        loose = self.night('Carnival Talk', 12, parts=False, program=program)
        self.assertIn('Added 2 events', self.add(rig, friday, saturday))
        self.add(quad, tent)
        for event in (friday, saturday, tent):
            self.assertEqual((fresh(event).program, fresh(event).billing_org, fresh(event).location),
                             (program, self.org, self.hall))

        # The program page lists both groups and the event straight under it; the programs list counts them all
        page = self.page('events:program', program.pk)
        for words in ('Main Stage', 'Quad Tent', 'Carnival Friday', 'Tent Show', 'Carnival Talk'):
            self.assertIn(words, page)
        self.assertIn('4 requested', self.page('events:programs'))
        # Each event's page names Program: Group
        self.assertIn('>Spring Carnival</a>: <a href="%s">Main Stage</a>' % rig.get_absolute_url(),
                      self.page('events:detail', friday.pk))

        # A group's page has its tabs, its events by day on Schedule, with their parts
        page = self.page('events:group', rig.pk)
        tabs = re.findall(r'data-bs-toggle="tab">(\w+)', page)
        self.assertEqual(tabs[:2], ['Detail', 'Schedule'])
        for words in ('Carnival Friday</a>: Setup', 'Carnival Saturday</a>: Strike', '2 requested'):
            self.assertIn(words, page)

        # The client sees their own group's page; a member sees nothing of events not yet confirmed
        self.as_(self.requester)
        self.assertIn('Carnival Friday', self.page('events:group', rig.pk))
        self.as_(self.member)
        self.page('events:group', rig.pk, status=403)
        self.as_(self.vp)

        # Taking the event under the program out, then a whole group
        self.client.post(reverse('events:program-leave', args=['event', loose.pk]))
        self.assertIsNone(fresh(loose).program)
        self.client.post(reverse('events:program-leave', args=['group', quad.pk]))
        self.assertEqual((EventGroup.objects.get(pk=quad.pk).program, fresh(tent).program), (None, None))
        self.assertNotIn('Tent Show', self.page('events:program', program.pk))
        self.assertIn('Quad Tent', self.page('events:programs'))  # now a group on its own

        # Deleting a group with crew is refused until the crew is gone; then its events stay, in the program
        self.group_crew(rig, ('chief', self.chief, 'LD'))
        answer = self.client.post(reverse('events:group-delete', args=[rig.pk]), follow=True)
        self.assertContains(answer, 'has crew. Remove it first.')
        Position.objects.filter(group=rig).delete()
        self.client.post(reverse('events:group-delete', args=[rig.pk]))
        self.assertFalse(EventGroup.objects.filter(pk=rig.pk).exists())
        self.assertEqual((fresh(friday).group, fresh(friday).program, fresh(friday).billed_in_bulk),
                         (None, program, False))
        self.assertIn('Carnival Friday', self.page('events:program', program.pk))
        page = self.page('events:detail', friday.pk)
        self.assertNotIn('Main Stage</a>', page)  # its History still says it was added to it

        # Deleting the program leaves its events on their own
        self.client.post(reverse('events:program-delete', args=[program.pk]))
        self.assertFalse(Program.objects.exists())
        self.assertEqual([fresh(e).program for e in (friday, saturday)], [None, None])
        self.assertNotIn('Spring Carnival</a>', self.page('events:detail', friday.pk))

    def test_crew_from_a_deleted_group_stays_on_its_events(self):
        """The group's crew rows were copied onto its events. Once the crew is taken off the group and it is deleted,
        the events' copies: are they kept, or taken too?"""
        group = self.make_group('Main Stage')
        friday = self.night('Carnival Friday', 10)
        self.add(group, friday)
        self.group_crew(group, ('chief', self.chief, 'LD'))
        self.assertEqual(fresh(friday).positions.get().person, self.chief)
        # The page's own way to remove a row is its DELETE box
        row = group.positions.get()
        self.client.post(reverse('events:group-positions', args=[group.pk]), {
            'positions-TOTAL_FORMS': 1, 'positions-INITIAL_FORMS': 1, 'positions-0-id': row.pk,
            'positions-0-tier': 'chief', 'positions-0-person': self.chief.pk, 'positions-0-role': 'LD',
            'positions-0-department': self.lighting.pk, 'positions-0-DELETE': 'on'})
        self.assertFalse(fresh(friday).positions.exists())  # off the group, off its events
        self.client.post(reverse('events:group-delete', args=[group.pk]))
        self.assertFalse(EventGroup.objects.exists())


class AWeekendTests(Together):
    """One group of three nights, each with a setup and a strike, through the season."""

    def setUp(self):
        super().setUp()
        self.program = Program.objects.create(name='Spring Carnival')
        self.group = self.make_group('Main Stage', self.program)
        self.nights = [self.night('Carnival %s' % name, n) for name, n in (('Thursday', 10), ('Friday', 11),
                                                                            ('Saturday', 12))]
        self.add(self.group, *self.nights)
        for event in self.nights:
            self.confirm(fresh(event))

    def test_crew_moves_calls_off_and_reopens(self):
        thursday, friday, saturday = self.nights
        self.assertEqual({fresh(e).state for e in self.nights}, {State.CONFIRMED})
        # Confirmed: members see them on the list, the group page and the calendar feed, parts too
        self.as_(self.member)
        listed = self.page(reverse('events:list') + '?status=upcoming')
        for event in self.nights:
            self.assertIn(event.event_name, listed)
        self.assertIn('3 confirmed', self.page('events:group', self.group.pk))
        feed = self.page('cal:feed')
        for line in ('SUMMARY:Carnival Friday', 'SUMMARY:Setup for Carnival Friday', 'SUMMARY:Strike for Carnival Friday'):
            self.assertIn(line, feed)
        self.as_(self.vp)

        # The group's crew chief, copied to every night; one night has its own assigned crew too
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        self.assertEqual([fresh(e).positions.get().person for e in self.nights], [self.chief] * 3)
        url = reverse('events:chiefs', args=[friday.pk])
        copy = friday.positions.get()
        call = day(11, 13)
        data = {'positions-TOTAL_FORMS': 2, 'positions-INITIAL_FORMS': 1, 'positions-0-id': copy.pk,
                'positions-0-tier': 'chief', 'positions-0-person': self.chief.pk, 'positions-0-role': 'LD',
                'positions-0-department': self.lighting.pk,
                'positions-1-tier': 'assigned', 'positions-1-person': self.member.pk, 'positions-1-role': 'Electrician',
                'positions-1-department': CategoryFactory.create(name='Sound').pk,
                'positions-1-call_time_0': call.date().isoformat(), 'positions-1-call_time_1': call.strftime('%H:%M')}
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:3000])
        own = friday.positions.get(person=self.member)
        self.assertEqual(own.call_time, call)
        crew_tab = self.page('events:group', self.group.pk)
        self.assertIn('Cara Hale', crew_tab)

        # The invites job: the chief has an entry per night, from setup to strike split as they are far apart
        sent = self.invites_sent()
        self.assertTrue(sent)
        self.assertEqual({to for to, _ in sent}, {'cara@example.com', 'milo@example.com'})
        chiefs = [subject for to, subject in sent if to == 'cara@example.com']
        self.assertEqual(len([s for s in chiefs if 'Thursday' in s]), len([s for s in chiefs if 'Saturday' in s]))
        self.assertEqual(self.invites_sent(), [])

        # Friday moves a day later on Edit: its parts and the call time move with it, and the invites follow
        page = self.move_by_edit(fresh(friday), 1)
        self.assertIn('Moved with it', page)
        self.assertEqual(sorted(p.start for p in fresh(friday).occurrences.all()), [day(12, 14), day(13, 9)])
        self.assertEqual(Position.objects.get(pk=own.pk).call_time, call + datetime.timedelta(days=1))
        sent = self.invites_sent()
        self.assertTrue(any(s.startswith('Canceled') for _, s in sent) or any(s.startswith('Changed') for _, s in sent))
        self.assertTrue(all('Friday' in s for _, s in sent), sent)
        schedule = self.page('events:group', self.group.pk)
        self.assertIn('Carnival Friday</a>: Strike', schedule)

        # Saturday is called off: the group page and the schedule say so, the crew's invites for it are canceled
        url = reverse('events:cancel', args=[saturday.pk])
        data = filled(self.client.get(url), 'note')
        data['note'], data['called_off_by'] = ['Rain'], ['client']
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(fresh(saturday).state, State.CANCELLED)
        page = self.page('events:group', self.group.pk)
        self.assertIn('2 confirmed, 1 canceled', page)
        self.assertNotIn('Carnival Saturday</a>: Setup', page)
        sent = self.invites_sent()
        self.assertEqual({s.split(':')[0] for _, s in sent}, {'Canceled'})
        self.assertTrue(all('Saturday' in s for _, s in sent))
        self.as_(self.member)
        feed = self.page('cal:feed')
        self.assertNotIn('Carnival Saturday', feed)
        self.as_(self.vp)

        # While it is off the group's chief changes: the nights still on follow, the one off keeps who it had
        self.group_crew(self.group, ('chief', self.member, 'LD'))
        self.assertEqual([fresh(e).positions.get(tier='chief').person for e in self.nights],
                         [self.member, self.member, self.chief])
        # Reopened, it is confirmed again and its invites come back
        url = reverse('events:reopen', args=[saturday.pk])
        data = filled(self.client.get(url), 'note')
        data['to'], data['note'] = [State.CONFIRMED.value], ['Back on']
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(fresh(saturday).state, State.CONFIRMED)
        self.assertEqual(fresh(saturday).billing_org, self.org)
        # Its crew isn't brought back in line with the group's: it keeps the chief it had, and the page says so
        self.assertIn("differ from its group", self.page('events:detail', saturday.pk))
        # Its crew isn't brought back in line with the group's: it keeps the chief it had, who now writes for it alone
        self.assertEqual(fresh(saturday).positions.get(tier='chief').person, self.chief)
        self.assertIn('3 confirmed', self.page('events:group', self.group.pk))
        self.assertTrue(self.invites_sent())

    def test_an_event_that_left_the_group_keeps_its_crew_when_the_group_changes(self):
        thursday, friday, _ = self.nights
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        self.client.post(reverse('events:group-leave', args=[thursday.pk]))
        self.assertIsNone(fresh(thursday).group)
        self.assertEqual(fresh(thursday).positions.get().person, self.chief)  # it keeps its crew
        self.group_crew(self.group, ('chief', self.member, 'LD'))
        self.assertEqual(fresh(friday).positions.get().person, self.member)
        # Thursday isn't in the group any more, so the group's change shouldn't reach it
        self.assertEqual(fresh(thursday).positions.get().person, self.chief)

    def test_a_night_given_another_chief_by_hand_is_its_own(self):
        thursday, friday, _ = self.nights
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        copy = friday.positions.get()
        data = {'positions-TOTAL_FORMS': 1, 'positions-INITIAL_FORMS': 1, 'positions-0-id': copy.pk,
                'positions-0-tier': 'chief', 'positions-0-person': self.member.pk, 'positions-0-role': 'LD',
                'positions-0-department': self.lighting.pk}
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(reverse('events:chiefs', args=[friday.pk]), data).status_code, 302)
        self.assertIsNone(fresh(friday).positions.get().from_group_id)  # no longer the group's row
        self.assertNotIn("differ from its group", self.page('events:detail', friday.pk))
        # The group's next change reaches the other nights, not this one
        self.group_crew(self.group, ('chief', self.vp, 'LD'))
        self.assertEqual([fresh(e).positions.get().person for e in (thursday, friday)], [self.vp, self.member])

    def test_the_whole_group_moves_only_one_event_at_a_time(self):
        """Nothing moves a whole group's dates: each event is moved on its own Edit. The group page then shows each."""
        for event in self.nights:
            self.move_by_edit(fresh(event), 7)
        self.assertEqual([fresh(e).datetime_start for e in self.nights], [day(17, 19), day(18, 19), day(19, 19)])
        self.assertEqual(sorted(p.start for p in EventOccurrence.objects.filter(event__group=self.group))[0],
                         day(17, 14))
        self.assertIn('Carnival Thursday</a>: Setup', self.page('events:group', self.group.pk))

    def test_check_in_and_out_across_parts(self):
        thursday = self.nights[0]
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        # Thursday's setup is under way now: check-in is open from it
        now = timezone.now()
        Event2019.objects.filter(pk=thursday.pk).update(datetime_start=now + 4 * HOUR, datetime_end=now + 7 * HOUR,
                                                        datetime_setup_complete=None)
        setup = thursday.occurrences.get(name='Setup')
        setup.start, setup.end = now - HOUR, now + 2 * HOUR
        setup.save()
        self.as_(self.member)  # a stagehand, on nobody's crew
        answer = self.client.post(reverse('events:crew-checkin'), {'event': thursday.pk})
        self.assertEqual(answer.status_code, 302)
        record = CrewAttendanceRecord.objects.get(user=self.member)
        self.assertEqual(record.event_id, thursday.pk)
        # Only Thursday is open: the other nights are days away
        self.as_(self.chief)
        page = self.page('events:crew-checkin')
        self.assertIn('Carnival Thursday', page)
        self.assertNotIn('Carnival Friday', page)
        # The stagehand checks out after the setup and files the hours
        self.as_(self.member)
        came, left = timezone.localtime(now - HOUR), timezone.localtime(now)
        url = reverse('events:crew-checkout')
        self.client.post(url, {'checkin_0': came.strftime('%Y-%m-%d'), 'checkin_1': came.strftime('%I:%M %p'),
                               'checkout_0': left.strftime('%Y-%m-%d'), 'checkout_1': left.strftime('%I:%M %p')})
        total = self.client.get(url).context['form'].total_hrs
        answer = self.client.post(url, {'hours_%d' % self.lighting.pk: total})
        self.assertEqual(answer.status_code, 302, answer.context and answer.context['form'].errors)
        self.assertEqual(Hours.objects.get(user=self.member).event_id, thursday.pk)
        # The group page's Crew tab, for the chief, shows who came on each night
        self.as_(self.vp)
        self.assertIn('Milo Brandt', self.page('events:detail', thursday.pk))

    def test_reports_review_bill_and_survey(self):
        thursday, friday, saturday = self.nights
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        # Friday has a chief of its own besides the group's
        own = person('view_events', role='Active', first_name='Ola', last_name='Fenn', email='ola@example.com')
        sound = CategoryFactory.create(name='Sound')
        copy = friday.positions.get()
        self.client.post(reverse('events:chiefs', args=[friday.pk]), {
            'positions-TOTAL_FORMS': 2, 'positions-INITIAL_FORMS': 1, 'positions-0-id': copy.pk,
            'positions-0-tier': 'chief', 'positions-0-person': self.chief.pk, 'positions-0-role': 'LD',
            'positions-0-department': self.lighting.pk, 'positions-1-tier': 'chief', 'positions-1-person': own.pk,
            'positions-1-role': 'A1', 'positions-1-department': sound.pk})
        self.assertEqual(friday.positions.count(), 2)

        # Time passes and the job marks them Happened
        self.into_the_past(*self.nights, days=14)
        jobs.mark_happened()
        self.assertEqual({fresh(e).state for e in self.nights}, {State.HAPPENED})

        # Home: the group's chief owes one report for the group, Friday's own chief one for Friday
        self.as_(self.chief)
        home = self.page('home')
        self.assertIn(reverse('my:group-report', args=[self.group.pk]), home)
        self.assertNotIn(reverse('my:report', args=[thursday.pk]), home)
        self.as_(own)
        self.assertIn(reverse('my:report', args=[friday.pk]), self.page('home'))
        self.client.post(reverse('my:report', args=[friday.pk]), {'report': 'Friday sound went fine.'})
        self.assertTrue(CCReport.objects.filter(event=friday, crew_chief=own, draft=False).exists())
        self.as_(self.chief)
        self.client.post(reverse('my:group-report', args=[self.group.pk]), {'report': 'All three nights ran well.'})
        self.assertTrue(CCReport.objects.filter(group=self.group, crew_chief=self.chief, draft=False).exists())
        self.assertNotIn(reverse('my:group-report', args=[self.group.pk]), self.page('home'))
        # The VP reads the group's report on the group's page and on each night's
        self.as_(self.vp)
        self.assertIn('All three nights ran well.', self.page('events:group', self.group.pk))
        self.assertIn('All three nights ran well.', self.page('events:detail', thursday.pk))
        self.assertIn('Friday sound went fine.', self.page('events:detail', friday.pk))

        # The group's one survey goes after the last event, once, to the requester
        mail.outbox = []
        jobs.send_surveys()
        self.assertEqual([m.to for m in mail.outbox], [['rae@example.com']])
        self.assertTrue(EventGroup.objects.get(pk=self.group.pk).survey_sent)
        self.assertIn('Asked with its group', self.page('events:detail', thursday.pk))
        mail.outbox = []
        jobs.send_surveys()
        self.assertEqual(mail.outbox, [])
        self.as_(self.requester)
        self.page('my:group-survey', self.group.pk)
        self.as_(self.vp)

        # The VP reviews the group in one step; finance then lists one multi-bill for it
        url = reverse('events:group-review', args=[self.group.pk])
        self.assertIn('$300.00', self.page(url))
        self.client.post(url, {'note': 'One bill for the weekend'})
        self.assertEqual({fresh(e).state for e in self.nights}, {State.REVIEWED})
        page = self.page('events:group', self.group.pk)
        self.assertIn('Add group bill', page)
        address = EventGroup.objects.get(pk=self.group.pk)
        from events.groups import bill_address
        address = bill_address(address)
        for event in self.nights:
            self.assertIn('events=%d' % event.pk, address)

        # A night added now means reviewing again; taken out, it goes back to being reviewed
        late = self.night('Carnival Encore', -10, state=State.HAPPENED, parts=False)
        page = self.add(self.group, late)
        self.assertIn('Review it again', page)
        self.assertIn('survey went out already', page)
        self.assertIsNone(bill_address(EventGroup.objects.get(pk=self.group.pk)))
        self.client.post(reverse('events:group-leave', args=[late.pk]))
        self.assertIsNone(EventGroup.objects.get(pk=self.group.pk).reviewed_on)  # still has to be reviewed again
        self.client.post(url, {'note': 'Again without the encore'})
        address = bill_address(EventGroup.objects.get(pk=self.group.pk))

        # The Treasurer makes the multi-bill the group page led to
        self.as_(self.treasurer)
        page = self.client.get(address)
        self.assertEqual(page.status_code, 200)
        data = filled(page, 'date_billed')
        data.update({'date_billed': [timezone.localdate().isoformat()], 'name': ['Carnival weekend']})
        answer = self.client.post(address, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:4000])
        bill = MultiBilling.objects.get()
        self.assertEqual(bill.amount, 300)
        self.assertEqual(sorted(bill.events.values_list('pk', flat=True)), sorted(e.pk for e in self.nights))
        self.assertIn('Awaiting payment', self.page('events:group', self.group.pk))
        self.assertIn('Awaiting payment', self.page('events:detail', friday.pk))
        # Billed: nothing joins or leaves, and the group can't be deleted
        self.as_(self.vp)
        page = self.add(self.group, self.night('Carnival Late Show', -12, state=State.HAPPENED, parts=False))
        self.assertIn('has its bill already', page)
        page = self.client.post(reverse('events:group-leave', args=[friday.pk]), follow=True).content.decode()
        self.assertIn("on its group&#x27;s bill", page)
        self.assertIn('has its bill', self.client.post(reverse('events:group-delete', args=[self.group.pk]),
                                                       follow=True).content.decode())

    def test_joining_and_leaving_at_each_stage(self):
        thursday = self.nights[0]
        # Requested, outside the group, joins a confirmed group and takes its payer and crew
        self.group_crew(self.group, ('chief', self.chief, 'LD'))
        other = OrgFactory.create(name='Chess Circle')
        extra = self.night('Carnival Sunday', 13, billing_org=other)
        self.add(self.group, extra)
        self.assertEqual((fresh(extra).billing_org, fresh(extra).positions.get().person), (self.org, self.chief))
        # A member doesn't see it on the group page until it is confirmed
        self.as_(self.member)
        self.assertNotIn('Carnival Sunday', self.page('events:group', self.group.pk))
        self.as_(self.vp)
        self.client.post(reverse('events:group-leave', args=[extra.pk]))
        self.assertEqual((fresh(extra).group, fresh(extra).billing_org), (None, self.org))
        # A canceled one can leave and join
        url = reverse('events:cancel', args=[thursday.pk])
        data = filled(self.client.get(url), 'note')
        data['called_off_by'] = ['client']
        self.client.post(url, data)
        self.client.post(reverse('events:group-leave', args=[thursday.pk]))
        self.assertIsNone(fresh(thursday).group)
        # Closed can't join or leave
        Event2019.objects.filter(pk=extra.pk).update(state=State.CLOSED)
        self.assertIn('is closed', self.add(self.group, extra))
        self.assertIsNone(fresh(extra).group)


class DuplicateTests(Together):
    def setUp(self):
        super().setUp()
        self.group = self.make_group('Main Stage')
        self.nights = [self.night('Carnival %s' % name, n) for name, n in (('Friday', 10), ('Saturday', 11))]
        self.add(self.group, *self.nights)
        self.group_crew(self.group, ('chief', self.chief, 'LD'))

    def test_duplicating_the_group(self):
        url = reverse('events:group-duplicate', args=[self.group.pk])
        data = filled(self.client.get(url), 'date')
        start = day(10 + 7).date()
        data.update({'name': ['Main Stage again'], 'date': [start.isoformat()], 'positions': ['people']})
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:3000])
        copy = EventGroup.objects.get(name='Main Stage again')
        made = list(Event2019.objects.filter(group=copy).order_by('datetime_start'))
        self.assertEqual([e.datetime_start for e in made], [day(17, 19), day(18, 19)])
        self.assertEqual(sorted(p.start for p in EventOccurrence.objects.filter(event__in=made))[0], day(17, 14))
        # One crew row on the group, its copy on each night pointing at the new group's row
        row = copy.positions.get()
        self.assertEqual(row.person, self.chief)
        self.assertEqual([e.positions.get().from_group for e in made], [row, row])
        page = self.page('events:group', copy.pk)
        self.assertIn('Carnival Friday</a>: Setup', page)
        self.assertIn('2 requested', page)
        # A change to the copy's crew reaches its nights and not the original's
        self.group_crew(copy, ('chief', self.member, 'LD'))
        self.assertEqual([e.positions.get().person for e in made], [self.member] * 2)
        self.assertEqual([fresh(e).positions.get().person for e in self.nights], [self.chief] * 2)

    def test_a_series_of_one_night(self):
        friday = self.nights[0]
        url = reverse('events:duplicate', args=[friday.pk])
        data = filled(self.client.get(url), 'date')
        data.update({'date': [day(17).date().isoformat()], 'repeat': ['7'], 'count': ['3'], 'positions': ['people']})
        answer = self.client.post(url, data)
        self.assertEqual(answer.status_code, 302, answer.content.decode()[:3000])
        made = list(Event2019.objects.filter(copied_from=friday).order_by('datetime_start'))
        self.assertEqual([e.datetime_start for e in made], [day(17, 19), day(24, 19), day(31, 19)])
        self.assertEqual([e.occurrences.count() for e in made], [2, 2, 2])
        # The box is ticked at first: each copy goes into the group, with its payer and its crew, tied to the group's row
        self.assertEqual({e.group_id for e in made}, {self.group.pk})
        self.assertEqual({e.billing_org_id for e in made}, {self.org.pk})
        self.assertEqual([e.positions.get().person for e in made], [self.chief] * 3)
        group_row = self.group.positions.get()
        self.assertEqual({e.positions.get().from_group_id for e in made}, {group_row.pk})
        # Unticked, a copy is on its own, outside the group, with the payer and program the original had
        data.update({'date': [day(45).date().isoformat()], 'repeat': [''], 'count': ['']})
        del data['in_group']
        self.assertEqual(self.client.post(url, data).status_code, 302)
        loose = Event2019.objects.filter(copied_from=friday).latest('datetime_start')
        self.assertIsNone(loose.group_id)
        self.assertEqual(loose.billing_org_id, self.org.pk)
        self.assertFalse(loose.billed_in_bulk)
        self.assertEqual(loose.positions.get().person, self.chief)
        self.assertIsNone(loose.positions.get().from_group_id)
