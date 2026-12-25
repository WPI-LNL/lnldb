"""The maintenance page, and who finds what on the search page."""
from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
import logging
from django.shortcuts import reverse
from data.middleware import UndoFailedRevisionMiddleware
from .util import ViewTestCase
from events.tests.generators import UserFactory


logging.disable(logging.WARNING)


class DataViewsTestCase(ViewTestCase):
    def test_maintenance(self):
        self.assertOk(self.client.get(reverse("maintenance")))

    def test_the_footer_names_the_version_only_to_someone_signed_in(self):
        for url in (reverse('cal:list'), '/films/'):
            self.assertContains(self.client.get(url), 'Version %s' % settings.GIT_RELEASE[:7])
        self.client.logout()
        for url in (reverse('cal:list'), '/films/'):
            response = self.client.get(url)
            self.assertContains(response, 'Report a problem')
            self.assertNotContains(response, 'Version')
            self.assertNotContains(response, settings.GIT_RELEASE[:7])

    def test_search(self):
        self.user.user_permissions.add(Permission.objects.get(codename='search'))
        self.assertOk(self.client.get(reverse("search")))

        ellen = UserFactory.create(password="123", first_name="Ellen")
        ellen.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))

        self.assertContains(self.client.get(reverse("search"), {'q': 'ell'}), "Ellen")

    def test_search_shows_only_what_you_may_open(self):
        """ A member's name is found only by someone who may see members. """
        self.user.user_permissions.add(Permission.objects.get(codename='search'))
        ellen = UserFactory.create(password="123", first_name="Ellen")
        ellen.groups.add(Group.objects.get_or_create(name='Active')[0])
        response = self.client.get(reverse("search"), {'q': 'ell'})
        self.assertOk(response)
        self.assertNotContains(response, "Ellen")

    def test_members_cannot_find_non_members_without_view_user(self):
        UserFactory.create(password="123", first_name="Ellery")
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('search', 'view_member')))
        self.assertNotContains(self.client.get(reverse("search"), {'q': 'ellery'}), "Ellery")


class UndoFailedRevisionTests(TestCase):
    """A request that ends in an error page saves nothing (``data.middleware.UndoFailedRevisionMiddleware``)."""

    def test_an_error_page_undoes_what_was_saved_and_a_normal_answer_keeps_it(self):
        self.assertIn('data.middleware.UndoFailedRevisionMiddleware', settings.MIDDLEWARE)
        for status, kept in ((500, False), (200, True)):
            def view(request):
                Group.objects.create(name='Half done')
                return HttpResponse('Words', status=status)
            response = UndoFailedRevisionMiddleware(view)(RequestFactory().post('/'))
            self.assertEqual((response.status_code, response.content), (status, b'Words'))
            self.assertEqual(Group.objects.filter(name='Half done').exists(), kept)


class ErrorPreviewTests(ViewTestCase):
    """The error pages on purpose, for looking at in development (``data.views.error_preview``)."""

    def test_each_page_with_its_status(self):
        from django.test import RequestFactory
        from data.views import error_preview
        request = RequestFactory().get('/')
        request.user = self.user
        for code, words in (('403', 'Please take a step back'), ('404', 'What are you looking for?'),
                            ('405', "That can't be done here"), ('500', "I don't know what went wrong!")):
            response = error_preview(request, code)
            self.assertEqual(response.status_code, int(code))
            self.assertIn(words, response.content.decode())

    def test_only_while_debug_is_on(self):
        # The test runner turns DEBUG off before the URLs load, as production has it
        from django.urls import NoReverseMatch
        with self.assertRaises(NoReverseMatch):
            reverse('error-preview', args=['404'])
