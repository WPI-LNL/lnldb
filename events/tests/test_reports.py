"""Crew chief reports: who owes one, drafts, reports for a whole group, crew notes, reminders and the Hall of Shame."""
import datetime

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import crew, groups, home, jobs, reports
from events.models import (BaseEvent, CCReport, CrewNote, EventGroup, EventKind, Hours, ReportPrompt, ReportReminder)
from events.states import State

from .generators import crew_row, CCReportFactory, Event2019Factory, OrgFactory, UserFactory

DAY = datetime.timedelta(days=1)
WORDS = 'It all went very well, thank you.'


def person(**values):
    return UserFactory.create(is_superuser=False, **values)


def over(days=1, **values):
    end = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - days * DAY
    return Event2019Factory.create(**dict(dict(event_name='Spring Gala', state=State.HAPPENED,
                                               datetime_start=end - DAY / 8, datetime_end=end), **values))


def lead(someone, **where):
    return crew_row(tier='chief', person=someone, **where)


class DutyTests(TestCase):
    def setUp(self):
        self.chief = person()

    def about(self, **which):
        return [duty.about for duty in reports.missing(**which)]

    def test_only_leads_on_events_that_are_over(self):
        event = over()
        lead(self.chief, event=event)
        crew_row(event=event, roles=['A1'], person=person())
        lead(self.chief, event=over(state=State.CONFIRMED))
        lead(self.chief, event=over(state=State.CANCELLED))
        lead(self.chief, event=over(state=State.REVIEWED, costs_billed=True))
        lead(self.chief, event=over(kind=EventKind.objects.get(name='Internal')))
        self.assertEqual(self.about(), [event])

    def test_a_draft_is_not_written(self):
        event = over()
        lead(self.chief, event=event)
        report = CCReportFactory.create(event=event, crew_chief=self.chief, report=WORDS, draft=True)
        self.assertEqual(self.about(), [event])
        self.assertEqual(event.num_crew_needing_reports, 1)
        self.assertFalse(event.submitted_reports.exists())
        report.draft = False
        report.save()
        self.assertEqual(self.about(), [])
        self.assertEqual(event.num_crew_needing_reports, 0)

    def test_shame_counts_each_duty_once(self):
        Group.objects.create(name='Active').user_set.add(self.chief)
        lead(person(), event=over())  # not active, so not listed
        for days in (1, 5, 9):
            event = over(days)
            lead(self.chief, event=event)
        CCReportFactory.create(event=event, crew_chief=self.chief, report=WORDS)
        self.assertEqual(reports.shame(), [{'person': self.chief, 'led': 3, 'missing': 2, 'percent': 67}])


class GroupReportTests(TestCase):
    """ A lead put on a whole group writes once, for the group. """

    def setUp(self):
        self.chief, self.other = person(), person()
        self.group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        self.shows = [over(3), over(2)]
        for show in self.shows:
            groups.join(show, self.group, self.chief)
        self.position = lead(self.chief, group=self.group)
        crew.save_group_position(self.position, new=True)

    def missing(self, **which):
        return [(duty.person, duty.about) for duty in reports.missing(**which)]

    def test_one_report_for_the_group(self):
        self.assertEqual(self.missing(), [(self.chief, self.group)])
        self.assertEqual([show.num_crew_needing_reports for show in self.shows], [0, 0])
        CCReport.objects.create(group=self.group, crew_chief=self.chief, report=WORDS)
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.shows[0].submitted_reports.count(), 1)  # read on each event too

    def test_someone_else_on_one_show_writes_there(self):
        copy = self.shows[1].positions.get()
        copy.person = self.other
        copy.save()
        self.assertCountEqual(self.missing(), [(self.chief, self.group), (self.other, self.shows[1])])

    def test_not_due_until_the_last_show_is_over(self):
        groups.join(over(-2, state=State.CONFIRMED), self.group, self.chief)
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.missing(over=False), [(self.chief, self.group)])


