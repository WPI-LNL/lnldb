"""Trainings: who sees and changes what, each person's own expiry, the record that counts, the trainer check, revoking
and restoring, and the CPD authorization page."""
from datetime import date, datetime, timedelta, timezone as dt_timezone
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.contrib.auth.models import Group, Permission
from data.tests.util import ViewTestCase
from accounts.models import Officer
from events.tests.generators import UserFactory
from django.urls.base import reverse
from django.utils.dateformat import format

from . import models



class TrainingTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user2 = UserFactory.create(password="123")
        self.training_type = models.TrainingType.objects.create(name="Truss Training", description="It's in the name")
        self.training = models.Training.objects.create(
            training_type=self.training_type, date=timezone.localdate(), trainer=self.user, recorded_by=self.user
        )
        self.trainee = models.Trainee.objects.create(training=self.training, person=self.user2)

    def test_the_admin_doesnt_list_everyone_for_each_trainee(self):
        self.user.is_superuser = True
        self.user.save()
        url = reverse('admin:members_training_change', args=[self.training.pk])

        def add(n):
            for _ in range(n):
                models.Trainee.objects.create(training=self.training, person=UserFactory.create(last_name='Extra'))

        def asked():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(url))
            return len(queries)
        add(2)
        asked()  # the first look fills Django's own caches
        two = asked()
        add(3)
        self.assertEqual(asked() - two, 3)  # one more for each trainee, the name in their box, and no more
        UserFactory.create(last_name='Nobody')
        page = self.client.get(url)
        self.assertNotContains(page, 'Nobody')  # people are picked by typing a name
        self.assertContains(page, '<option value="%d" selected>' % self.user.pk)
        self.assertQueriesHold(reverse('admin:members_training_changelist'), lambda n: [
            models.Training.objects.create(training_type=self.training_type, date=timezone.localdate(), trainer=self.user,
                                           recorded_by=self.user) for _ in range(n)])

    def test_a_sessions_type_changes_in_the_admin_and_not_on_the_site(self):
        lift = models.TrainingType.objects.create(name="Lift Training", description="Lifts")
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_training", "change_training")))
        url = reverse("members:training:session-edit", args=[self.training.pk])
        page = self.client.get(url)
        self.assertContains(page, "Truss Training")
        self.assertNotIn('training_type', page.context['form'].fields)
        self.client.post(url, {'training_type': lift.pk, 'date': self.training.date, 'trainer': str(self.user.pk),
                               'record_anyway': 'on', 'notes': 'Changed', 'save': 'Save'})
        self.training.refresh_from_db()
        self.assertEqual((self.training.training_type, self.training.notes), (self.training_type, 'Changed'))

        self.client.force_login(UserFactory.create(is_staff=True, is_superuser=True))
        self.client.post(reverse('admin:members_training_change', args=[self.training.pk]), {
            'training_type': lift.pk, 'date': self.training.date, 'trainer': '', 'trainees-TOTAL_FORMS': '0',
            'trainees-INITIAL_FORMS': '0'})
        self.training.refresh_from_db()
        self.assertEqual(self.training.training_type, lift)

    def test_why_and_notes_are_for_the_person_and_those_who_revoke_or_edit_notes(self):
        self.trainee.revoke(self.user, "Example reason")
        models.Trainee.objects.filter(pk=self.trainee.pk).update(notes="Example note")
        viewer = UserFactory.create(is_superuser=False)
        viewer.user_permissions.add(*Permission.objects.filter(codename__in=("view_training", "view_user")))
        session = reverse("members:training:session", args=[self.training.pk])
        profile = reverse("accounts:detail", args=[self.user2.pk])

        def reads(person):
            self.client.force_login(person)
            pages = [self.client.get(url) for url in (session, profile)]
            for page in pages:
                self.assertContains(page, "Revoked")
            return [text in page.content.decode() for page in pages for text in ("Example reason", "Example note")]
        self.assertEqual(reads(viewer), [False] * 4)
        type(self.user2).objects.filter(pk=self.user2.pk).update(is_superuser=False)
        self.user2.user_permissions.add(Permission.objects.get(codename="view_training"))
        self.assertEqual(reads(self.user2), [True] * 4)
        for codename in ("revoke_training", "edit_trainee_notes"):
            viewer.user_permissions.set(Permission.objects.filter(codename__in=("view_training", "view_user", codename)))
            self.assertEqual(reads(viewer), [True] * 4)

    def test_sessions_come_in_pages_and_the_search_reads_them_all(self):
        self.user.user_permissions.add(Permission.objects.get(codename="view_training"))
        url = reverse("members:training:sessions")
        lift = models.TrainingType.objects.create(name="Lift Training", description="Lifts")
        old = models.Training.objects.create(training_type=lift, date=date(2020, 3, 4), recorded_by=self.user)

        def add(n):
            models.Training.objects.bulk_create([models.Training(
                training_type=self.training_type, date=timezone.localdate(), trainer=self.user, recorded_by=self.user)
                for _ in range(n)])
        self.assertQueriesHold(url, add)
        add(50)
        page = self.client.get(url)
        self.assertEqual((len(page.context['sessions']), page.context['sessions'].paginator.num_pages), (50, 2))
        self.assertNotIn(old, page.context['sessions'])
        for words in ("lift", "mar 2020", "LIFT 4"):
            self.assertEqual(list(self.client.get(url, {'q': words}).context['sessions']), [old])
        self.assertContains(self.client.get(url, {'q': 'nothing like it'}), "No matches.")

    def test_more_sessions_and_more_people_authorized_ask_the_database_no_more(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_training', 'view_member')))
        models.TrainingType.objects.filter(pk=self.training_type.pk).update(authorizes_above_stage=True)

        def more(n):
            for _ in range(n):
                session = models.Training.objects.create(training_type=self.training_type, date=timezone.localdate(),
                                                         trainer=UserFactory.create(), recorded_by=self.user)
                models.Trainee.objects.create(training=session, person=UserFactory.create(password="123"))
        for name in ('members:training:sessions', 'members:authorization'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse(name), more)

    def test_the_expiry_day_itself_still_counts(self):
        # No expiry
        self.assertFalse(self.trainee.is_expired())

        # Expiry in the future, and expiry today, still count
        self.trainee.expiration_date = timezone.localdate() + timedelta(days=1)
        self.assertFalse(self.trainee.is_expired())
        self.trainee.expiration_date = timezone.localdate()
        self.assertFalse(self.trainee.is_expired())

        # Expiry in the past
        self.trainee.expiration_date = timezone.localdate() + timedelta(days=-1)
        self.assertTrue(self.trainee.is_expired())

    def test_expiry_is_per_person(self):
        # Expiring one person leaves the others in the same session valid, and the session's default is ignored
        other = models.Trainee.objects.create(training=self.training, person=self.user)
        self.trainee.expiration_date = timezone.localdate() + timedelta(days=-1)
        self.trainee.save()
        self.training.expiration_date = timezone.localdate() + timedelta(days=-30)
        self.training.save()
        self.assertFalse(self.trainee.is_valid())
        other.refresh_from_db()
        self.assertTrue(other.is_valid())

    def test_a_record_is_valid_until_it_expires_or_is_revoked(self):
        # Training should be valid if it hasn't been revoked and has not expired
        self.assertTrue(self.trainee.is_valid())

        self.trainee.expiration_date = timezone.localdate() + timedelta(days=-1)
        self.trainee.save()

        self.assertFalse(self.trainee.is_valid())

        self.trainee.expiration_date = timezone.localdate()
        self.trainee.save()
        self.trainee.revoked = True
        self.trainee.save()

        self.assertFalse(self.trainee.is_valid())

    def test_a_record_counted_from_its_session_until_it_expired_or_was_revoked(self):
        # Try date before training
        now = timezone.localdate()
        days_past_2 = now + timedelta(days=-2)
        days_future_2 = now + timedelta(days=2)
        self.assertFalse(self.trainee.was_valid_on(days_past_2))

        # Try date before expiration
        self.trainee.expiration_date = days_future_2
        self.trainee.save()

        self.assertTrue(self.trainee.was_valid_on(timezone.localdate()))

        # Try date after expiration
        self.assertFalse(self.trainee.was_valid_on(timezone.localdate() + timedelta(days=3)))

        # Check that if it was revoked it was valid on date before revocation
        self.trainee.revoked = True
        self.trainee.revoked_on = timezone.now() + timezone.timedelta(days=1)
        self.trainee.save()

        self.assertTrue(self.trainee.was_valid_on(timezone.localdate()))
        self.assertFalse(self.trainee.was_valid_on(timezone.localdate() + timezone.timedelta(days=1)))

        # The day here, not in UTC: revoked at 8:30 PM, it no longer counts that day
        self.trainee.training.date = date(2026, 12, 1)
        self.trainee.expiration_date = None
        self.trainee.revoked_on = datetime(2026, 12, 6, 1, 30, tzinfo=dt_timezone.utc)
        self.assertFalse(self.trainee.was_valid_on(date(2026, 12, 5)))
        self.assertTrue(self.trainee.was_valid_on(date(2026, 12, 4)))

    def second_session(self):
        """A Lift Training yesterday, for both people."""
        training_type2 = models.TrainingType.objects.create(name="Lift Training", description="Lifts!!!")
        training2 = models.Training.objects.create(
            training_type=training_type2, date=timezone.localdate() + timedelta(days=-1), trainer=self.user,
            recorded_by=self.user
        )
        models.Trainee.objects.create(training=training2, person=self.user)
        models.Trainee.objects.create(training=training2, person=self.user2)

    def test_the_training_list_needs_view_training_and_takes_no_post(self):
        self.second_session()
        # Check that the user has the proper permissions then make sure the page loads ok
        self.assertOk(self.client.get(reverse("members:training:list")), 403)

        permission = Permission.objects.get(codename="view_training")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("members:training:list")))

        # Check that POST requests are not permitted
        self.assertOk(self.client.post(reverse("members:training:list")), 405)

    def test_the_training_list_shows_active_members_or_everyone_with_their_own_expiry(self):
        self.second_session()
        self.user.user_permissions.add(Permission.objects.get(codename="view_training"))
        # Active members by default; ?who=all for everyone. Each cell shows the person's own expiry.
        self.trainee.expiration_date = timezone.localdate() + timedelta(days=200)
        self.trainee.save()
        url = reverse("members:training:list")
        self.assertNotContains(self.client.get(url), str(self.user2))
        self.user2.groups.add(Group.objects.get_or_create(name="Active")[0])
        resp = self.client.get(url)
        self.assertContains(resp, str(self.user2))
        self.assertEqual((resp.context['active_count'], resp.context['everyone_count']), (1, 2))
        resp = self.client.get(url + '?who=all')
        self.assertEqual((resp.context['active_count'], resp.context['everyone_count']), (1, 2))
        self.assertContains(resp, str(self.user2))
        self.assertContains(resp, str(self.user))
        self.assertContains(resp, reverse("members:training:session", args=[self.training.pk]))
        self.assertContains(resp, 'to ' + format(self.trainee.expiration_date, 'M j, Y'))

    def test_the_old_address_of_the_everyone_list_still_works(self):
        self.user.user_permissions.add(Permission.objects.get(codename="view_training"))
        url = reverse("members:training:list")
        self.assertRedirects(self.client.get(reverse("members:training:listall")), url + '?who=all')

    def test_a_name_links_to_the_profile_only_for_someone_it_opens_for(self):
        # An associate sees who is trained, but a member's profile refuses them
        self.user2.groups.add(Group.objects.get_or_create(name="Active")[0])
        self.grant('view_training')
        profile = reverse('accounts:detail', args=[self.user2.pk])
        pages = [reverse('members:training:list'), reverse('members:training:session', args=[self.training.pk])]
        for page in pages:
            resp = self.client.get(page)
            self.assertContains(resp, str(self.user2))
            self.assertNotContains(resp, profile)
        self.assertOk(self.client.get(profile), 403)
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        for page in pages:
            self.assertContains(self.client.get(page), '<a href="%s">%s</a>' % (profile, self.user2), html=True)

        # Someone outside LNL is named without a link, and a longer list asks the database no more
        def more(n):
            for _ in range(n):
                models.Trainee.objects.create(training=self.training, person=UserFactory.create(password="123"))
        for page in (pages[0] + '?who=all', pages[1]):
            self.assertQueriesHold(page, more)
        outsider = models.Trainee.objects.latest('pk').person
        resp = self.client.get(pages[1])
        self.assertContains(resp, str(outsider))
        self.assertNotContains(resp, reverse('accounts:detail', args=[outsider.pk]))

    def grant(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='members'))

    def latest_session(self):
        return models.Training.objects.order_by('-pk').first()

    def entry(self, **changes):
        """What the Record training form sends, with these changes."""
        base = {'training_type': str(self.training_type.pk), 'date': timezone.localdate(), 'trainer': str(self.user.pk),
                'trainees': [str(self.user2.pk)], 'expiration_date': '', 'notes': '', 'save': 'Save'}
        base.update(changes)
        return base

    def test_recording_a_session_needs_add_training(self):
        url = reverse("members:training:entry")
        self.assertOk(self.client.get(url), 403)
        self.grant('add_training', 'view_training')
        self.assertOk(self.client.get(url))

    def test_a_session_run_by_lnl_needs_a_trainer_and_an_external_one_does_not(self):
        url = reverse("members:training:entry")
        self.grant('add_training', 'view_training')
        # A training run by LNL needs a trainer...
        resp = self.client.post(url, self.entry(trainer=''))
        self.assertContains(resp, 'Give the trainer')
        self.assertContains(resp, 'Record anyway')
        # ...unless the type is external
        self.training_type.external = True
        self.training_type.save()
        resp = self.client.post(url, self.entry(trainer=''))
        self.assertRedirects(resp, reverse("members:training:session", args=[self.latest_session().pk]))

    def test_a_trainer_with_no_record_of_the_training_takes_record_anyway(self):
        url = reverse("members:training:entry")
        self.grant('add_training', 'view_training')
        # The trainer must have held the training on the day; "Record anyway" is only offered once that fails
        self.assertNotContains(self.client.get(url), 'Record anyway')
        resp = self.client.post(url, self.entry(expiration_date=timezone.localdate() + timedelta(days=365)))
        self.assertContains(resp, 'has no Truss Training on record')
        self.assertContains(resp, 'Record anyway')
        before = models.Training.objects.count()
        resp = self.client.post(url, self.entry(expiration_date=timezone.localdate() + timedelta(days=365), record_anyway='on'))
        self.assertEqual(models.Training.objects.count(), before + 1)

    def test_a_trainer_with_a_record_needs_no_box_and_the_expiry_is_copied_onto_each_person(self):
        url = reverse("members:training:entry")
        self.grant('add_training', 'view_training')
        models.Trainee.objects.create(training=self.training, person=self.user)
        resp = self.client.post(url, self.entry(expiration_date=timezone.localdate() + timedelta(days=365)))
        session = self.latest_session()
        self.assertRedirects(resp, reverse("members:training:session", args=[session.pk]))
        recorded = session.trainees.get()
        self.assertEqual(recorded.person, self.user2)
        self.assertEqual(recorded.expiration_date, timezone.localdate() + timedelta(days=365))

    def test_nobody_trains_themselves_and_a_session_cant_be_in_the_future(self):
        url = reverse("members:training:entry")
        self.grant('add_training', 'view_training')
        models.Trainee.objects.create(training=self.training, person=self.user)
        self.assertContains(self.client.post(url, self.entry(trainees=[str(self.user.pk)])), 'can&#x27;t also be trained')
        self.assertContains(self.client.post(url, self.entry(date=timezone.localdate() + timedelta(days=1))), 'Pick today or an earlier date.')

    def test_the_sessions_and_a_session_need_view_training(self):
        for name in ("members:training:sessions",):
            self.assertOk(self.client.get(reverse(name)), 403)
        self.assertOk(self.client.get(reverse("members:training:session", args=[self.training.pk])), 403)
        self.grant('view_training')
        self.assertOk(self.client.get(reverse("members:training:session", args=[self.training.pk + 100])), 404)

    def test_the_sessions_are_listed_newest_first(self):
        self.grant('view_training')
        older = models.Training.objects.create(training_type=self.training_type, recorded_by=self.user,
                                               date=timezone.localdate() - timedelta(days=30))
        resp = self.client.get(reverse("members:training:sessions"))
        self.assertContains(resp, reverse("members:training:session", args=[self.training.pk]))
        # Newest first, even though the list counts people (an aggregate drops Meta.ordering)
        html = resp.content.decode()
        self.assertLess(html.index(reverse("members:training:session", args=[self.training.pk])),
                        html.index(reverse("members:training:session", args=[older.pk])))

    def test_a_session_viewed_alone_lists_its_people_and_offers_no_changes(self):
        self.grant('view_training')
        resp = self.client.get(reverse("members:training:session", args=[self.training.pk]))
        self.assertContains(resp, str(self.user2))
        self.assertNotContains(resp, reverse("members:training:session-edit", args=[self.training.pk]))
        self.assertNotContains(resp, 'Expire now')

    def test_a_session_offers_the_changes_its_reader_may_make(self):
        self.grant('view_training', 'change_training', 'change_trainee', 'revoke_training', 'delete_training')
        resp = self.client.get(reverse("members:training:session", args=[self.training.pk]))
        for name in ("session-edit", "session-add", "session-delete"):
            self.assertContains(resp, reverse("members:training:" + name, args=[self.training.pk]))
        self.assertContains(resp, 'Expire now')
        self.assertContains(resp, reverse("members:training:revoke", args=[self.trainee.pk]))

    def trainer_record(self):
        """The trainer's own Truss Training, ten days ago, so the trainer check passes."""
        models.Trainee.objects.create(training=models.Training.objects.create(
            training_type=self.training_type, date=timezone.localdate() - timedelta(days=10), recorded_by=self.user),
            person=self.user)

    def test_editing_a_session_needs_change_training(self):
        url = reverse("members:training:session-edit", args=[self.training.pk])
        self.assertOk(self.client.get(url), 403)
        self.grant('change_training', 'view_training')
        self.assertOk(self.client.get(url))

    def test_a_new_default_expiry_moves_only_those_who_shared_the_old_one(self):
        url = reverse("members:training:session-edit", args=[self.training.pk])
        self.grant('change_training', 'view_training')
        # Three people shared the old default; one had been changed on their own and keeps theirs
        old = timezone.localdate() + timedelta(days=30)
        self.training.expiration_date = old
        self.training.save()
        self.trainee.expiration_date = old
        self.trainee.save()
        third, fourth = UserFactory.create(password="123"), UserFactory.create(password="123")
        same = models.Trainee.objects.create(training=self.training, person=third, expiration_date=old)
        own = models.Trainee.objects.create(training=self.training, person=fourth,
                                            expiration_date=old + timedelta(days=5))
        self.trainer_record()

        new = timezone.localdate() + timedelta(days=400)
        resp = self.client.post(url, {'training_type': self.training_type.pk, 'date': self.training.date,
                                      'trainer': str(self.user.pk), 'expiration_date': new, 'notes': 'Moved',
                                      'apply_expiry': 'on', 'save': 'Save'})
        self.assertRedirects(resp, reverse("members:training:session", args=[self.training.pk]))
        self.training.refresh_from_db()
        self.assertEqual((self.training.expiration_date, self.training.notes), (new, 'Moved'))
        for t, expected in ((self.trainee, new), (same, new), (own, old + timedelta(days=5))):
            t.refresh_from_db()
            self.assertEqual(t.expiration_date, expected)

    def test_without_the_box_nobodys_own_expiry_moves(self):
        url = reverse("members:training:session-edit", args=[self.training.pk])
        self.grant('change_training', 'view_training')
        new = timezone.localdate() + timedelta(days=400)
        self.training.expiration_date = new
        self.training.save()
        self.trainee.expiration_date = new
        self.trainee.save()
        self.trainer_record()
        self.client.post(url, {'training_type': self.training_type.pk, 'date': self.training.date,
                               'trainer': str(self.user.pk), 'expiration_date': '', 'notes': '', 'save': 'Save'})
        self.trainee.refresh_from_db()
        self.assertEqual(self.trainee.expiration_date, new)

    def test_someone_trained_in_the_session_cant_be_made_its_trainer(self):
        url = reverse("members:training:session-edit", args=[self.training.pk])
        self.grant('change_training', 'view_training')
        resp = self.client.post(url, {'training_type': self.training_type.pk, 'date': self.training.date,
                                      'trainer': str(self.user2.pk), 'record_anyway': 'on', 'save': 'Save'})
        self.assertContains(resp, 'can&#x27;t also be its trainer')

    def test_a_picker_value_that_is_no_number_is_refused_not_an_error_page(self):
        """Only a hand-altered post sends one: the form comes back and nothing is recorded."""
        self.grant('add_training', 'change_training', 'view_training')
        before = models.Trainee.objects.count()
        add = reverse("members:training:session-add", args=[self.training.pk])
        self.assertOk(self.client.post(add, {'people': '|x|', 'save': 'Add'}))
        entry = {'training_type': str(self.training_type.pk), 'date': timezone.localdate(), 'save': 'Save'}
        url = reverse("members:training:entry")
        self.assertOk(self.client.post(url, dict(entry, trainer=str(self.user.pk), trainees='|x|')))
        self.assertOk(self.client.post(url, dict(entry, trainer='abc', trainees='|%d|' % self.user2.pk)))
        edit = reverse("members:training:session-edit", args=[self.training.pk])
        self.assertOk(self.client.post(edit, dict(entry, trainer='abc')))
        self.assertEqual(models.Trainee.objects.count(), before)

    def test_adding_people_needs_change_training(self):
        url = reverse("members:training:session-add", args=[self.training.pk])
        self.assertOk(self.client.get(url), 403)
        self.grant('change_training', 'view_training')
        self.assertOk(self.client.get(url))

    def test_people_added_get_the_sessions_expiry(self):
        url = reverse("members:training:session-add", args=[self.training.pk])
        self.grant('change_training', 'view_training')
        self.training.expiration_date = timezone.localdate() + timedelta(days=60)
        self.training.save()
        third = UserFactory.create(password="123")
        resp = self.client.post(url, {'people': [str(third.pk)], 'expiration_date': self.training.expiration_date,
                                      'save': 'Add'})
        self.assertRedirects(resp, reverse("members:training:session", args=[self.training.pk]))
        self.assertEqual(self.training.trainees.get(person=third).expiration_date, self.training.expiration_date)

    def test_nobody_is_added_twice_or_as_the_trainer(self):
        url = reverse("members:training:session-add", args=[self.training.pk])
        self.grant('change_training', 'view_training')
        third = UserFactory.create(password="123")
        models.Trainee.objects.create(training=self.training, person=third)
        self.assertContains(self.client.post(url, {'people': [str(third.pk)], 'save': 'Add'}), 'Already recorded')
        self.assertContains(self.client.post(url, {'people': [str(self.user.pk)], 'save': 'Add'}), 'is the trainer')

    def test_deleting_a_session_needs_delete_training(self):
        url = reverse("members:training:session-delete", args=[self.training.pk])
        self.assertOk(self.client.get(url), 403)
        self.grant('delete_training', 'view_training')
        self.assertContains(self.client.get(url), 'Delete session')

    def test_deleting_a_session_deletes_its_records_and_goes_to_the_sessions(self):
        url = reverse("members:training:session-delete", args=[self.training.pk])
        self.grant('delete_training', 'view_training')
        self.assertTrue(models.Training.objects.filter(pk=self.training.pk).exists())
        self.assertRedirects(self.client.post(url), reverse("members:training:sessions"))
        self.assertFalse(models.Training.objects.filter(pk=self.training.pk).exists())
        self.assertFalse(models.Trainee.objects.filter(pk=self.trainee.pk).exists())

    def test_removing_someone_needs_change_training_and_a_post(self):
        url = reverse("members:training:trainee-remove", args=[self.trainee.pk])
        self.assertOk(self.client.post(url), 403)
        self.grant('change_training', 'view_training')
        self.assertOk(self.client.get(url), 405)

    def test_removing_someone_keeps_the_session(self):
        url = reverse("members:training:trainee-remove", args=[self.trainee.pk])
        self.grant('change_training', 'view_training')
        self.assertRedirects(self.client.post(url), reverse("members:training:session", args=[self.training.pk]))
        self.assertFalse(models.Trainee.objects.filter(pk=self.trainee.pk).exists())
        self.assertTrue(models.Training.objects.filter(pk=self.training.pk).exists())

    def test_expiring_a_record_needs_change_trainee_and_a_post(self):
        url = reverse("members:training:trainee-expire", args=[self.trainee.pk])
        self.assertOk(self.client.post(url), 403)
        self.grant('change_trainee', 'view_training')
        self.assertOk(self.client.get(url), 405)

    def test_expiring_a_record_ends_only_that_one_and_goes_back_to_the_profile(self):
        url = reverse("members:training:trainee-expire", args=[self.trainee.pk])
        other = models.Trainee.objects.create(training=self.training, person=UserFactory.create(password="123"))
        self.grant('change_trainee', 'view_training')
        self.user.user_permissions.add(Permission.objects.get(codename='view_user'))
        profile = reverse("accounts:detail", args=[self.user2.pk])
        self.assertRedirects(self.client.post(url, {'next': profile}), profile)
        self.trainee.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(self.trainee.is_expired())
        self.assertTrue(other.is_valid())

    def test_a_record_already_expired_says_so_and_an_outside_next_is_ignored(self):
        url = reverse("members:training:trainee-expire", args=[self.trainee.pk])
        self.grant('change_trainee', 'view_training')
        self.trainee.expire_now()
        resp = self.client.post(url, {'next': 'https://example.com/'}, follow=True)
        self.assertContains(resp, 'already expired')
        self.assertEqual(resp.redirect_chain[0][0], reverse("members:training:session", args=[self.training.pk]))

    def test_editing_a_record_needs_a_permission(self):
        url = reverse("members:training:trainee-edit", args=[self.trainee.pk])
        self.assertOk(self.client.get(url), 403)

    def test_edit_trainee_notes_changes_only_the_notes_even_of_an_expired_record(self):
        url = reverse("members:training:trainee-edit", args=[self.trainee.pk])
        self.grant('edit_trainee_notes', 'view_training')
        resp = self.client.get(url)
        self.assertContains(resp, 'id_notes')
        self.assertNotContains(resp, 'id_expiration_date')
        # Notes can be edited on an expired record too
        self.trainee.expiration_date = timezone.localdate() - timedelta(days=1)
        self.trainee.save()
        resp = self.client.post(url, {'notes': 'Crashed the lift into a wall', 'save': 'Save'})
        self.assertRedirects(resp, reverse("members:training:session", args=[self.training.pk]))
        self.trainee.refresh_from_db()
        self.assertEqual(self.trainee.notes, 'Crashed the lift into a wall')
        self.assertEqual(self.trainee.expiration_date, timezone.localdate() - timedelta(days=1))

    def test_change_trainee_changes_the_expiry_too_for_that_person_only(self):
        url = reverse("members:training:trainee-edit", args=[self.trainee.pk])
        self.grant('edit_trainee_notes', 'view_training', 'change_trainee')
        other = models.Trainee.objects.create(training=self.training, person=self.user)
        new = timezone.localdate() + timedelta(days=90)
        self.client.post(url, {'notes': 'Retrained', 'expiration_date': new, 'save': 'Save'})
        self.trainee.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.trainee.expiration_date, new)
        self.assertIsNone(other.expiration_date)

    def test_the_way_back_from_editing_a_record_names_the_session_or_the_profile(self):
        url = reverse("members:training:trainee-edit", args=[self.trainee.pk])
        self.grant('edit_trainee_notes', 'view_training')
        self.assertContains(self.client.get(url), '&larr; %s</a>' % self.training)
        profile = reverse('accounts:detail', args=[self.user2.pk])
        self.assertContains(self.client.get(url, {'next': profile}),
                            '<a class="lnl-page-back" href="%s">&larr; %s</a>' % (profile, self.user2), html=True)

    def test_revoking_and_restoring_need_revoke_training(self):
        revoke = reverse("members:training:revoke", args=[self.trainee.pk])
        restore = reverse("members:training:restore", args=[self.trainee.pk])
        self.assertOk(self.client.get(revoke), 403)
        self.assertOk(self.client.get(restore), 403)

    def test_a_record_not_revoked_has_nothing_to_restore(self):
        restore = reverse("members:training:restore", args=[self.trainee.pk])
        self.grant('revoke_training', 'view_training')
        self.assertContains(self.client.get(restore, follow=True), 'That training isn&#x27;t revoked.')

    def test_revoking_needs_a_reason_and_keeps_who_and_why(self):
        revoke = reverse("members:training:revoke", args=[self.trainee.pk])
        self.grant('revoke_training', 'view_training')
        self.assertNotContains(self.client.get(revoke), 'btn-primary')
        self.assertContains(self.client.post(revoke, {'reason': ''}), 'This field is required')
        self.assertTrue(models.Trainee.objects.get(pk=self.trainee.pk).is_valid())
        self.assertRedirects(self.client.post(revoke, {'reason': 'Unsafe rigging'}),
                             reverse("members:training:session", args=[self.training.pk]))
        self.trainee.refresh_from_db()
        self.assertFalse(self.trainee.is_valid())
        self.assertEqual((self.trainee.revoked_by, self.trainee.revoked_reason), (self.user, 'Unsafe rigging'))
        self.assertContains(self.client.get(revoke, follow=True), 'already revoked')

    def test_restoring_keeps_both_reasons_in_the_notes(self):
        restore = reverse("members:training:restore", args=[self.trainee.pk])
        self.grant('revoke_training', 'view_training')
        self.trainee.revoke(self.user, 'Unsafe rigging')
        self.trainee.notes = 'Earlier note'
        self.trainee.save()
        self.assertRedirects(self.client.post(restore, {'reason': 'Retrained and checked'}),
                             reverse("members:training:session", args=[self.training.pk]))
        self.trainee.refresh_from_db()
        self.assertTrue(self.trainee.is_valid())
        self.assertIsNone(self.trainee.revoked_by)
        self.assertTrue(self.trainee.notes.startswith('Earlier note\n'))
        self.assertIn('Unsafe rigging', self.trainee.notes)
        self.assertIn('Retrained and checked', self.trainee.notes)

    def test_an_expired_record_cant_be_revoked(self):
        revoke = reverse("members:training:revoke", args=[self.trainee.pk])
        self.grant('revoke_training', 'view_training')
        self.trainee.expiration_date = timezone.localdate() - timedelta(days=1)
        self.trainee.save()
        self.assertContains(self.client.get(revoke, follow=True), 'That training has expired')

    def test_a_profile_links_each_record_to_its_session_and_to_expire_and_revoke(self):
        self.grant('view_training', 'change_trainee', 'revoke_training')
        self.user.user_permissions.add(Permission.objects.get(codename='view_user'))
        resp = self.client.get(reverse("accounts:detail", args=[self.user2.pk]))
        self.assertContains(resp, reverse("members:training:session", args=[self.training.pk]))
        self.assertContains(resp, reverse("members:training:trainee-expire", args=[self.trainee.pk]))
        self.assertContains(resp, reverse("members:training:revoke", args=[self.trainee.pk]))

    def test_officers_get_new_permissions(self):
        # The fixture a new install loads, and the migration for databases that have an Officer group already
        import importlib
        import json
        migration = importlib.import_module('members.migrations.0008_officer_training_permissions')
        wanted = {codename for codename, _, _ in migration.OFFICER_PERMISSIONS}
        with open('fixtures/groups.json', encoding='utf-8') as fixture:
            officer = next(g for g in json.load(fixture) if g['model'] == 'auth.group' and g['fields']['name'] == 'Officer')
        self.assertTrue(wanted <= {p[0] for p in officer['fields']['permissions'] if p[1] == 'members'})

        from django.apps import apps
        group, _ = Group.objects.get_or_create(name='Officer')
        migration.grant_to_officers(apps, None)
        self.assertTrue(wanted <= set(group.permissions.values_list('codename', flat=True)))

    def test_the_record_that_counts_is_valid_then_never_expires_then_expires_last(self):
        # Which of a person's records of one type counts
        old_type = self.training_type
        def record(days_ago, expires_in=None, revoked=False):
            session = models.Training.objects.create(
                training_type=old_type, date=timezone.localdate() - timedelta(days=days_ago), recorded_by=self.user)
            return models.Trainee.objects.create(
                training=session, person=self.user, revoked=revoked,
                expiration_date=None if expires_in is None else timezone.localdate() + timedelta(days=expires_in))

        def counts():
            standing = models.current_standing(
                models.Trainee.objects.filter(person=self.user).select_related('training'))
            return standing[(self.user.pk, old_type.pk)]

        lapsed_old = record(400, expires_in=-35)
        self.assertEqual(counts(), lapsed_old)
        # The most recent of several invalid records
        lapsed_new = record(300, expires_in=-1)
        self.assertEqual(counts(), lapsed_new)
        # Any valid record beats invalid ones, even older sessions
        valid_soon = record(500, expires_in=10)
        self.assertEqual(counts(), valid_soon)
        # A later expiry beats an earlier one
        valid_later = record(600, expires_in=100)
        self.assertEqual(counts(), valid_later)
        # No expiry beats any expiry; a revoked record never counts over a valid one
        forever = record(700)
        record(1, revoked=True)
        self.assertEqual(counts(), forever)

    def test_authorization_is_open_to_any_signed_in_account(self):
        # On purpose: Campus Police and campus administrators sign in with WPI accounts that hold no LNL permissions.
        self.client.force_login(UserFactory(password='x', is_superuser=False))
        self.assertOk(self.client.get(reverse("members:authorization")))
        self.client.logout()
        self.assertEqual(self.client.get(reverse("members:authorization")).status_code, 302)

    def test_only_types_that_authorize_above_stage_list_people_for_cpd(self):
        # Only types flagged as authorizing above-stage access put people on the CPD page
        resp = self.client.get(reverse("members:authorization"))
        self.assertOk(resp)
        self.assertNotContains(resp, self.user2.email)

        self.training_type.authorizes_above_stage = True
        self.training_type.save()
        resp = self.client.get(reverse("members:authorization"))
        self.assertContains(resp, self.user2.email)

        # Listed once even with two valid records
        second = models.Training.objects.create(
            training_type=self.training_type, date=timezone.localdate(), recorded_by=self.user)
        models.Trainee.objects.create(training=second, person=self.user2)
        resp = self.client.get(reverse("members:authorization"))
        self.assertContains(resp, 'mailto:%s' % self.user2.email, count=1)

        # Not once their own record has expired
        models.Trainee.objects.filter(person=self.user2).update(expiration_date=timezone.localdate() - timedelta(days=1))
        resp = self.client.get(reverse("members:authorization"))
        self.assertNotContains(resp, self.user2.email)


