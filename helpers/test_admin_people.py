"""The admin's lists for people, trainings, meetings, projection, card access, laptops and what the whole site shares:
they are found, hold their queries as they grow, go back to an old version, and don't lose what should stay."""
import datetime
from itertools import count

from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from access.models import Access, AccessLevel, AccessReason, AccessRequest, RequestLine, TempIDRequest
from accounts.models import Officer, Radio, User
from data.models import HomeSection, JobRun, Notification, QuickLink, ResizedRedirect
from devices.models import Laptop
from emails.models import Letter
from events.models import Hours, Term
from events.tests.generators import CCReportFactory, Event2019Factory, LocationFactory, UserFactory
from meetings.models import (AnnounceSend, CCNoticeSend, Meeting, MeetingAnnounce, MeetingType, MtgAttachment,
                             TargetEmailList, TermMeeting)
from members.models import Trainee, Training, TrainingType
from projection.models import FilmShowing, Night, PitInstance, PITLevel, PitRequest, Projectionist

from .test_undo import GoesBack, saved

DAY = datetime.date(2026, 9, 15)


def page_of(model, name='changelist', *args):
    return reverse('admin:%s_%s_%s' % (model._meta.app_label, model._meta.model_name, name), args=args)


class People(GoesBack):
    """Makes one row of each kind, its number told apart by ``n``."""

    def setUp(self):
        super().setUp()
        self.number = count(1)
        self.type, _ = MeetingType.objects.get_or_create(name='Example meeting')
        self.list = TargetEmailList.objects.create(name='Example list', email='list@example.com')
        self.level = PITLevel.objects.create(name_short='X1', name_long='Example PIT', ordering=1)
        self.training_type = TrainingType.objects.create(name='Example lift', description='Lifts')
        self.access_level = AccessLevel.objects.create(name='Example level', short_name='Example')

    def person(self, n):
        return UserFactory.create(first_name='Pat', last_name='Example%d' % n)

    def meeting(self, n):
        return Meeting.objects.create(meeting_type=self.type, location=LocationFactory.create(),
                                      datetime=timezone.now() + datetime.timedelta(days=n))

    def notice(self, n):
        return MeetingAnnounce.objects.create(meeting=self.meeting(n), subject='Notice %d' % n, message='x',
                                              email_to=self.list)

    def projectionist(self, n):
        made = Projectionist.objects.create(user=self.person(n))
        PitInstance.objects.create(projectionist=made, pit_level=self.level, created_on=DAY)
        return made

    def access(self, n):
        return Access.objects.create(person=self.person(n), level=self.access_level)

    def request(self, n):
        made = AccessRequest.objects.create(made_by=self.person(n), file='access-requests/x')
        RequestLine.objects.create(request=made, access=self.access(n))

    def training(self, n):
        made = Training.objects.create(training_type=self.training_type, date=DAY, trainer=self.person(n),
                                       recorded_by=self.user)
        for _ in range(n % 3 + 1):
            Trainee.objects.create(training=made, person=self.person(n))
        return made

    def in_a_group(self, n):
        self.person(n).groups.add(Group.objects.create(name='Example %d' % n))

    def term_meeting(self, n):
        term = Term.objects.create(term='A', year=2100 + n, classes_start=datetime.date(2100 + n, 8, 25),
                                   classes_end=datetime.date(2100 + n, 10, 14))
        TermMeeting.objects.create(term=term, meeting_type=self.type, day=1, start=datetime.time(17),
                                   end=datetime.time(18), location=LocationFactory.create())


