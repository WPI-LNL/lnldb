"""The Snipe-IT client: what it answers when Snipe can't be reached, and that what is typed stays one part of the
address it asks for."""
import json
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
            # Only dots would be folded into the part before, so nothing is asked
            asked.reset_mock()
            for tag in ('..', '.', ''):
                self.assertEqual(api.get_item_info(tag)['status'], 'error')
            asked.assert_not_called()
            api.get_item_info('..a')
            self.assertEqual(asked.call_args.args[1], 'https://snipe.example/api/v1/hardware/bytag/..a')

    @override_settings(SNIPE_URL='https://snipe.example/', SNIPE_API_KEY='key')
    def test_an_answer_that_is_not_snipes_json_is_an_error_and_not_a_crash(self):
        for text in ('<html>Sign in</html>', '', '[1, 2]', 'null'):
            with mock.patch('requests.request', return_value=mock.Mock(status_code=200, text=text)):
                self.assertEqual(api.api_request('GET', '/users')['status'], 'error')
                self.assertEqual(api.get_item_info('LNL 12')['status'], 'error')
        with mock.patch('requests.request', return_value=mock.Mock(status_code=200, text='{"rows": []}')):
            self.assertEqual(api.api_request('GET', '/users'), {'rows': [], 'status': 'OK'})

    @staticmethod
    def snipe(*answers):
        """A Snipe that gives these answers in turn, each a status and the JSON it sends."""
        return mock.patch('requests.request', side_effect=[
            mock.Mock(status_code=status, text=json.dumps(body)) for status, body in answers])

    @override_settings(SNIPE_URL='https://snipe.example', SNIPE_API_KEY='key')
    def test_a_list_is_read_to_its_last_page(self):
        people = [{'id': n, 'name': 'Renter %d' % n} for n in range(5)]
        with self.snipe((200, {'total': 5, 'rows': people[:2]}), (200, {'total': 5, 'rows': people[2:4]}),
                        (200, {'total': 5, 'rows': people[4:]})) as asked:
            self.assertEqual(api.load_rental_clients(), [(n, 'Renter %d' % n) for n in range(5)])
        # Each page starts where the last ended, and an address with no slash at its end still gets one
        self.assertEqual([call.args[1] for call in asked.call_args_list],
                         ['https://snipe.example/api/v1/users?group_id=3&offset=%d' % n for n in (0, 2, 4)])
        with self.snipe((200, {'total': 3, 'rows': [{'id': 1}]}), (200, {'total': 3, 'rows': [{'id': 2}, {'id': 3}]})) as asked:
            self.assertEqual(api.checkedout('LNLACC7'), [{'id': 1}, {'id': 2}, {'id': 3}])
        self.assertEqual(asked.call_args.args[1], 'https://snipe.example/api/v1/accessories/7/checkedout?offset=1')

    @override_settings(SNIPE_URL='https://snipe.example/', SNIPE_API_KEY='key')
    def test_a_list_that_is_empty_cut_short_or_refused_part_way_is_no_crash_and_no_endless_asking(self):
        for answer in ({'total': 0, 'rows': []}, {}, {'rows': None}):
            with self.snipe((200, answer)):
                self.assertEqual(api.load_rental_clients(), [])
        with self.snipe((200, {'total': 9, 'rows': [{'id': 1, 'name': 'A'}]}), (200, {'total': 9, 'rows': []})):
            self.assertEqual(api.load_rental_clients(), [(1, 'A')])  # Snipe said nine and sent one
        with self.snipe((200, {'total': 9, 'rows': [{'id': 1, 'name': 'A'}]}), (500, {})):
            self.assertIsNone(api.load_rental_clients())
        with self.snipe((200, {'total': 2, 'rows': [{'id': 1}]}), (200, {'status': 'error', 'messages': 'No'})):
            self.assertEqual(api.checkedout('LNLACC7'), {'status': 'error', 'messages': 'No'})
        with self.assertRaises(ValueError):
            api.checkedout('LNL7')

    @override_settings(SNIPE_URL='https://snipe.example/', SNIPE_API_KEY='key')
    def test_an_item_with_parts_of_its_answer_missing_still_has_a_price(self):
        for body, cost in (({'id': 7}, '0'), ({'id': 7, 'order_number': None}, '0'), ({'id': 7, 'order_number': ''}, '0'),
                           ({'id': 7, 'order_number': '12.50'}, '12.50')):
            with self.snipe((200, body)):
                found = api.get_item_info('LNLACC7')
            self.assertEqual((found['status'], found['resource_type'], found['asset_tag'], found['rental_cost']),
                             ('OK', 'accessory', 'LNLACC7', cost))
        for body, cost in (({'id': 3}, '0'), ({'id': 3, 'custom_fields': []}, '0'),
                           ({'id': 3, 'custom_fields': {'Rental Price': {'value': None}}}, '0'),
                           ({'id': 3, 'custom_fields': {'Rental Price': {'value': '40'}}}, '40')):
            with self.snipe((200, body)):
                found = api.get_item_info(1234)  # a tag read as a number
            self.assertEqual((found['status'], found['resource_type'], found['rental_cost']), ('OK', 'asset', cost))
        for status in (500, 404, 302):
            with self.snipe((status, {})):
                self.assertEqual(api.get_item_info('LNLACC7')['status'], 'error')
