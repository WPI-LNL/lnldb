"""What checking a thing out of a box has in common, for the lockbox's key rings (``access/lockbox.py``) and the charger's
radios (``accounts/radios.py``): the button names, which things a check found missing, the form that ticks what is
there, and narrowing the log. Who may hold one, who is told and the rest of each move stay in those two modules."""
from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout, Submit
from django import forms
from django.db.models import Q

from helpers.util import row_id

#: The kind of move that happens away from the box, so it ticks nothing (``BoxEvent.HAND_OFF``, ``RadioMove.HAND_OFF``).
HAND_OFF = 'hand-off'

#: The button and page title for each kind of move.
VERBS = {'out': "Check out", 'in': "Check in", HAND_OFF: "Hand off"}


def missing_from(expected, ticked, shown=None):
    """Those of ``expected`` that weren't ticked. ``shown`` is the pks (as text) the page asked about, or None when it
    didn't say: something put back since the page was drawn isn't missing for want of a tick."""
    return {other for other in expected if shown is None or str(other.pk) in shown} - set(ticked)


def narrow_log(log, request, what):
    """The newest 100 of ``log``, kept to one thing with ``?<what>=<id>`` or one person with ``?person=<id>``, and
    whether either narrowed it. ``what`` is the log's field for the thing moved, which is also the address's word."""
    thing, person = row_id(request.GET.get(what)), row_id(request.GET.get('person'))
    if thing is not None:
        log = log.filter(**{what: thing})
    if person is not None:
        log = log.filter(Q(by=person) | Q(to=person))
    return log[:100], thing is not None or person is not None


class TickedMoveForm(forms.Form):
    """Checking a thing out or in, with the others that should be in the box, which start unticked so each is looked
    for; or handing it off, to whom. A subclass adds the field to tick, names it in ``ticks``, and checks ``to``."""
    to = AutoCompleteSelectField('Members', label="Hand it to")
    shown = forms.CharField(required=False, widget=forms.HiddenInput)  # the things the page asks about
    #: The name of the subclass's ModelMultipleChoiceField of things to tick.
    ticks = None

    def __init__(self, expected, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(['to', self.ticks, 'shown'])
        self.fields[self.ticks].queryset = expected
        self.fields['shown'].initial = ' '.join(str(other.pk) for other in self.fields[self.ticks].queryset)
        if kind != HAND_OFF:
            del self.fields['to']
        if kind == HAND_OFF or not self.fields[self.ticks].queryset.exists():
            del self.fields[self.ticks]  # a hand-off happens away from the box; with every other one out, none to tick
        self.helper = FormHelper()
        self.helper.layout = Layout(*(Field(name, wrapper_class='lnl-tick-tiles') if name == self.ticks else name
                                      for name in self.fields), FormActions(Submit('save', VERBS[kind])))

    def clean_shown(self):
        """The things the page asked about, or None when it didn't say."""
        return self.cleaned_data['shown'].split() if self.add_prefix('shown') in self.data else None