class ListTests(People):
    def test_lists_ask_no_more_as_they_grow(self):
        for model, make in (
                (User, self.in_a_group), (Group, self.in_a_group),
                (Officer, lambda n: Officer.objects.create(title='Example', user=self.person(n), stands_in_for=(
                    Officer.objects.create(title='Stood in for')))),
                (Training, self.training), (Meeting, self.meeting), (MeetingAnnounce, self.notice),
                (AnnounceSend, lambda n: AnnounceSend.objects.create(announce=self.notice(n))),
                (CCNoticeSend, lambda n: CCNoticeSend.objects.create(meeting=self.meeting(n), email_to=self.list)),
                (MtgAttachment, lambda n: MtgAttachment.objects.create(
                    meeting=self.meeting(n), name='File', file='x.pdf', author=self.person(n))),
                (TermMeeting, self.term_meeting), (Projectionist, self.projectionist), (PitInstance, self.projectionist),
                (PitRequest, lambda n: PitRequest.objects.create(projectionist=self.projectionist(n), level=self.level)),
                (Access, self.access), (AccessRequest, self.request),
                (TempIDRequest, lambda n: TempIDRequest.objects.create(
                    person=self.person(n), asked_by=self.user, starts=DAY, ends=DAY)),
                (Letter, lambda n: Letter.objects.create(key='example-%d' % n, subject='x', body='x',
                                                         changed_by=self.person(n)))):
            with self.subTest(model=model.__name__):
                self.assertQueriesHold(page_of(model), lambda rows: [make(next(self.number)) for _ in range(rows)])

    def test_every_list_finds_by_what_is_typed(self):
        person = self.person(1)
        User.objects.filter(pk=person.pk).update(nickname='Zed', student_id=987654321)
        meeting = Meeting.objects.create(meeting_type=self.type, datetime=datetime.datetime(
            2031, 3, 4, 17, tzinfo=datetime.timezone.utc))
        ring = Radio.objects.create(name='Spare 9', owner=person)
        for model, typed, row in (
                (User, 'zed', person), (User, '987654321', person), (Meeting, '2031-03', meeting), (Meeting, 'example', meeting),
                (Radio, 'pat example1', ring),
                (Training, 'pat', self.training(1)), (TrainingType, 'lifts', self.training_type),
                (PITLevel, 'x1', self.level), (Laptop, 'cart', Laptop.objects.create(name='Example', description='On the cart')),
                (ResizedRedirect, 'old', ResizedRedirect.objects.create(site_id=1, old_path='/old/', new_path='/new/'))):
            with self.subTest(model=model.__name__, typed=typed):
                self.assertIn(row, self.client.get(page_of(model), {'q': typed}).context['cl'].result_list)

    def test_a_name_is_typed_and_not_a_number(self):
        person = self.person(1)
        self.person(2)
        self.meeting(1)
        for model, field, typed, found in ((Officer, 'user', 'example1', str(person)),
                                           (MtgAttachment, 'meeting', 'example meeting', 'Example meeting Meeting on'),
                                           (QuickLink, 'groups', 'exam', 'Example group'),
                                           (User, 'groups', 'exam', 'Example group')):
            Group.objects.get_or_create(name='Example group')
            with self.subTest(model=model.__name__):
                answer = self.client.get(reverse('admin:autocomplete'), {
                    'app_label': model._meta.app_label, 'model_name': model._meta.model_name, 'field_name': field,
                    'term': typed}).json()['results']
                self.assertEqual(len(answer), 1)
                self.assertIn(found, answer[0]['text'])

    def test_what_is_picked_from_asks_no_more_as_it_grows(self):
        for model, field, make in ((RequestLine, 'access', self.access), (MtgAttachment, 'meeting', self.meeting),
                                   (PitRequest, 'projectionist', self.projectionist)):
            with self.subTest(model=model.__name__):
                self.assertQueriesHold(
                    '%s?app_label=%s&model_name=%s&field_name=%s' % (
                        reverse('admin:autocomplete'), model._meta.app_label, model._meta.model_name, field),
                    lambda rows: [make(next(self.number)) for _ in range(rows)])

    def test_orders_and_ticks_change_in_the_list(self):
        for row, box, value in ((self.level, 'ordering', 7), (self.access_level, 'order', 7),
                                (AccessReason.objects.create(name='Example', month=5, day=31), 'order', 7),
                                (Officer.objects.create(title='Example'), 'order', 7),
                                (Laptop.objects.create(name='Example'), 'retired', True)):
            model = type(row)
            with self.subTest(model=model.__name__):
                rows = self.client.get(page_of(model)).context['cl'].result_list
                data = {'form-TOTAL_FORMS': len(rows), 'form-INITIAL_FORMS': len(rows), '_save': 'Save'}
                for number, each in enumerate(rows):
                    now = value if each == row else getattr(each, box)
                    data.update({'form-%d-id' % number: each.pk}, **(
                        {} if now is False else {'form-%d-%s' % (number, box): 'on' if now is True else now}))
                self.assertOk(self.client.post(page_of(model), data), 302)
                row.refresh_from_db()
                self.assertEqual(getattr(row, box), value)

    def test_only_one_mailing_list_is_the_default(self):
        TargetEmailList.objects.update(is_default=False)
        other = TargetEmailList.objects.create(name='Other', email='other@example.com', is_default=True)
        self.client.post(page_of(TargetEmailList, 'change', self.list.pk), {
            'name': 'Example list', 'email': 'list@example.com', 'is_default': 'on'})
        other.refresh_from_db()
        self.assertEqual(list(TargetEmailList.objects.filter(is_default=True)), [self.list])

    def test_a_letter_leads_to_its_own_page(self):
        self.assertContains(self.client.get(page_of(Letter)), reverse('emails:letter-edit', args=['welcome']))

    def test_a_redirect_starts_on_this_site(self):
        self.assertEqual(self.client.get(page_of(ResizedRedirect, 'add')).context['adminform'].form['site'].value(), 1)


