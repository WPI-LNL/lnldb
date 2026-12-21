"""Form fields for events: a choice list grouped under headings (``GroupedModelChoiceField``)."""
from itertools import groupby

from django import forms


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
        name = self.field.group_by_field
        for group, choices in groupby(self.queryset.select_related(name).order_by(name),
                                      key=lambda row: getattr(row, name)):
            yield (self.field.group_label(group), [self.choice(ch) for ch in choices])
