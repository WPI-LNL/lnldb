"""Crew chief reports: who owes one, drafts, reports for a whole group, crew notes, reminders and the Hall of Shame."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events import crew, groups, home, jobs, reports, reminders
from events.models import (BaseEvent, Category, CCReport, CrewNote, EventGroup, EventKind, Hours, ReportPrompt, ReportReminder)
from events.states import State

from .generators import crew_row, CCReportFactory, EventFactory, OrgFactory
from .util import DAY, over, person

WORDS = 'It all went very well, thank you.'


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

    def test_a_chief_of_two_departments_owes_one(self):
        event = over()
        for name in ('Lighting', 'Sound'):
            lead(self.chief, event=event, departments=[Category.objects.create(name=name)])
        self.assertEqual((self.about(), event.num_crew_needing_reports), ([event], 1))

    def test_shame_counts_each_duty_once(self):
        Group.objects.create(name='Active').user_set.add(self.chief)
        lead(person(), event=over())  # not active, so not listed
        for days in (1, 5, 9):
            event = over(days)
            lead(self.chief, event=event)
        CCReportFactory.create(event=event, crew_chief=self.chief, report=WORDS)
        self.assertEqual(reports.shame(), [{'person': self.chief, 'led': 3, 'missing': 2, 'percent': 67}])

    def test_shame_lists_the_most_missing_first(self):
        """Someone missing one report of one comes after someone missing two of three, whatever the share (#1020)."""
        other = person()
        Group.objects.create(name='Active').user_set.add(self.chief, other)
        lead(other, event=over())
        for days in (1, 5, 9):
            event = over(days)
            lead(self.chief, event=event)
        CCReportFactory.create(event=event, crew_chief=self.chief, report=WORDS)
        self.assertEqual([(row['person'], row['percent']) for row in reports.shame()], [(self.chief, 67), (other, 100)])


class GroupReportTests(TestCase):
    """ A crew chief put on a whole group writes once, for the group. """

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

    def test_a_groups_report_is_read_only_by_its_author_or_who_sees_all_its_events(self):
        report = CCReport.objects.create(group=self.group, crew_chief=self.chief, report=WORDS)
        reader = person()
        found = list(self.shows[0].submitted_reports)
        with mock.patch('events.groups.sees_all', return_value=False):
            self.assertEqual(reports.readable(reader, found), [])
            self.assertEqual(reports.readable(self.chief, found), [report])
        with mock.patch('events.groups.sees_all', return_value=True):
            self.assertEqual(reports.readable(reader, found), [report])

    def test_someone_else_on_one_show_writes_there(self):
        copy = self.shows[1].positions.get()
        copy.person = self.other
        copy.save()
        self.assertCountEqual(self.missing(), [(self.chief, self.group), (self.other, self.shows[1])])

    def test_a_group_lead_with_a_department_of_one_show_owes_only_the_groups(self):
        lead(self.chief, event=self.shows[1], departments=[Category.objects.create(name='Sound')])
        self.assertEqual(self.missing(), [(self.chief, self.group)])
        self.assertEqual(self.shows[1].num_crew_needing_reports, 0)

    def test_not_due_until_the_last_show_is_over(self):
        groups.join(over(-2, state=State.CONFIRMED), self.group, self.chief)
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.missing(over=False), [(self.chief, self.group)])


