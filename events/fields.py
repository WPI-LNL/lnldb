"""Form fields for events: a choice list grouped under headings (``GroupedModelChoiceField``), and the Workday fund an
event or a client pays from (``WorkdayFundField``)."""
from itertools import groupby

from django import forms


class WorkdayFundField(forms.TypedChoiceField):
    """A Workday fund, picked from the list in the admin and kept as its number. Its form calls ``keep_fund``."""

    def __init__(self, **kwargs):
        super().__init__(coerce=int, empty_value=None, **kwargs)


def keep_fund(form):
    """Offer the Workday funds in use, and the one the record already has, so a retired one isn't lost at the next save."""
    from finance.models import workday_fund_choices
    if 'workday_fund' in form.fields:
        field = form.fields['workday_fund']
        field.choices = [('', "Choose a fund" if field.required else "No fund"), *workday_fund_choices(form.instance.workday_fund)]


# Based on http://djangosnippets.org/snippets/2622/, changed in two places: the iterator is
# forms.models.ModelChoiceIterator (forms.ModelChoiceIterator doesn't exist), and group_label is always a function.

class GroupedModelChoiceField(forms.ModelChoiceField):
    """A model choice field whose options are grouped under headings, for example locations by building."""

    def __init__(self, queryset, group_by_field, group_label=None, *args, **kwargs):
        """
        group_by_field is the name of a field on the model
        group_label is a function to return a label for each choice group
        """
        super().__init__(queryset, *args, **kwargs)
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
            yield ("", self.field.empty_label)
        name = self.field.group_by_field
        for group, choices in groupby(self.queryset.select_related(name).order_by(name),
                                      key=lambda row: getattr(row, name)):
            yield (self.field.group_label(group), [self.choice(ch) for ch in choices])
