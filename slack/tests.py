"""Slack's signed callbacks, pages that go on without Slack, the ``slack`` template tag and the messages the site
posts."""
import hashlib
import hmac
import json
import subprocess
import sys
import time
import zoneinfo
from http.client import BadStatusLine, IncompleteRead
from unittest import mock

from django.test import TestCase, override_settings
from data.tests.util import ViewTestCase
from django.utils import timezone
from django.shortcuts import reverse

from emails.models import Letter
from events.tests.generators import LeadFactory, Event2019Factory, LocationFactory, CategoryFactory, ServiceFactory
from events.models import ServiceInstance
from . import api, views
from .templatetags import slack


SECRET = 'test-signing-secret'


def signed_post(client, payload, secret=SECRET, timestamp=None, **headers):
    """ POST ``payload`` to the event endpoint signed as Slack signs it (v0 HMAC-SHA256 of the timestamp and body). """
    body = json.dumps(payload)
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    signature = 'v0=' + hmac.new(secret.encode(), ('v0:%s:%s' % (timestamp, body)).encode(), hashlib.sha256).hexdigest()
    return client.post(reverse("slack:event-endpoint"), body, content_type="application/json",
                       HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp, HTTP_X_SLACK_SIGNATURE=signature, **headers)


@override_settings(SLACK_SIGNING_SECRET=SECRET)
class SlackAPITests(ViewTestCase):
    def test_slacks_address_check_is_answered_and_a_get_refused(self):
        # Slack may conduct a URL verification handshake to validate our server's identity
        validation_info = {
            "type": "url_verification",
            "token": "Abc1dEfGhI2JkLMnOpQRstUv",
            "challenge": "3wXyza4bCd5eFgHIJklM6789N0OP1qrsTUVWxYzaBC23dEFGHI4J"
        }

        # GET requests should not be permitted
        self.assertOk(self.client.get(reverse("slack:event-endpoint")), 405)

        resp = signed_post(self.client, validation_info)
        self.assertOk(resp)
        self.assertJSONEqual(
            str(resp.content, 'utf-8'),
            {"challenge": "3wXyza4bCd5eFgHIJklM6789N0OP1qrsTUVWxYzaBC23dEFGHI4J"}
        )

    def test_a_new_member_joining_is_answered(self):
        event_info = {
            "type": "event_callback",
            "event": {
                "type": "team_join",
                "user": {
                    "id": "UABCD1234",
                    "username": "lnl"
                }
            }
        }

        self.assertOk(signed_post(self.client, event_info))

    def test_the_welcome_says_what_officers_wrote(self):
        kinds = [block['type'] for block in views.welcome_message()]
        self.assertEqual(kinds, ['header'] + ['section', 'divider'] * 3 + ['actions'])
        Letter.objects.filter(key='slack-welcome').update(subject='Hello', body='*One*\r\n---\r\n' + 'x' * 3001)
        blocks = views.welcome_message()
        self.assertEqual(blocks[0]['text']['text'], 'Hello')
        self.assertEqual([block['text']['text'] for block in blocks if block['type'] == 'section'],
                         ['*One*', 'x' * 3000, 'x'])  # Slack refuses a message with a longer part

    def test_an_event_sent_again_after_a_slow_answer_is_not_handled_twice(self):
        event_info = {"type": "event_callback", "event": {"type": "team_join", "user": {"id": "UABCD1234"}}}
        with mock.patch('slack.api.slack_post') as post:
            self.assertOk(signed_post(self.client, event_info, HTTP_X_SLACK_RETRY_NUM='1',
                                      HTTP_X_SLACK_RETRY_REASON='http_timeout'))
            post.assert_not_called()
            # Sent again because the first try failed, it is handled
            self.assertOk(signed_post(self.client, event_info, HTTP_X_SLACK_RETRY_NUM='1',
                                      HTTP_X_SLACK_RETRY_REASON='http_error'))
            post.assert_called_once()

    def test_a_new_channel_is_joined_only_when_that_is_switched_on(self):
        made = {"type": "event_callback", "event": {"type": "channel_created", "channel": {"id": "C0123"}}}
        with mock.patch('slack.api._call', return_value={'ok': True}) as call:
            self.assertEqual(signed_post(self.client, made).content, b'')
            call.assert_not_called()
            with override_settings(SLACK_AUTO_JOIN=True):
                self.assertEqual(signed_post(self.client, made).content, b'')
            call.assert_called_once_with('conversations_join', channel='C0123')

    def test_what_the_site_has_no_use_for_is_only_answered(self):
        with mock.patch('slack.api._call') as call:
            other_event = signed_post(self.client, {"type": "event_callback", "event": {"type": "reaction_added"}})
            self.assertEqual((other_event.status_code, other_event.content), (200, b''))
            other_kind = signed_post(self.client, {"type": "app_rate_limited"})
            self.assertEqual((other_kind.status_code, other_kind.content), (200, b'Not implemented'))
            call.assert_not_called()

    def test_unsigned_or_wrongly_signed_requests_are_refused(self):
        # Anyone can reach this address; only Slack has the secret.
        event_info = {"type": "event_callback", "event": {"type": "team_join", "user": {"id": "UABCD1234"}}}
        self.assertOk(self.client.post(reverse("slack:event-endpoint"), event_info, content_type="application/json"),
                      403)
        self.assertOk(signed_post(self.client, event_info, secret='not-the-secret'), 403)
        # A signed request replayed later than Slack allows (five minutes)
        self.assertOk(signed_post(self.client, event_info, timestamp=int(time.time()) - 600), 403)

    def test_a_timestamp_that_cannot_be_read_is_refused(self):
        # Whatever the timestamp header holds, a request that isn't Slack's is refused, never an error page.
        event_info = {"type": "event_callback", "event": {"type": "team_join", "user": {"id": "UABCD1234"}}}
        with mock.patch('slack.api.slack_post') as post:
            for timestamp in ('9' * 400, 'soon', '', '1e400', '-' + '9' * 400):
                self.assertOk(signed_post(self.client, event_info, timestamp=timestamp), 403)
            post.assert_not_called()
            self.assertOk(signed_post(self.client, event_info), 200)  # Slack's own still gets in
            post.assert_called_once()

    @override_settings(SLACK_AUTO_JOIN=True)
    def test_a_signed_request_that_cannot_be_read_is_answered_and_nothing_is_done(self):
        # Slack sends again whatever isn't answered 200, so a body with a part missing is answered, not an error page.
        odd = [
            {}, [], None, "text", 7, {"type": None}, {"type": "url_verification"},
            {"type": "event_callback"}, {"type": "event_callback", "event": None},
            {"type": "event_callback", "event": "team_join"}, {"type": "event_callback", "event": {}},
            {"type": "event_callback", "event": {"type": "team_join"}},
            {"type": "event_callback", "event": {"type": "team_join", "user": "UABCD1234"}},
            {"type": "event_callback", "event": {"type": "team_join", "user": {}}},
            {"type": "event_callback", "event": {"type": "channel_created"}},
            {"type": "event_callback", "event": {"type": "channel_created", "channel": "C0123"}},
            {"type": "event_callback", "event": {"type": "channel_created", "channel": {}}},
        ]
        with mock.patch('slack.api._call') as call, mock.patch('slack.api.logger') as log:
            for payload in odd:
                with self.subTest(payload=payload):
                    self.assertEqual(signed_post(self.client, payload).status_code, 200)
            self.assertEqual(log.exception.call_count, len(odd) - 1)  # each is an error but the type nobody handles
            # A body that isn't JSON at all, signed as Slack signs
            for body in (b'', b'{', b'[1, 2'):
                timestamp = str(int(time.time()))
                signature = 'v0=' + hmac.new(SECRET.encode(), b'v0:' + timestamp.encode() + b':' + body,
                                             hashlib.sha256).hexdigest()
                with self.subTest(body=body):
                    self.assertEqual(self.client.generic(
                        'POST', reverse("slack:event-endpoint"), body, content_type="application/json",
                        HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp, HTTP_X_SLACK_SIGNATURE=signature).status_code, 200)
            call.assert_not_called()

    def test_a_welcome_slack_refuses_is_logged(self):
        joined = {"type": "event_callback", "event": {"type": "team_join", "user": {"id": "UABCD1234"}}}
        for answer, errors in (({'ok': True}, 0), ({'ok': False, 'error': 'invalid_auth'}, 1)):
            with self.subTest(answer=answer), mock.patch('slack.api._call', return_value=answer), \
                    mock.patch('slack.api.logger') as log:
                self.assertOk(signed_post(self.client, joined))
                self.assertEqual(log.error.call_count, errors)

    @override_settings(SLACK_SIGNING_SECRET='')
    def test_everything_is_refused_until_the_secret_is_set(self):
        validation_info = {"type": "url_verification", "challenge": "abc"}
        self.assertOk(signed_post(self.client, validation_info, secret='anything'), 403)


