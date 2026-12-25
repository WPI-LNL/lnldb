"""The Snipe-IT client: what it answers when Snipe can't be reached, and that what is typed stays one part of the
address it asks for."""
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

    @override_settings(SNIPE_URL='https://snipe.example/', SNIPE_API_KEY='key')
    def test_what_is_typed_stays_one_part_of_the_address(self):
        with mock.patch('requests.request', side_effect=requests.Timeout) as asked:
            api.get_item_info('LNL 12')
            self.assertEqual(asked.call_args.args[1], 'https://snipe.example/api/v1/hardware/bytag/LNL%2012')
            api.get_item_info('../a?b=c#d')
            self.assertEqual(asked.call_args.args[1],
                             'https://snipe.example/api/v1/hardware/bytag/..%2Fa%3Fb%3Dc%23d')
            api.checkout('7', 3)
            self.assertEqual(asked.call_args.args[1], 'https://snipe.example/api/v1/hardware/7/checkout')
            for call in (lambda: api.checkout('7/x', 3), lambda: api.checkin('7/x'),
                         lambda: api.checkin('7/x', accessory=True)):
                with self.assertRaises(ValueError):
                    call()
