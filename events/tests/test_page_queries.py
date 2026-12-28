"""Tests that the events pages ask the database no more as their lists grow: the pages, forms and files that had no such
test beside their other tests. Each makes two rows, counts, makes three more and counts again."""
import datetime
import itertools

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from ..models import (Category, CrewAttendanceRecord, CrewCall, CrewNote, CrewSignup, Document, EventArbitrary, EventAttachment,
                      EventGroup, EventKind, Hours, Location, Pricelist, Program, PullItem,
                      SurveyAnswer, SurveyQuestion, SurveyResponse)
from .. import calls
from ..states import State
from .generators import (Event2019Factory, EventFactory, LeadFactory, OrgFactory, ServiceFactory,
                         ServiceInstanceFactory, UserFactory, crew_row)

HOUR = datetime.timedelta(hours=1)
DAY = datetime.timedelta(days=1)
NAMES = itertools.count(1)


def org(**values):
    """A client with a name of its own: the factory's made-up company names can come up twice."""
    return OrgFactory.create(name='Client %d' % next(NAMES), **values)


def person():
    """Someone with no permissions of their own, as most people on a crew are."""
    return UserFactory.create(is_superuser=False)


class GrowingPages(ViewTestCase):
    """What the tests below share: a department, a price list, and events that are coming up or over."""

    def setUp(self):
        super().setUp()
        self.sound = Category.objects.create(name='Sound')
        self.prices = Pricelist.objects.create(name='FY27')

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def coming(self, **values):
        start = timezone.now() + 2 * DAY
        return Event2019Factory.create(state=State.CONFIRMED, datetime_start=start, datetime_end=start + 2 * HOUR,
                                       pricelist=self.prices, **values)

    def over(self, **values):
        start = timezone.now() - 3 * DAY
        return Event2019Factory.create(state=State.HAPPENED, datetime_start=start, datetime_end=start + 2 * HOUR,
                                       pricelist=self.prices, **values)

    def book(self, event):
        return ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=self.sound))


class OneEventsRows(GrowingPages):
    """Pages about one event, as what hangs off it grows."""

    def test_a_chiefs_crew_hours(self):
        event = self.over()
        LeadFactory.create(event=event, crew_chief=self.user)

        def add(count):
            for _ in range(count):
                Hours.objects.create(event=event, user=person(), category=self.sound, hours=2)
        self.assertQueriesHold(reverse('my:hours-list', args=[event.pk]), add)

    def test_the_calendar_file_names_every_chief_and_department(self):
        self.allow('view_events')
        event = self.coming()

        def add(count):
            for _ in range(count):
                LeadFactory.create(event=event, crew_chief=person(), departments=[self.sound])
                event.org.add(org())
        self.assertQueriesHold(reverse('events:ics', args=[event.pk]), add)
        self.assertContains(self.client.get(reverse('events:ics', args=[event.pk])), '[Sound]')

    def test_the_page_that_makes_a_quote(self):
        self.allow('view_events', 'send_event_documents', 'view_event_billing')
        event = self.coming()
        self.assertQueriesHold(reverse('events:make-document', args=['quote', event.pk]), lambda count: [
            self.book(event) for _ in range(count)])

    def test_the_event_page_for_a_member_and_for_someone_who_sees_everything(self):
        event = self.over()
        setup = event.occurrences.create(name='Setup', start=event.datetime_start - HOUR, end=event.datetime_start)

        def add(count):
            for _ in range(count):
                helper, stagehand = person(), person()
                crew_row(event=event, person=helper, departments=[self.sound]).occurrences.add(setup)
                Hours.objects.create(event=event, user=helper, category=self.sound, hours=2)
                CrewSignup.objects.create(event=event, person=stagehand).occurrences.add(setup)
                CrewAttendanceRecord.objects.create(user=stagehand, event=event, checkin=event.datetime_start)
                CrewAttendanceRecord.objects.create(user=person(), event=event, checkin=event.datetime_start,
                                                    checkout=event.datetime_end, active=False)
                CrewNote.objects.create(event=event, author=helper, text='Bring more tape')
                EventAttachment.objects.create(event=event, attachment=SimpleUploadedFile('plot.txt', b'plot'),
                                               uploaded_by=helper)
                EventArbitrary.objects.create(event=event, key_name='Tape', key_value=5)
                PullItem.objects.create(event=event, item='Speaker', source=event.location)
                event.occurrences.create(name='Strike', start=event.datetime_end, end=event.datetime_end + HOUR)
                event.org.add(org())
        self.allow('view_events')
        self.assertQueriesHold(event.get_absolute_url(), add)
        self.allow('view_event_reports', 'view_member')  # an active member
        self.assertQueriesHold(event.get_absolute_url(), add)
        self.user.is_superuser = True
        self.user.save()
        self.assertQueriesHold(event.get_absolute_url(), add)

    def test_the_edit_page_for_its_requester(self):
        """ Each field opens by a permission, and each asks whether they are one of a client's people. """
        event = self.coming(contact=self.user)
        self.assertQueriesHold(reverse('events:edit', args=[event.pk]), lambda count: [
            event.org.add(org()) for _ in range(count)])

    def test_the_forms_that_edit_an_events_lists(self):
        self.user.is_superuser = True
        self.user.save()
        event = self.coming()
        place = Location.objects.create(name='Shop', building=event.location.building, holds_equipment=True)

        def add(count):
            for _ in range(count):
                PullItem.objects.create(event=event, item='Speaker', source=place)
                event.occurrences.create(name='Setup', start=event.datetime_start - HOUR, end=event.datetime_start)
                EventArbitrary.objects.create(event=event, key_name='Tape', key_value=5)
                EventAttachment.objects.create(event=event, attachment=SimpleUploadedFile('plot.txt', b'plot'))
        for name in ('events:pull-list', 'events:occurrences', 'events:oneoffs', 'events:files'):
            with self.subTest(name):
                self.assertQueriesHold(reverse(name, args=[event.pk]), add)


