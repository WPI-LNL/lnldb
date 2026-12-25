"""The settings and backends behind signing in and staying signed in (``lnldb/settings.py``, ``data/backends.py``)."""
import importlib
import logging
import os
import subprocess
import sys
from unittest import mock

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.cache import cache, caches
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse

from data.backends import TRIES, WAIT
from events.models import get_host

from .util import ViewTestCase

logging.disable(logging.WARNING)


class TriesTests(ViewTestCase):
    """Ten wrong passwords for one name from one address, then a wait."""

    def setUp(self):
        super().setUp()
        self.user.set_password('right-password')
        self.user.save()
        self.client.logout()
        cache.clear()
        self.addCleanup(cache.clear)

    def sign_in(self, page, password, username='testuser', address='192.0.2.1'):
        return self.client.post(page, {'username': username, 'password': password}, REMOTE_ADDR=address)

    def test_every_login_page_waits_after_ten_wrong_passwords(self):
        for page in (reverse('accounts:login'), reverse('accounts:local:login'), reverse('admin:login')):
            with self.subTest(page):
                cache.clear()
                for _ in range(TRIES):
                    self.assertNotContains(self.sign_in(page, 'wrong'), WAIT)
                self.assertContains(self.sign_in(page, 'right-password', username='TestUser'), WAIT)
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_nobody_uses_up_someone_elses_tries(self):
        page = reverse('accounts:local:login')
        for _ in range(TRIES):
            self.sign_in(page, 'wrong')
        self.assertNotContains(self.sign_in(page, 'wrong', username='someone'), WAIT)
        self.assertEqual(self.sign_in(page, 'right-password', address='192.0.2.2').status_code, 302)

    def test_the_count_outlasts_whatever_else_the_site_keeps(self):
        apart = {name: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'test-' + name}
                 for name in ('default', 'tries')}
        with override_settings(CACHES=apart):
            self.addCleanup(caches['tries'].clear)
            page = reverse('accounts:local:login')
            for _ in range(TRIES):
                self.sign_in(page, 'wrong')
            for n in range(700):  # more than the shared cache holds
                cache.set('something-else-%d' % n, n)
            self.assertContains(self.sign_in(page, 'right-password'), WAIT)

    def test_a_count_that_runs_out_as_it_is_added_to_starts_again(self):
        page = reverse('accounts:local:login')
        with mock.patch.object(type(caches['tries']), 'incr', side_effect=ValueError):
            self.assertNotContains(self.sign_in(page, 'wrong'), WAIT)
        for _ in range(TRIES - 1):
            self.assertNotContains(self.sign_in(page, 'wrong'), WAIT)
        self.assertContains(self.sign_in(page, 'right-password'), WAIT)

    def test_every_spelling_the_database_takes_for_one_name_shares_its_count(self):
        """MySQL finds an account under spellings SQLite doesn't, so here the lookup is told to."""
        people = type(self.user)._default_manager
        find = people.get_by_natural_key

        def as_mysql(name):
            return find('testuser' if name in ('testuser', 'te\u00dftuser', 'te\u015ftu\u015fer') else name)

        page = reverse('accounts:local:login')
        with mock.patch.object(type(people), 'get_by_natural_key', side_effect=as_mysql):
            for name in ('testuser', 'te\u00dftuser') * (TRIES // 2):
                self.assertNotContains(self.sign_in(page, 'wrong', username=name), WAIT)
            for name in ('testuser', 'te\u00dftuser', 'te\u015ftu\u015fer'):
                self.assertContains(self.sign_in(page, 'right-password', username=name), WAIT)
            self.assertNotContains(self.sign_in(page, 'wrong', username='someone'), WAIT)

    def test_reset_emails_have_the_same_limit(self):
        for _ in range(TRIES):
            self.assertEqual(self.client.post(reverse('accounts:reset:start'), {'email': self.user.email}).status_code, 302)
        self.assertContains(self.client.post(reverse('accounts:reset:start'), {'email': self.user.email}), WAIT)
        self.assertEqual(len(mail.outbox), TRIES)


class SessionTests(ViewTestCase):
    def test_signing_out_ends_the_session_everywhere(self):
        page = reverse('accounts:preferences')
        self.assertOk(self.client.get(page))
        Session.objects.all().delete()  # as signing out in another server process does
        self.assertEqual(self.client.get(page).status_code, 302)

    def test_a_deactivated_account_is_turned_away_while_still_signed_in(self):
        """The view mixins (``helpers/mixins.py``) leave this to Django, which stops loading the account."""
        page = reverse('accounts:detail', args=[self.user.pk])  # a page behind HasPermOrTestMixin
        self.assertOk(self.client.get(page))
        type(self.user).objects.filter(pk=self.user.pk).update(is_active=False)
        response = self.client.get(page)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(settings.LOGIN_URL))

    def test_headers_every_page_carries(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['Referrer-Policy'], 'same-origin')


