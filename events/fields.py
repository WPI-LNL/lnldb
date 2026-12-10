"""Form fields for events: a choice list grouped under headings (``GroupedModelChoiceField``), and the old
workorder wizard's extras picker."""
from __future__ import absolute_import

from itertools import groupby

from django import forms

from .widgets import ExtraSelectorWidget


class ExtraSelectorField(forms.MultiValueField):
    """The old workorder wizard's extras picker. Unused."""

    def __init__(self, *args, **kwargs):
        fields = [forms.CharField(required=False) for _ in range(5)]

        self.choices = kwargs.pop("choices")
        super(ExtraSelectorField, self).__init__(fields, *args, **kwargs)
        self.widget = ExtraSelectorWidget(choices=self.choices)


# Based on http://djangosnippets.org/snippets/2622/, changed in two places: the iterator is
# forms.models.ModelChoiceIterator (forms.ModelChoiceIterator doesn't exist), and group_label is always a function.

class GroupedModelChoiceField(forms.ModelChoiceField):
    """A model choice field whose options are grouped under headings, for example locations by building."""

    def __init__(self, queryset, group_by_field, group_label=None, *args, **kwargs):
        """
        group_by_field is the name of a field on the model
        group_label is a function to return a label for each choice group
        """
        super(GroupedModelChoiceField, self).__init__(queryset, *args, **kwargs)
        self.group_by_field = group_by_field
        if group_label is None:
            self.group_label = lambda group: group
        else:
            self.group_label = group_label

    def _get_choices(self):
        """The same as ModelChoiceField's, except that it yields the choices in groups."""
        if hasattr(self, '_choices'):
            return self._choices
        return GroupedModelChoiceIterator(self)

    choices = property(_get_choices, forms.ModelChoiceField.choices)


class GroupedModelChoiceIterator(forms.models.ModelChoiceIterator):
    """Yields ``(heading, choices)`` pairs, ordered and grouped by the field's ``group_by_field``."""

    def __iter__(self):
        if self.field.empty_label is not None:
            yield (u"", self.field.empty_label)
        for group, choices in groupby(self.queryset.all().order_by(self.field.group_by_field),
                                      key=lambda row: getattr(row, self.field.group_by_field)):
            yield (self.field.group_label(group), [self.choice(ch) for ch in choices])


def get_key(row, field):
    """Follow a ``__`` lookup (or call a function) on a row. Unused; meant for grouping by a related field."""
    if callable(field):
        return field(row)

    for f in field.split("__"):
        row = getattr(row, f)
    # A related manager has to be called to give its value.
    if callable(row):
        row = row()
    return row
