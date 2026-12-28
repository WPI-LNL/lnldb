"""Acting as someone (``accounts/acting.py``) is in the admin's log, which superusers read there."""
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Permission
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.tests.generators import UserFactory

from .acting import BEGAN, ENDED


class ActingTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.boss = UserFactory.create(username='boss', is_staff=True)
        self.member = UserFactory.create(username='member', first_name='Pat', last_name='Example', is_superuser=False)
        self.client.force_login(self.boss)

    def act_as(self, person):
        return self.client.post(reverse('hijack:acquire'), {'user_pk': person.pk})

    def log(self):
        return [(entry.user, entry.get_edited_object(), entry.change_message)
                for entry in LogEntry.objects.order_by('pk')]

    def test_beginning_and_ending_are_logged(self):
        self.act_as(self.member)
        self.assertEqual(self.log(), [(self.boss, self.member, BEGAN)])
        self.client.post(reverse('hijack:release'))
        self.assertEqual(self.log()[1:], [(self.boss, self.member, ENDED)])

    def test_logging_out_ends_it(self):
        self.act_as(self.member)
        self.client.post(reverse('accounts:local:logout'))
        self.assertEqual(self.log()[1:], [(self.boss, self.member, ENDED)])

    def test_logging_out_works_once_the_person_is_deactivated_or_deleted(self):
        for gone, logged in ((lambda: type(self.member).objects.filter(pk=self.member.pk).update(is_active=False), 1),
                             (lambda: self.member.delete(), 0)):
            self.client.force_login(self.boss)
            self.act_as(self.member)
            LogEntry.objects.all().delete()
            gone()
            self.assertOk(self.client.post(reverse('accounts:local:logout')))
            self.assertNotIn('hijack_history', self.client.session)
            self.assertEqual(LogEntry.objects.filter(change_message=ENDED).count(), logged)
            type(self.member).objects.filter(pk=self.member.pk).update(is_active=True)

    def test_a_plain_login_and_logout_is_not_logged(self):
        self.client.post(reverse('accounts:local:logout'))
        self.assertEqual(self.log(), [])

    def test_whoever_began_is_named_however_many_they_go_through(self):
        other = UserFactory.create(username='other', is_staff=True)
        self.act_as(other)
        self.act_as(self.member)
        self.client.post(reverse('hijack:release'))
        self.act_as(self.member)
        self.client.post(reverse('accounts:local:logout'))
        self.assertEqual(self.log(), [(self.boss, other, BEGAN), (self.boss, self.member, BEGAN),
                                      (self.boss, self.member, ENDED), (self.boss, self.member, BEGAN),
                                      (self.boss, other, ENDED), (self.boss, self.member, ENDED)])

    def test_someone_refused_leaves_no_row(self):
        self.client.force_login(self.user)
        self.assertOk(self.act_as(self.member), 403)
        self.assertEqual(self.log(), [])

    def test_a_superuser_reads_the_log_and_nobody_changes_it(self):
        self.act_as(self.member)
        self.client.post(reverse('hijack:release'))
        row = LogEntry.objects.first()
        pages = [reverse('admin:admin_logentry_changelist'), reverse('admin:admin_logentry_change', args=[row.pk])]
        page = self.client.get(pages[0], {'q': 'acting as'})
        for words in ('boss', 'Pat Example', BEGAN, ENDED):
            self.assertContains(page, words)
        self.assertContains(self.client.get(reverse('admin:accounts_user_history', args=[self.member.pk])), BEGAN)
        self.assertNotContains(self.client.get(pages[1]), '+00:00')  # the day and time, as pages write them
        self.assertOk(self.client.post(pages[1], {'change_message': 'Nothing'}), 403)
        self.assertOk(self.client.post(reverse('admin:admin_logentry_delete', args=[row.pk]), {'post': 'yes'}), 403)
        self.assertOk(self.client.get(reverse('admin:admin_logentry_add')), 403)
        self.client.post(pages[0], {'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})
        self.assertEqual(LogEntry.objects.count(), 2)

        self.user.user_permissions.add(*Permission.objects.filter(content_type__model='logentry'))
        self.client.force_login(self.user)
        for page in pages:
            self.assertOk(self.client.get(page), 403)

    def test_a_longer_log_takes_no_more_queries(self):
        def add(n):
            for _ in range(n):
                LogEntry.objects.log_actions(UserFactory.create().pk, [UserFactory.create()], CHANGE, BEGAN)
        self.assertQueriesHold(reverse('admin:admin_logentry_changelist'), add)
