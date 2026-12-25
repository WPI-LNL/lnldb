"""Phone numbers in one form: a US number as (508) 555-0100, anything else as typed."""
from django.test import TestCase

from data.phones import tidy


class TidyTests(TestCase):
    def test_a_us_number_however_typed(self):
        for typed in ('5085550100', '508-555-0100', '(508) 555 0100', '(508)555-0100', '508.555.0100',
                      '+1 508 555 0100', '1-508-555-0100', ' (508) 555-0100 '):
            self.assertEqual(tidy(typed), '(508) 555-0100', typed)

    def test_anything_else_is_kept_as_typed(self):
        for typed in ('', None, '(', '-', 'N/A', 'x1234', '(508) 5', '508 555 0100 x12', '+44 20 7946 0958',
                      '555-0100', '01 42 68 53 00', '000 000 0000', '139 2345 6789', '15085550100'):
            self.assertEqual(tidy(typed), typed, typed)

    def test_people_and_clients_are_tidied_when_saved(self):
        from events.tests.generators import OrgFactory, UserFactory
        person = UserFactory(phone='508.555.0100')
        client = OrgFactory(phone='+1 508 555 0199')
        person.refresh_from_db()
        client.refresh_from_db()
        self.assertEqual((person.phone, client.phone), ('(508) 555-0100', '(508) 555-0199'))
