from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings


@override_settings(TEMPLATE_STRING_IF_INVALID='TEMPLATE_WARNING [%s]')
class ViewTestCase(TestCase):
    def setUp(self):
        # A throwaway login for tests; never a real account.
        self.credentials = {'username': 'testuser',
                            'password': '12345'}
        extra = {'email': 'abc@foo.com',
                 'is_staff': True,
                 'is_superuser': False,
                 'onboarded': True}
        extra.update(self.credentials)
        self.user = get_user_model().objects._create_user(**extra)
        self.user.save()

        self.assertTrue(self.client.login(username='testuser', password='12345'))

    def assertOk(self, response, status_code=200, binary=False):
        if binary:
            return response.status_code == status_code
        else:
            return self.assertNotContains(response, "TEMPLATE_WARNING", status_code)
