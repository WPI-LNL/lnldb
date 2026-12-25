"""The 25Live lookup: it gives up rather than hang, and whatever goes wrong is one kind of error for the job that asks
(``events.jobs.find_25live_events``, tested in ``test_surveys.OtherJobTests``)."""
from unittest import mock

import requests
from django.test import SimpleTestCase

from events import live25


class FindEventIdTests(SimpleTestCase):
    def find(self, **reply):
        with mock.patch.object(live25.requests, 'get', **reply) as get:
            try:
                return live25.find_event_id('2022-ABNXQQ')
            finally:
                self.assertTrue(get.call_args.kwargs['timeout'])

    def answer(self, data):
        return mock.Mock(json=mock.Mock(return_value=data))

    def test_found(self):
        self.assertEqual(self.find(return_value=self.answer({'rows': [{'contextId': '42'}]})), 42)

    def test_unknown_code(self):
        self.assertIsNone(self.find(return_value=self.answer({'rows': []})))

    def test_any_failure_is_one_kind_of_error(self):
        for reply in ({'side_effect': requests.Timeout()}, {'side_effect': requests.ConnectionError()},
                      {'return_value': self.answer({})}, {'return_value': self.answer({'rows': [{}]})},
                      {'return_value': mock.Mock(json=mock.Mock(side_effect=ValueError()))}):
            with self.assertRaises(live25.LookupFailed):
                self.find(**reply)