class HistoryTests(ViewTestCase):
    """ Typed hours and handed in reports are in the event's history. """

    def setUp(self):
        super().setUp()
        self.event = over()
        lead(self.user, event=self.event)

    def history(self, event=None):
        """The comments since the last look, the oldest first."""
        found = Version.objects.get_for_object(event or self.event).order_by('pk')
        comments = [version.revision.comment for version in found]
        Version.objects.all().delete()
        return comments

    def test_handing_in_changing_and_deleting_a_report_is_in_the_history(self):
        name = "%s's crew chief report " % self.user
        url = reverse('my:report', args=[self.event.pk])
        self.client.post(url, {'report': 'Half a thought', 'autosave': '1'})
        self.assertTrue(CCReport.objects.get().draft)
        self.assertEqual(self.history(), [])
        for said in ('handed in', 'changed'):
            self.client.post(url, {'report': WORDS})
            self.assertEqual(self.history(), [name + said])
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('delete_ccreport', 'view_events')))
        self.client.post(reverse('events:reports:remove', args=[self.event.pk, CCReport.objects.get().pk]))
        self.assertFalse(CCReport.objects.exists())
        self.assertEqual(self.history(), [name + 'deleted'])

    def test_a_groups_report_is_in_the_history_of_each_event(self):
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        shows = [over(3), over(2)]
        for show in shows:
            groups.join(show, group, self.user)
        crew.save_group_position(lead(self.user, group=group), new=True)
        self.client.post(reverse('my:group-report', args=[group.pk]), {'report': WORDS})
        self.assertEqual([Version.objects.get_for_object(show).get().revision.comment for show in shows],
                         ["%s's crew chief report handed in" % self.user] * 2)

    def test_typed_hours_are_in_the_history_only_when_some_are_saved(self):
        url = reverse('my:hours-bulk', args=[self.event.pk])
        data = {'hours-TOTAL_FORMS': 1, 'hours-INITIAL_FORMS': 0, 'hours-0-user': self.user.pk, 'hours-0-hours': '2.00'}
        self.client.post(url, data)
        self.assertEqual(self.event.hours.get().hours, 2)
        self.assertEqual(self.history(), ["Changed the crew's hours"])
        self.client.post(url, {'hours-TOTAL_FORMS': 0, 'hours-INITIAL_FORMS': 0})
        self.assertEqual(self.history(), [])  # nothing changed

    def test_typed_hours_on_an_old_event(self):
        event = EventFactory.create(event_name='Old show')
        lead(self.user, event=event)
        self.client.post(reverse('my:hours-new', args=[event.pk]), {'user': self.user.pk, 'hours': '5.00'})
        self.assertEqual(self.history(event), ['Added hours for %s' % self.user])
        self.client.post(reverse('my:hours-edit', args=[event.pk, self.user.pk]), {'hours': '6.00'})
        self.assertEqual(self.history(event), ['Changed the hours of %s' % self.user])


class WritingTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = over()
        self.url = reverse('my:report', args=[self.event.pk])

    def test_only_its_leads(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        lead(self.user, event=self.event)
        self.assertContains(self.client.get(self.url), 'data-autosave="server"')

    def test_one_an_officer_added_in_your_name_is_yours_to_change(self):
        # Officers who weren't crew chiefs add their own reports with Add report; the Edit beside it leads here
        CCReport.objects.create(event=self.event, crew_chief=self.user, report=WORDS, draft=False)
        self.assertContains(self.client.get(self.url), 'data-autosave="local"')

    def test_a_report_says_what_its_author_was_chief_of(self):
        """So a reader knows which service it is about (#980)."""
        lead(self.user, event=self.event, departments=[Category.objects.create(name='Lighting')])
        lead(self.user, event=self.event, departments=[Category.objects.create(name='Sound')])
        report = CCReport.objects.create(event=self.event, crew_chief=self.user, report=WORDS, draft=False)
        self.assertEqual(report.departments, 'Lighting, Sound')
        self.assertEqual(CCReport(event=self.event, crew_chief=person()).departments, '')
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_reports'))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), '(Lighting, Sound)')

    def test_the_reports_of_an_event_ask_once_what_their_authors_were_chief_of(self):
        sound = Category.objects.create(name='Sound')

        def add(count):
            for _ in range(count):
                chief = person()
                lead(chief, event=self.event, departments=[sound])
                CCReport.objects.create(event=self.event, crew_chief=chief, report=WORDS, draft=False)
        add(2)
        gone = CCReport.objects.create(event=self.event, crew_chief=person(), report=WORDS, draft=False)
        with self.assertNumQueries(2):
            found = reports.with_departments(self.event.submitted_reports)
            self.assertEqual([report.departments for report in found], ['Sound', 'Sound', ''])
        # The same words as asking each report by itself.
        self.assertEqual([CCReport.objects.get(pk=report.pk).departments for report in found], ['Sound', 'Sound', ''])
        gone.delete()
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), '(Sound)', count=2)
        self.assertContains(self.client.get(reverse('events:review', args=[self.event.pk])), '(Sound)', count=2)
        self.assertQueriesHold(reverse('events:detail', args=[self.event.pk]), add)
        self.assertQueriesHold(reverse('events:review', args=[self.event.pk]), add)

    def test_the_button_on_the_event_goes_once_the_report_is_in(self):
        lead(self.user, event=self.event)
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_reports'))
        page = reverse('events:detail', args=[self.event.pk])
        self.assertContains(self.client.get(page), 'Write report')
        CCReport.objects.create(event=self.event, crew_chief=self.user, report=WORDS, draft=True)
        self.assertContains(self.client.get(page), 'Write report')
        CCReport.objects.update(draft=False)
        self.assertNotContains(self.client.get(page), 'Write report')

    def test_the_tab_counts_the_reports_it_lists(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_event_reports')))
        CCReport.objects.create(event=self.event, crew_chief=self.user, report=WORDS, draft=True)
        page = reverse('events:detail', args=[self.event.pk])
        self.assertEqual(self.client.get(page).context['reports'], [])
        self.assertNotContains(self.client.get(page), 'Reports <span')
        CCReport.objects.update(draft=False)
        self.assertContains(self.client.get(page), 'Reports <span class="lnl-count">1</span>')

    def test_a_draft_saves_itself_until_it_is_handed_in(self):
        lead(self.user, event=self.event)
        self.assertEqual(self.client.post(self.url, {'autosave': 1, 'report': ' '}).json(), {'draft': True})
        self.assertFalse(CCReport.objects.exists())
        for text in ('It', 'It went'):
            self.client.post(self.url, {'autosave': 1, 'report': text})
        self.assertEqual([(r.report, r.draft) for r in CCReport.objects.all()], [('It went', True)])
        self.assertContains(self.client.get(self.url), 'It went')
        self.assertContains(self.client.post(self.url, {'report': 'Short'}), 'at least 20')
        self.assertRedirects(self.client.post(self.url, {'report': WORDS}),
                             reverse('events:detail', args=[self.event.pk]) + '#reports', fetch_redirect_response=False)
        self.client.post(self.url, {'autosave': 1, 'report': 'A late save from another tab'})
        self.assertEqual([(r.report, r.draft) for r in CCReport.objects.all()], [(WORDS, False)])
        self.assertContains(self.client.get(self.url), 'data-autosave="local"')

    def test_the_suggestions_are_the_ones_in_the_admin(self):
        lead(self.user, event=self.event)
        seeded = list(ReportPrompt.objects.values_list('text', flat=True))
        self.assertEqual(len(seeded), 3)
        ReportPrompt.objects.create(text='Anything about the {{ venue }}?', order=1)
        ReportPrompt.objects.filter(text=seeded[0]).delete()
        page = self.client.get(self.url)
        self.assertNotContains(page, seeded[0])
        self.assertContains(page, seeded[1])
        # Braces are shown as typed, never read as a template
        self.assertContains(page, '<li>Anything about the {{ venue }}?</li>')

    def test_one_page_and_one_button_for_officers_too(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('add_event_report', 'change_ccreport', 'view_event_reports', 'view_events')))
        event_page, add = reverse('events:detail', args=[self.event.pk]), reverse('events:reports:new', args=[self.event.pk])
        # Not a chief: Add report, which is your own page until yours is in, asking whose it is
        self.assertContains(self.client.get(event_page), 'Add report')
        self.assertNotContains(self.client.get(event_page), 'Write report')
        self.assertRedirects(self.client.get(add), self.url)
        self.assertContains(self.client.get(self.url), 'Whose report')
        # A chief who is an officer sees one button too
        lead(self.user, event=self.event)
        self.assertContains(self.client.get(event_page), 'Write report')
        self.assertNotContains(self.client.get(event_page), 'Add report')
        self.client.post(self.url, {'report': WORDS})
        self.assertContains(self.client.get(event_page), 'Add report')
        # Once yours is in, Add report is a new one in someone else's name
        self.assertContains(self.client.get(add), 'Add report')
        self.assertContains(self.client.post(add, {'report': WORDS}), 'This field is required')
        chief = person()
        self.client.post(add, {'report': WORDS + ' Sent by email.', 'crew_chief': chief.pk})
        theirs = CCReport.objects.get(crew_chief=chief)
        self.assertFalse(theirs.draft)
        # Nobody gets two
        self.assertNotContains(self.client.get(add), 'data-typed')
        refused = self.client.post(add, {'report': WORDS, 'crew_chief': chief.pk})
        self.assertContains(refused, 'already has a report')
        self.assertContains(refused, 'data-typed')  # the script knows what is in the box isn't saved
        # Theirs is changed on the same page, and never as a draft
        edit = reverse('events:reports:edit', args=[self.event.pk, theirs.pk])
        self.assertContains(self.client.get(edit), 'data-autosave="local"')
        # A report already handed in keeps its author
        self.assertNotContains(self.client.get(edit), 'Whose report')
        self.assertNotContains(self.client.get(self.url), 'Whose report')
        self.assertEqual(self.client.post(edit, {'autosave': 1, 'report': 'Half a thought'}).status_code, 409)
        self.client.post(edit, {'report': WORDS + ' Changed.', 'crew_chief': self.user.pk})
        self.assertEqual((CCReport.objects.get(pk=theirs.pk).report, CCReport.objects.get(pk=theirs.pk).crew_chief),
                         (WORDS + ' Changed.', chief))

    def test_a_draft_handed_in_for_someone_else_is_theirs(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('add_event_report', 'view_events')))
        self.client.post(self.url, {'autosave': 1, 'report': 'Typed before picking a name'})
        chief = person()
        CCReport.objects.create(event=self.event, crew_chief=chief, report='Their old unfinished draft', draft=True)
        # Once a name is picked the page stops drafting
        self.assertEqual(self.client.post(self.url, {'autosave': 1, 'report': 'More', 'crew_chief': chief.pk}).status_code,
                         409)
        self.client.post(self.url, {'report': WORDS, 'crew_chief': chief.pk})
        self.assertEqual([(r.crew_chief, r.report, r.draft) for r in CCReport.objects.all()], [(chief, WORDS, False)])

    def test_a_report_is_taken_however_long_ago_the_event_closed(self):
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
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('change_ccreport', 'view_events')))
        report = CCReportFactory.create(event=self.event, crew_chief=person(), report=WORDS)
        self.assertOk(self.client.get(reverse('events:reports:edit', args=[self.event.pk, report.pk])))
        self.assertEqual(self.client.get(reverse('events:reports:edit', args=[over().pk, report.pk])).status_code, 404)
        CCReport.objects.update(draft=True)
        self.assertEqual(self.client.get(reverse('events:reports:edit', args=[self.event.pk, report.pk])).status_code, 404)

    def test_two_reports_by_one_person_on_an_event_both_stay(self):
        first, second = (CCReportFactory.create(event=self.event, crew_chief=self.user, report=WORDS) for _ in range(2))
        edit = [reverse('events:reports:edit', args=[self.event.pk, report.pk]) for report in (first, second)]
        self.assertRedirects(self.client.get(edit[0]), self.url)
        self.assertEqual(self.client.post(edit[1], {'report': WORDS + ' Twice.'}).status_code, 302)
        self.assertEqual(list(CCReport.objects.order_by('pk').values_list('pk', 'report')),
                         [(first.pk, WORDS), (second.pk, WORDS + ' Twice.')])

    def test_officers_pages_open_only_on_events_they_can_see(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'add_event_report', 'change_ccreport', 'delete_ccreport', 'view_events')))
        report = CCReportFactory.create(event=self.event, crew_chief=person(), report=WORDS)
        pages = [self.url, reverse('events:note', args=[self.event.pk]), reverse('events:reports:new', args=[self.event.pk]),
                 *(reverse('events:reports:' + name, args=[self.event.pk, report.pk]) for name in ('edit', 'remove'))]
        for page in pages:
            self.assertOk(self.client.get(page, follow=True))
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='officers')
        for page in pages:
            self.assertEqual(self.client.get(page).status_code, 403, page)

    def test_the_crew_write_crew_notes_and_only_the_author_changes_one(self):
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

    def test_reminders_go_once_on_each_reminder_day(self):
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
        self.assertIn("Your CC report for", mail.outbox[0].body)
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

    def test_old_reports_and_more_of_them_ask_no_more(self):
        """ The job reads what is owed since its last day of reminders, in the same few queries however much that is. """
        since = timezone.localdate() - 29 * DAY

        def owed():
            with CaptureQueriesContext(connection) as queries:
                found = list(jobs._owed(since))
            return len(queries), len(found)

        def add(many):
            for _ in range(many):
                lead(person(), event=over(2))
                lead(person(), event=over(200))
        add(2)
        asked, found = owed()
        add(3)
        self.assertEqual((found, owed()), (2, (asked, 5)))