class FirstBackendTests(ViewTestCase):
    def test_the_first_backend_knows_people(self):
        # django_saml2_auth signs people in with whichever is first
        backend = settings.AUTHENTICATION_BACKENDS[0]
        self.client.logout()
        self.client.force_login(self.user, backend=backend)
        self.assertOk(self.client.get(reverse('accounts:preferences')))
        self.assertEqual(self.client.session['_auth_user_backend'], backend)


class MicrosoftTests(SimpleTestCase):
    def test_who_is_signing_in_must_be_signed(self):
        self.assertIs(settings.SAML2_AUTH['WANT_ASSERTIONS_SIGNED'], True)

    def test_signing_out_takes_a_post(self):
        from accounts import urls
        self.addCleanup(importlib.reload, urls)
        with self.settings(SAML2_ENABLED=True):
            logout = importlib.reload(urls).best_logout_url.callback
        self.assertEqual(logout.__module__, 'django_saml2_auth.views')
        self.assertEqual(logout(RequestFactory().get('/logout/')).status_code, 405)


class ServerSettingsTests(SimpleTestCase):
    """What a server gets with ``DEBUG`` off."""

    def start(self, show='s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE', **env):
        """Load the settings in a fresh process, and print some of them (whether each cookie needs https)."""
        return subprocess.run(
            [sys.executable, '-c', 'from lnldb import settings as s; print(%s)' % show],
            env=dict(os.environ, DEBUG='False', **env), cwd=settings.STATICFILES_DIRS[0] + '/..', capture_output=True,
            text=True)

    def test_it_needs_a_secret_key_of_its_own(self):
        refused = self.start(SECRET_KEY='I am insecure.')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('SECRET_KEY of its own', refused.stderr)

    def test_tries_are_counted_apart_from_what_else_is_kept(self):
        kept = self.start("s.CACHES['tries']['LOCATION'] != s.CACHES['default']['LOCATION'], "
                          "s.CACHES['tries']['OPTIONS']['MAX_ENTRIES'] >= 10000", SECRET_KEY='a-key-for-this-test')
        self.assertEqual(kept.stdout.strip(), 'True True')

    def test_cookies_are_for_https(self):
        self.assertEqual(self.start(SECRET_KEY='a-key-for-this-test').stdout.strip(), 'True True')

    def test_one_of_microsofts_two_signatures_is_always_asked_for(self):
        for response, asked in (('False', 'True False'), ('True', 'False True')):
            started = self.start("s.SAML2_AUTH['WANT_ASSERTIONS_SIGNED'], s.SAML2_AUTH['WANT_RESPONSE_SIGNED']",
                                 SECRET_KEY='a-key-for-this-test', SAML2_WANT_ASSERTIONS_SIGNED='False',
                                 SAML2_WANT_RESPONSE_SIGNED=response)
            self.assertEqual(started.stdout.strip(), asked)

    def test_links_in_emails_and_calendars_follow_the_cookies(self):
        self.assertTrue(get_host().startswith('http://'))
        with override_settings(SESSION_COOKIE_SECURE=True):
            self.assertTrue(get_host().startswith('https://'))