class AuthorizationPageTests(ViewTestCase):
    """The page Campus Police read (``views.authorization``)."""

    def test_an_empty_list_says_so_with_no_heading_over_nothing(self):
        page = self.client.get(reverse("members:authorization"))
        self.assertContains(page, "No authorized callers on record.")
        self.assertContains(page, "Nobody is trained and authorized on record.")
        self.assertNotContains(page, "<thead")

    def test_a_name_links_to_the_profile_only_for_who_may_open_one(self):
        officer = UserFactory.create(first_name="Olive", last_name="Example", is_superuser=False)
        caller = UserFactory.create(first_name="Cal", last_name="Example", is_superuser=False)
        Group.objects.get_or_create(name="Officer")[0].user_set.add(officer)
        Group.objects.get_or_create(name="Authorized Caller")[0].user_set.add(caller)
        Group.objects.get_or_create(name="Facilities Liaison")[0].user_set.add(officer)
        Officer.objects.create(title="Example Officer", user=officer)
        url = reverse("accounts:detail", args=[officer.pk])
        page = self.client.get(reverse("members:authorization"))
        self.assertContains(page, officer.name)
        self.assertNotContains(page, url)
        self.assertContains(page, "Facilities Liaison and Example Officer")
        self.assertContains(page, "Active member and authorized caller", count=1)
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        page = self.client.get(reverse("members:authorization"))
        self.assertContains(page, '<a href="%s">%s</a>' % (url, officer.name), html=True)