class ImportTests(TestCase):
    def test_either_module_loads_first(self):
        """``slack.api`` and ``slack.views`` once imported each other, and the site started only when views came first."""
        for first in ('slack.api', 'slack.views'):
            run = subprocess.run([sys.executable, '-c', 'import %s' % first], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


class UnreachableTests(ViewTestCase):
    @override_settings(SLACK_TOKEN='token')
    def test_pages_do_without_slack(self):
        for trouble in (TimeoutError('timed out'), IncompleteRead(b'{"ok"'), BadStatusLine('nonsense')):
            with self.subTest(trouble=trouble), mock.patch('slack_sdk.WebClient.api_call', side_effect=trouble):
                self.assertIsNone(api.lookup_user('pat@example.test'))
                self.assertIsNone(api.check_presence('U1'))
                for answer in (api.user_add('C1', ['U1']), api.user_kick('C1', 'U1'),
                               api.slack_post('U1', text='Hello')):
                    self.assertFalse(answer['ok'])
                self.assertOk(self.client.get(reverse('accounts:detail', args=[self.user.pk])))


class ProfileTests(ViewTestCase):
    @override_settings(SLACK_TOKEN='token')
    def test_a_profile_asks_slack_only_what_it_shows(self):
        page = reverse('accounts:detail', args=[self.user.pk])
        url = reverse('accounts:detail-slack', args=[self.user.pk])
        answers = {'users.lookupByEmail': {'ok': True, 'user': {'id': 'U1', 'name': 'pat.example'}},
                   'users.getPresence': {'ok': True, 'presence': 'active'}}
        with mock.patch('slack_sdk.WebClient.api_call', side_effect=lambda method, **kw: answers[method]) as call:
            self.assertContains(self.client.get(page), 'data-url="%s"' % url)
            call.assert_not_called()  # the page itself never waits for Slack
            self.assertContains(self.client.get(url), 'pat.example')
            self.assertEqual([each.args[0] for each in call.call_args_list], list(answers))
        # Someone who isn't on Slack: nothing more to ask
        with mock.patch('accounts.views.find_user', return_value=None), mock.patch('slack_sdk.WebClient.api_call') as call:
            self.assertEqual(self.client.get(url).content, b'')
            call.assert_not_called()

    def test_the_slack_row_is_for_whoever_may_open_the_profile(self):
        from events.tests.generators import UserFactory
        other = UserFactory.create(is_superuser=False)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('accounts:detail-slack', args=[self.user.pk])).status_code, 403)


