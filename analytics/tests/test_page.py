"""The analytics page: who may open it."""
from django.contrib.auth.models import Group, Permission
from django.urls import reverse

from data.tests.util import ViewTestCase


class PermissionTests(ViewTestCase):
    def test_the_page_refuses_someone_without_the_permission(self):
        self.assertEqual(self.client.get(reverse('analytics:charts')).status_code, 403)

    def test_the_page_opens_with_the_permission(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        self.assertOk(self.client.get(reverse('analytics:charts')))

    def test_the_permission_has_no_table_behind_it(self):
        permission = Permission.objects.get(codename='view_analytics')
        self.assertEqual((permission.content_type.app_label, permission.name), ('analytics', 'See analytics'))
        # Nothing but the one permission: no add, change or delete.
        self.assertEqual(Permission.objects.filter(content_type__app_label='analytics').count(), 1)