class LastTimeTests(TestCase):
    def test_the_same_name_without_the_year(self):
        for name, plain in (('NSO 2025', 'nso'), ('NSO26', 'nso'), ('VOX Mean Girls C27', 'vox mean girls'),
                            ("President's Holiday Social B26", 'president holiday social'), ('2026', '')):
            self.assertEqual(reports.plain_name(name), plain)

    def test_found_by_client_and_name(self):
        client, reader = OrgFactory.create(), UserFactory.create()
        now, year_ago, other = over(1, event_name='Gala C26'), over(366, event_name='Gala C25'), over(360)
        for event in (now, year_ago, other):
            event.org.add(client)
            CCReportFactory.create(event=event, crew_chief=person(), report=WORDS)
        self.assertEqual(reports.last_time(now, reader), year_ago)
        self.assertIsNone(reports.last_time(now, person()) if not reader.is_superuser else None)
        year_ago.ccreport_set.update(draft=True)
        self.assertIsNone(reports.last_time(now, reader))


class WritingTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = over()
        self.url = reverse('my:report', args=[self.event.pk])

    def test_only_its_leads(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        lead(self.user, event=self.event)
        self.assertContains(self.client.get(self.url), 'data-autosave="server"')

    def test_a_draft_saves_itself_until_it_is_handed_in(self):
        lead(self.user, event=self.event)
        self.assertEqual(self.client.post(self.url, {'autosave': 1, 'report': ' '}).json(), {'draft': True})
        self.assertFalse(CCReport.objects.exists())
        for text in ('It', 'It went'):
            self.client.post(self.url, {'autosave': 1, 'report': text})
        self.assertEqual([(r.report, r.draft) for r in CCReport.objects.all()], [('It went', True)])
        self.assertContains(self.client.get(self.url), 'It went')
        self.assertContains(self.client.post(self.url, {'report': 'Short'}), 'at least 20')
        self.assertRedirects(self.client.post(self.url, {'report': WORDS}), reverse('my:events'))
        self.client.post(self.url, {'autosave': 1, 'report': 'A late save from another tab'})
        self.assertEqual([(r.report, r.draft) for r in CCReport.objects.all()], [(WORDS, False)])
        self.assertContains(self.client.get(self.url), 'data-autosave="local"')

    def test_the_suggestions_are_the_ones_in_the_admin(self):
        lead(self.user, event=self.event)
        seeded = list(ReportPrompt.objects.values_list('text', flat=True))
        self.assertEqual(len(seeded), 3)
        ReportPrompt.objects.create(text='Anything about the {{ venue }}?', order=1)
        ReportPrompt.objects.filter(text=seeded[0]).delete()
        self.user.user_permissions.add(Permission.objects.get(codename='add_event_report'))
        mine, officers = self.client.get(self.url), self.client.get(reverse('events:reports:new', args=[self.event.pk]))
        for page in (mine, officers):
            self.assertContains(page, 'data-autosave')
            self.assertNotContains(page, seeded[0])
            self.assertContains(page, seeded[1])
        # Braces are shown as typed, never read as a template (the officers' form is one)
        self.assertContains(mine, '<li>Anything about the {{ venue }}?</li>')
        self.assertContains(officers, '<li>Anything about the &#123;&#123; venue &#125;&#125;?</li>')
        # The line beside the buttons says from the start that typing isn't saved as it goes there
        self.assertContains(officers, 'Changes are saved when you click Save.')

    def test_never_locked(self):
        lead(self.user, event=self.event)
        BaseEvent.objects.filter(pk=self.event.pk).update(
            state=State.CLOSED, datetime_end=timezone.now() - 900 * DAY)
        self.assertEqual(self.client.post(self.url, {'report': WORDS}).status_code, 302)
        self.assertFalse(CCReport.objects.get().draft)

    def test_a_group_lead_is_sent_to_the_groups_report(self):
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        groups.join(self.event, group, self.user)
        crew.save_group_position(lead(self.user, group=group), new=True)
        where = reverse('my:group-report', args=[group.pk])
        self.assertRedirects(self.client.get(self.url), where)
        self.client.post(where, {'report': WORDS})
        self.assertEqual(CCReport.objects.get().group, group)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_event_reports')))
        for page in (group.get_absolute_url(), reverse('events:detail', args=[self.event.pk])):
            self.assertContains(self.client.get(page), WORDS)
        self.client.force_login(person())
        self.assertEqual(self.client.get(where).status_code, 403)

    def test_others_cannot_write_a_report(self):
        url = reverse('events:reports:new', args=[self.event.pk])
        self.event.contact = self.user
        self.event.save()
        self.assertEqual(self.client.get(url).status_code, 403)
        lead(self.user, event=self.event)
        self.assertRedirects(self.client.get(url), self.url)

    def test_a_report_is_edited_under_its_own_event_and_drafts_not_at_all(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_ccreport'))
        report = CCReportFactory.create(event=self.event, crew_chief=person(), report=WORDS)
        self.assertOk(self.client.get(reverse('events:reports:edit', args=[self.event.pk, report.pk])))
        self.assertEqual(self.client.get(reverse('events:reports:edit', args=[over().pk, report.pk])).status_code, 404)
        CCReport.objects.update(draft=True)
        self.assertEqual(self.client.get(reverse('events:reports:edit', args=[self.event.pk, report.pk])).status_code, 404)

    def test_crew_notes(self):
        url = reverse('events:note', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        Hours.objects.create(event=self.event, user=self.user, hours=2)
        self.client.post(url, {'text': 'Bring more tape'})
        note = CrewNote.objects.get()
        self.assertEqual((note.author, note.event), (self.user, self.event))
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_event_reports')))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'Bring more tape')
        mine = reverse('events:note-edit', args=[self.event.pk, note.pk])
        self.client.force_login(person())
        self.assertEqual(self.client.get(mine).status_code, 404)
        self.client.force_login(self.user)
        self.client.post(mine, {'delete': 1})
        self.assertFalse(CrewNote.objects.exists())

    def test_home_lists_a_group_once(self):
        Group.objects.create(name='Active').user_set.add(self.user)
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        for event in (self.event, over(2)):
            groups.join(event, group, self.user)
            Hours.objects.create(event=event, user=self.user, hours=1)
        crew.save_group_position(lead(self.user, group=group), new=True)
        rows = next(section for section in home.build(self.user) if section.key == 'owed').rows
        self.assertEqual([(row['group'], row['hours']) for row in rows], [(group, False)])
        self.assertContains(self.client.get(reverse('home')), reverse('my:group-report', args=[group.pk]))


class ReminderTests(TestCase):
    """ The day after the event, then weekly for three weeks, until the report and the hours are in. """

    def setUp(self):
        self.chief = person(email='cc@example.com')

    def send(self):
        mail.outbox = []
        jobs.report_reminders()
        return [message.to[0] for message in mail.outbox]

    def test_when(self):
        for days, sent in ((0, []), (1, ['cc@example.com']), (3, ['cc@example.com']), (8, ['cc@example.com']),
                           (22, ['cc@example.com']), (40, [])):
            event = over(days)
            lead(self.chief, event=event)
            self.assertEqual(self.send(), sent, days)
            self.assertEqual(self.send(), [], days)  # once for each date
            event.delete()

    def test_a_week_later_again(self):
        lead(self.chief, event=over(9))
        self.send()
        ReportReminder.objects.update(sent=timezone.now() - 7 * DAY)
        self.assertEqual(self.send(), ['cc@example.com'])

    def test_what_is_missing(self):
        event = over()
        lead(self.chief, event=event)
        self.send()
        self.assertIn('You still owe a crew chief report', mail.outbox[0].body)
        self.assertIn("Nobody's hours are in yet", mail.outbox[0].body)
        ReportReminder.objects.all().delete()
        CCReportFactory.create(event=event, crew_chief=self.chief, report=WORDS)
        self.send()
        self.assertNotIn('You still owe', mail.outbox[0].body)
        ReportReminder.objects.all().delete()
        Hours.objects.create(event=event, user=self.chief, hours=2)
        self.assertEqual(self.send(), [])

    def test_a_group_is_one_reminder(self):
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        for days in (2, 1):
            event = over(days)
            groups.join(event, group, self.chief)
            Hours.objects.create(event=event, user=self.chief, hours=2)
        crew.save_group_position(lead(self.chief, group=group), new=True)
        self.assertEqual(self.send(), ['cc@example.com'])
        self.assertIn(reverse('my:group-report', args=[group.pk]), mail.outbox[0].body)
