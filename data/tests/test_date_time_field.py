"""The date and time boxes every form uses (``data.forms.SplitDateTimeField``)."""
import datetime

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from data.forms import SplitDateTimeField


class LastDayTests(SimpleTestCase):
    def test_a_time_past_the_last_day_a_computer_holds_is_an_ordinary_error(self):
        """New York is behind UTC, so the last evening of 9999 is already the year 10000 there."""
        for required in (True, False):
            field = SplitDateTimeField(required=required)
            with self.assertRaisesMessage(ValidationError, 'Enter a valid date.'):
                field.clean(['9999-12-31', '23:59'])
        self.assertEqual(field.clean(['9999-12-31', '18:59']).replace(tzinfo=None), datetime.datetime(9999, 12, 31, 18, 59))
