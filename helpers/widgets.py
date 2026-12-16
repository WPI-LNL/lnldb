"""Native browser date and time inputs.

The page sends the browser's own date and time boxes, with their values in the ISO formats the
inputs require; Django already parses them, since they are the first entries of the default input
formats. On a computer, lnl.js ("Dates and times") puts flatpickr's calendar and clock in their
place, in the site's look; without JavaScript, and on a phone, the browser's own stay.

`use_native_date_widgets()` makes them the default for every form field that doesn't name a
widget of its own. Django admin passes its own widgets explicitly, so it is left alone.
"""
from django import forms


class NativeDateInput(forms.DateInput):
    """``<input type="date">``."""
    input_type = 'date'

    def __init__(self, attrs=None, format=None):
        super().__init__(attrs, format=format or '%Y-%m-%d')


class NativeTimeInput(forms.TimeInput):
    """``<input type="time">``."""
    input_type = 'time'

    def __init__(self, attrs=None, format=None):
        super().__init__(attrs, format=format or '%H:%M')


class NativeDateTimeInput(forms.DateTimeInput):
    """``<input type="datetime-local">``."""
    input_type = 'datetime-local'

    def __init__(self, attrs=None, format=None):
        super().__init__(attrs, format=format or '%Y-%m-%dT%H:%M')


class NativeSplitDateTimeWidget(forms.SplitDateTimeWidget):
    """A date box and a time box side by side, as before, but both native."""
    template_name = 'widgets/split_datetime.html'

    def __init__(self, attrs=None, date_format=None, time_format=None, date_attrs=None, time_attrs=None):
        widgets = (
            NativeDateInput(attrs=attrs if date_attrs is None else date_attrs, format=date_format),
            NativeTimeInput(attrs=attrs if time_attrs is None else time_attrs, format=time_format),
        )
        forms.MultiWidget.__init__(self, widgets)


def use_native_date_widgets():
    """Make the native inputs the default widgets for date and time form fields."""
    forms.DateField.widget = NativeDateInput
    forms.TimeField.widget = NativeTimeInput
    forms.DateTimeField.widget = NativeDateTimeInput
    forms.SplitDateTimeField.widget = NativeSplitDateTimeWidget
