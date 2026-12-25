"""People changing places, at the edges: a position given to someone else in the admin, an officer whose account is
deactivated, a new associate with no email, a check-in with no hours, and a class year typed on the last evening
of the year. Every name here is invented."""
import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import Category, EventKind, Hours
from events.tests.generators import Event2019Factory
from meetings.models import Meeting, MeetingType
from projection.models import PITLevel

from .membership import membership_changes
from .models import MembershipSettings, Officer, ProfilePhoto

User = get_user_model()


class PositionInTheAdminTests(ViewTestCase):
    """The club's website shows a position's photo beside the name of whoever holds it."""

    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        self.old, self.new = (User.objects.create(username=name, first_name=name, last_name='Example')
                              for name in ('old', 'new'))
        self.photo = ProfilePhoto.objects.create(officer=self.old, img='officers/old.jpg')
        self.position = Officer.objects.create(title='Example Officer', user=self.old, img=self.photo)

    def save(self, user, img):
        page = self.client.post(reverse('admin:accounts_officer_change', args=[self.position.pk]), {
            'title': 'Example Officer', 'user': getattr(user, 'pk', ''), 'img': getattr(img, 'pk', ''),
            'stands_in_for': '', 'order': 100})
        self.assertEqual(page.status_code, 302)
        self.position.refresh_from_db()
        return self.position.user, self.position.img

    def test_a_new_holder_never_shows_the_last_ones_photo(self):
        self.assertEqual(self.save(self.old, self.photo), (self.old, self.photo))  # nothing changed
        self.assertEqual(self.save(self.new, self.photo), (self.new, None))
        self.assertEqual(self.save(self.old, None), (self.old, self.photo))  # their own, without picking it
        self.assertEqual(self.save(None, self.photo), (None, None))

    def test_a_photo_picked_with_the_holder_is_kept(self):
        self.assertEqual(self.save(self.new, None), (self.new, None))
        theirs = ProfilePhoto.objects.create(officer=self.new, img='officers/new.jpg')
        self.assertEqual(self.save(self.old, theirs), (self.old, theirs))

    def test_a_deactivated_officer_does_no_job(self):
        stand_in = Officer.objects.create(title='Example Interim', user=self.new, stands_in_for=self.position)
        self.assertEqual(self.position.acting(), self.new)
        User.objects.filter(pk=self.new.pk).update(is_active=False)
        self.assertEqual((self.position.acting(), Officer.objects.get(pk=stand_in.pk).acting()), (self.old, None))
        User.objects.filter(pk=self.old.pk).update(is_active=False)
        self.assertIsNone(Officer.objects.get(pk=self.position.pk).acting())


class NewAssociateTests(ViewTestCase):
    def test_someone_with_no_email_is_not_said_to_be_welcomed(self):
        associate, _ = (Group.objects.get_or_create(name=name)[0] for name in ('Associate', 'Officer'))
        associate.user_set.add(self.user)  # the form offers groups only to a member
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=[
            'change_membership', 'view_user', 'change_user']))
        person = User.objects.create(username='example', first_name='Pat', last_name='Example')
        User.objects.filter(pk=person.pk).update(email='')
        page = self.client.post(reverse('accounts:update', args=[person.pk]), {
            'username': 'example', 'first_name': 'Pat', 'last_name': 'Example', 'email': '', 'groups': [associate.pk]}, follow=True)
        self.assertContains(page, 'Pat Example has no email, so no welcome email was sent.')
        self.assertNotContains(page, 'Welcome email sent.')
        self.assertEqual((mail.outbox, list(person.groups.all())), ([], [associate]))


class EmptyHoursTests(ViewTestCase):
    def test_a_row_with_no_hours_in_it_is_no_work(self):
        """Five events and three meetings make an associate active; a check-in with no hours isn't an event worked."""
        now = timezone.now()
        level = PITLevel.objects.update_or_create(name_short='P1', defaults={'name_long': 'PIT 1', 'ordering': 1})[0]
        MembershipSettings.objects.update_or_create(pk=1, defaults={'activation_level': level})
        Category.objects.update(required_for_activation=False)
        associate = User.objects.create(username='example', first_name='Pat', last_name='Example')
        associate.groups.add(Group.objects.get_or_create(name='Associate')[0])
        kind = MeetingType.objects.create(name='Example')
        for _ in range(3):
            Meeting.objects.create(datetime=now, meeting_type=kind).attendance.add(associate)
        rows = [Hours.objects.create(event=Event2019Factory.create(datetime_start=now, datetime_end=now), user=associate,
                                     hours=2) for _ in range(5)]
        self.assertEqual(membership_changes()['members_waiting_on_pit'], [associate])
        newcomer = User.objects.create(username='newcomer', first_name='New', last_name='Example')
        theirs = Hours.objects.create(event=rows[0].event, user=newcomer, hours=1)
        self.assertEqual(list(membership_changes()['members_to_associate']), [newcomer])
        Hours.objects.filter(pk__in=[rows[0].pk, theirs.pk]).update(hours=None)
        changes = membership_changes()
        self.assertEqual((changes['members_waiting_on_pit'], list(changes['members_to_associate'])), ([], []))

    def test_an_event_of_a_kind_that_does_not_count_for_activity_keeps_nobody_active(self):
        now = timezone.now()
        member = User.objects.create(username='example', first_name='Pat', last_name='Example')
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        for _ in range(4):
            Hours.objects.create(event=Event2019Factory.create(datetime_start=now, datetime_end=now), user=member, hours=2)
        self.assertNotIn(member, membership_changes()['members_to_deactivate'])
        EventKind.objects.update(counts_for_activity=False)
        self.assertIn(member, membership_changes()['members_to_deactivate'])


class ClassYearTests(ViewTestCase):
    def test_the_furthest_year_goes_by_the_clock_on_the_wall(self):
        """At 8 in the evening on December 31 it is already next year in UTC."""
        with mock.patch('django.utils.timezone.now', return_value=datetime.datetime(
                2031, 1, 1, 1, tzinfo=datetime.timezone.utc)):
            User(username='example', class_year=2036).clean()
            with self.assertRaises(ValidationError):
                User(username='example', class_year=2037).clean()