class HistoryTests(People):
    def test_every_list_people_edit_goes_back(self):
        """Undone, a row is as it was, and nothing that hung from it is gone."""
        group = Group.objects.create(name='Example group')
        film = FilmShowing.objects.create(title='Example film')
        rows = [
            (group, 'name'), (Officer.objects.create(title='Example', user=self.person(1)), 'title'),
            (Radio.objects.create(name='Spare 9'), 'name'), (self.training_type, 'description'), (self.type, 'public_name'),
            (self.list, 'name'), (self.level, 'name_long'), (self.projectionist(2), 'license_number'), (film, 'title'),
            (self.access_level, 'short_name'), (AccessReason.objects.create(name='Example', month=5, day=31), 'name'),
            (QuickLink.objects.create(name='Example', url='/db/'), 'name'),
            (Notification.objects.create(title='Example', message='x', format='alert', type='info', target='All',
                                         expires=timezone.now()), 'title'),
            (ResizedRedirect.objects.create(site_id=1, old_path='/old/', new_path='/new/'), 'new_path')]
        group.permissions.add(Permission.objects.get(codename='view_letter'))
        Night.objects.create(film_showing=film, event=Event2019Factory.create())
        self.person(3).groups.add(group)
        self.training(4)
        self.meeting(5)
        for row, field in rows:
            with self.subTest(model=type(row).__name__):
                version, was = saved(row), getattr(row, field)
                kept = self.hanging(row)
                type(row).objects.filter(pk=row.pk).update(**{field: 'Changed'})
                self.assertEqual(self.go_back(version), '')
                row.refresh_from_db()
                self.assertEqual((getattr(row, field) or '', self.hanging(row)), (was or '', kept))
        self.assertEqual(group.permissions.count(), 1)

    @staticmethod
    def hanging(row):
        """How many rows point at this one, by their table."""
        return {link.get_accessor_name() or link.related_model.__name__: link.related_model._base_manager.filter(
            **{link.field.name: row.pk}).count() for link in row._meta.related_objects}

    def test_a_home_section_goes_back(self):
        section = HomeSection.objects.get_or_create(key='term')[0]
        section.groups.add(Group.objects.create(name='Example group'))
        version = saved(section)
        HomeSection.objects.filter(pk=section.pk).update(active=False)
        section.groups.clear()
        self.assertEqual(self.go_back(version), '')
        section.refresh_from_db()
        self.assertEqual((section.active, section.groups.count()), (True, 1))

    def test_a_training_goes_back_with_its_people_for_whoever_reads_their_notes(self):
        training = self.training(1)
        trainee = training.trainees.first()
        Trainee.objects.filter(pk=trainee.pk).update(notes='As it was')
        trainee.refresh_from_db()
        version = saved(training, trainee)
        Trainee.objects.filter(pk=trainee.pk).update(notes='Changed')
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_training', 'change_training')))
        self.assertIn('notes you may not read', self.go_back(version))
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.go_back(version), '')
        trainee.refresh_from_db()
        self.assertEqual((trainee.notes, training.trainees.count()), ('As it was', 2))

    def test_people_and_laptops_keep_no_old_versions(self):
        """They would hold passwords, and what a person took down."""
        import reversion
        self.assertFalse(reversion.is_registered(User) or reversion.is_registered(Laptop)
                         or reversion.is_registered(Meeting))


