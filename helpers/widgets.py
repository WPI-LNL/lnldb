"""Native browser date and time inputs.

The page sends the browser's own date and time boxes, with their values in the ISO formats the
inputs require. Django already reads them: a date's and a time's are among the input formats (the
site's own for a time, ``lnldb/formats/en/formats.py``), and a date with its time is ISO 8601, which
``DateTimeField`` tries before any format. On a computer, lnl.js ("Dates and times") puts flatpickr's calendar and clock in their
place, in the site's look; without JavaScript, and on a phone, the browser's own stay.

`use_native_date_widgets()` makes them the default for every form field that doesn't name a
widget of its own. Django admin passes its own widgets explicitly, so it is left alone.

`pickers_take_only_row_ids()` is the same kind of site-wide default for the name pickers.
"""
from django import forms

from helpers.util import row_id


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
    """A date box and a time box side by side, both native."""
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


def pickers_take_only_row_ids():
    """Make every name picker (django-ajax-selects) read only what could be a row's id (``helpers.util.row_id``) from
    what was sent. The picker's script only ever sends ids. Anything else, which takes a hand-altered post, is read as
    nothing picked, so the form answers as for an empty box. Left alone, the widget raises when the form is drawn
    again, and the forms that read a list of ids raise on the first word.

    A row deleted while the form was open is an error on a picker that takes one, and its box comes back empty. A picker
    that takes several goes on without it."""
    from ajax_select import registry
    from ajax_select.fields import (AutoCompleteSelectField, AutoCompleteSelectMultipleField,
                                    AutoCompleteSelectMultipleWidget, AutoCompleteSelectWidget)
    draw, clean_one, clean_several = (
        AutoCompleteSelectWidget.render, AutoCompleteSelectField.clean, AutoCompleteSelectMultipleField.clean)

    def one(self, data, files, name):
        value = data.get(name)
        return value if row_id(str(value)) is not None else None

    def several(self, data, files, name):
        return [pk for pk in str(data.get(name) or '').split('|') if row_id(pk) is not None]

    def draw_one(self, name, value, *args, **kwargs):
        try:
            return draw(self, name, value, *args, **kwargs)
        except Exception as error:
            if not isinstance(error.__cause__, IndexError):  # the widget's own "cannot find object"
                raise
            return draw(self, name, None, *args, **kwargs)

    def still_there(self, value):
        try:
            return clean_one(self, value)
        except forms.ValidationError:
            if value:
                raise forms.ValidationError("That one has been deleted. Pick another.")
            raise

    def those_still_there(self, value):
        if value:
            found = {str(row.pk) for row in registry.get(self.channel).get_objects(value)}
            value = [pk for pk in value if str(pk) in found]
        return clean_several(self, value)

    AutoCompleteSelectWidget.value_from_datadict = one
    AutoCompleteSelectWidget.render = draw_one
    AutoCompleteSelectField.clean = still_there
    AutoCompleteSelectMultipleWidget.value_from_datadict = several
    AutoCompleteSelectMultipleField.clean = those_still_there
