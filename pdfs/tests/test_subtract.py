"""The ``sub`` filter the bill PDFs use."""
from decimal import Decimal

from django.test import SimpleTestCase

from pdfs.templatetags.subtract import sub


class SubTests(SimpleTestCase):

    def test_numbers_subtract_and_anything_else_gives_nothing(self):
        self.assertEqual(sub(0, Decimal('12.50')), Decimal('-12.50'))
        self.assertEqual(sub('10', '3'), 7)
        self.assertEqual(sub('ab', 'cd'), '')
        self.assertEqual(sub(None, 2), '')