class ReminderWithNoWayToGoTests(TestCase):
    """Slack is off in the tests, so nobody is on it unless the test says so."""

    def setUp(self):
        self.chief = person(email='cc@example.com')
        self.event = over()
        crew_row(tier='chief', person=self.chief, event=self.event)
        mail.outbox = []

    def wants(self, ways):
        UserPreferences.objects.update_or_create(user=self.chief, defaults={'cc_report_reminders': ways})

    def test_slack_alone_and_not_on_slack_is_emailed(self):
        self.wants('slack')
        self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual([m.to for m in mail.outbox], [['cc@example.com']])

    def test_slack_alone_not_on_slack_and_no_email_is_not_called_sent(self):
        self.wants('slack')
        type(self.chief).objects.filter(pk=self.chief.pk).update(email='')
        self.chief.refresh_from_db()
        with self.assertRaises(reminders.Unreachable):
            reminders.remind(self.chief, event=self.event)
        self.assertEqual((ReportReminder.objects.count(), mail.outbox), (0, []))

    def test_slack_alone_and_on_slack_gets_no_email(self):
        self.wants('slack')
        with mock.patch('slack.api.lookup_user', return_value='U1'), \
                mock.patch('slack.api.slack_post', return_value={'ok': True}) as post:
            self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual((post.call_count, mail.outbox), (1, []))

    def test_both_ways_send_one_email(self):
        self.wants('all')
        self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual(len(mail.outbox), 1)

    def test_slack_failing_after_the_email_went_does_not_send_it_again(self):
        self.wants('all')
        with mock.patch('events.reminders.slack', side_effect=ValueError), self.assertLogs('events.reminders', 'ERROR'):
            self.assertEqual([jobs.report_reminders(), jobs.report_reminders()], ['1 reminder sent.', ''])
        self.assertEqual(len(mail.outbox), 1)

    def test_nobody_to_send_to_is_said_and_tried_again(self):
        get_user_model().objects.filter(pk=self.chief.pk).update(email='')
        self.chief.refresh_from_db()
        with self.assertRaises(reminders.Unreachable):
            reminders.remind(self.chief, event=self.event)
        self.assertFalse(ReportReminder.objects.exists())

    def test_the_job_goes_on_past_them_and_counts_only_what_went(self):
        get_user_model().objects.filter(pk=self.chief.pk).update(email='')
        crew_row(tier='chief', person=person(email='other@example.com'), event=self.event)
        self.assertEqual(jobs.report_reminders(), '1 reminder sent.')
        self.assertEqual([message.to for message in mail.outbox], [['other@example.com']])


class FactoryTests(TestCase):
    def test_a_report_made_with_no_event_gets_one(self):
        self.assertIsNotNone(CCReportFactory.create().event.pk)