class SlackTemplateTags(TestCase):
    def test_a_channel_name_becomes_a_link_and_nothing_else_does(self):
        test_with_channel = "You should totally go join #webdev on Slack!"
        test_without_channel = "Priority #1: Safety"
        self.assertEqual(
            slack.slack(test_with_channel),
            "You should totally go join [#webdev](https://wpilnl.slack.com/app_redirect?channel=webdev) on Slack!"
        )
        self.assertEqual(slack.slack(test_without_channel), test_without_channel)
        link = "[#webdev](https://wpilnl.slack.com/app_redirect?channel=webdev)"
        self.assertEqual(slack.slack("#webdev, yes #webdev"), "%s, yes %s" % (link, link))
        for text in ('https://docs.example.com/edit#gid=0', '[the sheet](https://docs.example.com/edit#gid=0)',
                     '#Announcements', 'motion #1234'):
            self.assertEqual(slack.slack(text), text)


class SlackViews(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.first_name = "Test"
        self.user.last_name = "User"

        # Create an event and CC instance
        tz = zoneinfo.ZoneInfo('US/Eastern')
        setup_start = timezone.datetime.strptime('2020-01-01T01:00:00', '%Y-%m-%dT%H:%M:%S').replace(tzinfo=tz)
        event_location = LocationFactory.create(name="Quad")
        category = CategoryFactory.create(name="Lighting")
        service = ServiceFactory.create(category=category)
        self.event = Event2019Factory.create(event_name="Test Event", location=event_location,
                                             datetime_start=setup_start, datetime_end=setup_start)
        ServiceInstance.objects.create(event=self.event, service=service)
        self.cci = LeadFactory.create(event=self.event, crew_chief=self.user, call_time=setup_start)

    def test_an_edit_looks_the_editor_up_once(self):
        """ Three chiefs who follow an event on Slack cost a look-up and a post each, and one look-up of the editor. """
        from accounts.models import UserPreferences
        from events.tests.generators import UserFactory
        from events.edits import tell_of_edit
        for chief in (self.user, *(LeadFactory.create(event=self.event, crew_chief=UserFactory.create()).person
                                   for _ in range(2))):
            UserPreferences.objects.update_or_create(user=chief, defaults={
                'event_edited_field_subscriptions': ['location'], 'event_edited_notification_methods': 'slack'})
        asked = []

        def call(method, **arguments):
            asked.append(method)
            return {'ok': True, 'user': {'id': 'U1', 'name': 'someone'}}
        with mock.patch('slack.api._call', call), self.captureOnCommitCallbacks(execute=True):
            tell_of_edit(self.event, UserFactory.create(), ['location'], False, ['Location'])
        self.assertEqual(sorted(asked), ['chat_postMessage'] * 3 + ['users_lookupByEmail'] * 4)

    def test_what_people_typed_is_shown_as_typed(self):
        name = '<https://a.example/|Show> & <!here>'
        shown = '&lt;https://a.example/|Show&gt; &amp; &lt;!here&gt;'
        self.event.event_name = self.event.location.name = self.user.last_name = name
        for blocks in (views.cc_add_notification(self.cci), views.cc_report_reminder(self.cci),
                       views.event_edited_notification(self.event, self.user, ['location'])):
            text = json.dumps(blocks)
            self.assertIn(shown, text)
            self.assertNotIn('<', text)
        with self.settings(SLACK_TOKEN='token'), mock.patch('slack_sdk.WebClient.chat_postMessage') as post:
            post.return_value = {'ok': True, 'message': {}}
            api.slack_post('U1', text=name)
        self.assertEqual(post.call_args.kwargs['text'], shown)

    def test_a_crew_chief_is_told_the_call_time_with_both_buttons(self):
        expected = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "You've been added as a crew chief to the event *Test Event*. Call time: *Wed, Jan 1, 2020 "
                            "\u00b7 1:00\u00a0AM*."
                }
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "Event details",
                            "emoji": False
                        },
                        "style": "primary",
                        "url": "https://lnl.wpi.edu" + reverse("events:detail", args=[self.event.pk]),
                        "action_id": "cc-add-1"
                    },
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": ":page_facing_up:  Write report",
                            "emoji": True
                        },
                        "url": "https://lnl.wpi.edu" + reverse("my:report", args=[self.event.pk]),
                        "action_id": "cc-report-1"
                    }
                ]
            }
        ]

        self.assertEqual(expected, views.cc_add_notification(self.cci))

    def test_a_report_reminder_has_the_button_to_write_it(self):
        expected = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "CC report reminder",
                    "emoji": False
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "Your CC report for *Test Event* isn't in yet.\n\nWrite it and enter your crew's hours "
                            "soon after the event, while you still remember it. Billing the event waits for the "
                            "report."
                }
            },
            {
                "type": "divider"
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": ':page_facing_up:  Write report',
                            "emoji": True
                        },
                        "style": "primary",
                        "url": "https://lnl.wpi.edu" + reverse("my:report", args=[self.event.pk]),
                        "action_id": "cc-report-1"
                    }
                ]
            }
        ]

        self.assertEqual(expected, views.cc_report_reminder(self.cci))

    def test_an_edit_message_names_the_editor_and_the_fields(self):
        expected = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "Test User edited this event"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*Fields changed*: location, description\n\n> *Test Event*\n> _Quad_\n"
                            "> *Start*: Wed, Jan 1, 2020 \u00b7 1:00\u00a0AM\n> *End*: Wed, Jan 1, 2020 \u00b7 1:00\u00a0AM\n> *Services*: Lighting\n"
                            "> *Client*: None"
                }
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "View event",
                            "emoji": False
                        },
                        "style": "primary",
                        "url": "https://lnl.wpi.edu" + reverse('events:detail', args=[self.event.pk]),
                        "action_id": "edited-event-1"
                    }
                ]
            }
        ]

        self.event.refresh_from_db()  # as stored, in UTC
        self.assertEqual(expected, views.event_edited_notification(self.event, self.user, ['location', 'description']))