class ListsOfEvents(GrowingPages):
    """Pages that list events, clients or groups."""

    def test_the_whole_list_and_the_upcoming_one(self):
        self.allow('view_events')

        def add(count):
            for _ in range(count):
                event = self.coming()
                event.org.add(org())
                LeadFactory.create(event=event, crew_chief=person(), departments=[self.sound])
                self.book(event)
                EventFactory.create(state=State.CLOSED).org.add(org())
        for status in ('all', 'upcoming'):
            with self.subTest(status):
                self.assertQueriesHold(reverse('events:list') + '?status=' + status, add)

    def test_the_clients(self):
        self.allow('view_org')
        self.assertQueriesHold(reverse('orgs:list'), lambda count: [
            org(user_in_charge=person()).associated_users.add(person()) for _ in range(count)])

    def test_my_events(self):
        mine = org(user_in_charge=self.user)

        def add(count):
            for _ in range(count):
                done, next_one = self.over(submitted_by=self.user), self.coming(contact=self.user)
                LeadFactory.create(event=done, crew_chief=self.user, departments=[self.sound])
                LeadFactory.create(event=next_one, crew_chief=self.user)
                Hours.objects.create(event=done, user=self.user, service=self.book(done).service, hours=2)
                done.org.add(mine)
                self.coming().org.add(org(user_in_charge=self.user))
        self.assertQueriesHold(reverse('my:events'), add)

    def test_my_calls_and_my_clients(self):
        def add(count):
            for _ in range(count):
                event = self.coming()
                crew_row(event=event, person=self.user, departments=[self.sound])
                CrewSignup.objects.create(event=self.coming(), person=self.user)
                org(user_in_charge=self.user)
                org().associated_users.add(self.user)
        for name in ('my:calls', 'my:orgs'):
            with self.subTest(name):
                self.assertQueriesHold(reverse(name), add)

    def test_crew_wanted(self):
        self.allow('view_events')

        def add(count):
            for _ in range(count):
                event = self.coming(kind=EventKind.for_purpose(EventKind.Purpose.DEFAULT))
                self.book(event)
                crew_row(event=event, departments=[self.sound])
                call = calls.start(self.user, CrewCall(title='A call', status=CrewCall.OPEN))
                calls.add(call, event=self.coming(kind=event.kind))
        self.assertQueriesHold(reverse('events:open-positions'), add)

    def test_the_public_list(self):
        self.client.logout()

        def add(count):
            for _ in range(count):
                event = self.coming()
                event.org.add(org())
                event.occurrences.create(name='Setup', start=event.datetime_start - HOUR, end=event.datetime_start)
                LeadFactory.create(event=event, crew_chief=person(), departments=[self.sound])
                self.book(event)
        self.assertQueriesHold(reverse('cal:list'), add)

    def test_the_survey_results(self):
        self.allow('view_events', 'view_posteventsurveyresults')
        question = SurveyQuestion.objects.filter(old_field='lighting_quality').first() or SurveyQuestion.objects.create(
            text='How was it?', area=SurveyQuestion.Area.choices[0][0])

        def add(count):
            for _ in range(count):
                response = SurveyResponse.objects.create(event=self.over(), person=person())
                SurveyAnswer.objects.create(response=response, question=question, score=3)
        self.assertQueriesHold(reverse('survey-dashboard'), add)

    def test_the_events_a_pull_list_can_be_copied_from(self):
        self.user.is_superuser = True
        self.user.save()
        event = self.coming()

        def add(count):
            for _ in range(count):
                source = self.over()
                for item in ('Speaker', 'Stand'):
                    PullItem.objects.create(event=source, item=item, source=source.location)
        self.assertQueriesHold(reverse('events:pull-list-copy', args=[event.pk]), add)


class ProgramsAndGroups(GrowingPages):
    def setUp(self):
        super().setUp()
        self.allow('view_events', 'edit_event_groups', 'view_event_billing', 'send_event_documents', 'assign_positions')
        self.program = Program.objects.create(name='Orientation')
        self.group = EventGroup.objects.create(name='Opening weekend', program=self.program)

    def show(self):
        event = self.coming(group=self.group, program=self.program)
        self.book(event)
        LeadFactory.create(event=event, crew_chief=person(), departments=[self.sound])
        return event

    def test_the_list_of_programs(self):
        def add(count):
            for _ in range(count):
                self.show()
                self.coming(program=Program.objects.create(name='Films'))
                self.coming(group=EventGroup.objects.create(name='On its own'))
        self.assertQueriesHold(reverse('events:programs'), add)

    def test_a_groups_page_and_its_quote(self):
        def add(count):
            for _ in range(count):
                self.show()
                crew_row(group=self.group, person=person(), departments=[self.sound])
        Document.objects.create(group=self.group, kind='quote', version=1, total=1, file='quote.pdf')
        for url in (self.group.get_absolute_url(), reverse('events:group-make-document', args=['quote', self.group.pk]),
                    reverse('events:group-add', args=[self.group.pk]),
                    reverse('events:group-positions', args=[self.group.pk])):
            with self.subTest(url):
                self.assertQueriesHold(url, add)