class LogTests(People):
    def test_logs_are_only_read(self):
        for row in (self.notice(1), AnnounceSend.objects.create(announce=self.notice(2)),
                    CCNoticeSend.objects.create(meeting=self.meeting(3), email_to=self.list),
                    JobRun.objects.create(name='example')):
            with self.subTest(model=type(row).__name__):
                self.assertOk(self.client.get(page_of(type(row), 'change', row.pk)))
                self.assertOk(self.client.post(page_of(type(row), 'change', row.pk), {}), 403)
                self.assertOk(self.client.get(page_of(type(row), 'add')), 403)
                self.assertOk(self.client.post(page_of(type(row), 'delete', row.pk), {'post': 'yes'}), 403)

    def test_a_meeting_is_deleted_with_its_notices(self):
        send = AnnounceSend.objects.create(announce=self.notice(1))
        self.client.post(page_of(Meeting, 'delete', send.announce.meeting_id), {'post': 'yes'})
        self.assertFalse(AnnounceSend.objects.filter(pk=send.pk).exists())


class PersonTests(People):
    def test_someone_who_crewed_is_deactivated_and_not_deleted(self):
        event = Event2019Factory.create()
        worked, chiefed, reported, nobody = (self.person(n) for n in range(4))
        Hours.objects.create(event=event, user=worked, hours=2)
        event.positions.create(person=chiefed, tier='chief')
        CCReportFactory.create(event=event, crew_chief=reported)
        for person in (worked, chiefed, reported):
            self.assertContains(self.client.get(page_of(User, 'change', person.pk)), 'Not possible. %s has crewed' % person)
            url = page_of(User, 'delete', person.pk)
            self.assertContains(self.client.get(url), '%s has crewed' % person)
            self.client.post(url, {'post': 'yes'})
        self.client.post(page_of(User), {'action': 'delete_selected', 'post': 'yes',
                                         '_selected_action': [worked.pk, chiefed.pk, nobody.pk]})
        self.assertEqual(User.objects.filter(pk__in=[p.pk for p in (worked, chiefed, reported, nobody)]).count(), 4)
        self.assertContains(self.client.get(page_of(User, 'change', nobody.pk)), 'Possible: they have never crewed')
        self.client.post(page_of(User, 'delete', nobody.pk), {'post': 'yes'})
        self.assertFalse(User.objects.filter(pk=nobody.pk).exists())

    def test_the_view_on_site_link_is_their_profile(self):
        self.assertContains(self.client.get(page_of(User, 'change', self.user.pk)),
                            'href="%s"' % reverse('accounts:detail', args=[self.user.pk]))

    def test_whoever_may_not_list_people_still_types_who_came(self):
        meeting = self.meeting(1)
        meeting.attendance.add(self.person(1))
        self.assertContains(self.client.get(page_of(Meeting, 'change', meeting.pk)), 'admin-autocomplete')
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_meeting', 'change_meeting')))
        page = self.client.get(page_of(Meeting, 'change', meeting.pk))
        self.assertNotContains(page, 'class="admin-autocomplete"')
        self.assertContains(page, 'name="attendance" value="%d"' % meeting.attendance.get().pk)

    def test_forms_ask_no_more_as_rows_hang_from_them(self):
        made, training = AccessRequest.objects.create(made_by=self.user, file='access-requests/x'), self.training(1)

        def asked(url):
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(url))
            return len(queries)
        for url, add in ((page_of(AccessRequest, 'change', made.pk),
                          lambda n: RequestLine.objects.create(request=made, access=self.access(n))),
                         (page_of(Training, 'change', training.pk),
                          lambda n: Trainee.objects.create(training=training, person=self.person(n)))):
            add(next(self.number))
            asked(url)
            before = asked(url)
            for _ in range(3):
                add(next(self.number))
            # What is left for each row is the name already picked in its box
            self.assertLessEqual(asked(url) - before, 3)
