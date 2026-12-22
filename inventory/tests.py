"""The Snipe-IT client: what it answers when Snipe can't be reached."""
from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings

from . import api


class SnipeClientTests(SimpleTestCase):
    @override_settings(SNIPE_URL='https://snipe.example/', SNIPE_API_KEY='key')
    def test_a_snipe_that_does_not_answer_is_an_error_and_not_a_hung_page(self):
        with mock.patch('requests.request', side_effect=requests.Timeout) as asked:
            self.assertEqual(api.api_request('GET', '/users')['status'], 'error')
        self.assertEqual(asked.call_args.kwargs['timeout'], api.TIMEOUT)
