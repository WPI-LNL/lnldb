"""Widgets from the old workorder wizard: an extras picker and a quantity-or-checkbox input. Unused by live pages."""
from django import forms
from django.forms import widgets
from django.utils.safestring import mark_safe


class ExtraSelectorWidget(widgets.MultiWidget):
    """A quantity box for each extra. Unused."""
    _choices = ()

    def __init__(self, choices, attrs=None):
        self._choices = choices
        _widgets = (
            widgets.CheckboxInput(attrs=attrs),
            widgets.TextInput()
        )
        super(ExtraSelectorWidget, self).__init__(_widgets, attrs=None)

    def render(self, name, value, attrs=None):
        output = []
        for id, zname in self._choices:
            # output.append('<div class="form-group"><label class="control-label" for="inputEmail">%s</label>
            # <div class="controls"><input type="text" name="extra_%s"></input></div></div>' % (zname,id))
            output.append(
                '<div><input class="form-control" type="text" name="extra_%s" value=0></input>'
                '<span class="form-text">%s</span></div><i class="bi bi-plus-lg" aria-hidden="true"></i>' % (id, zname))
        return mark_safe(self.format_output(output))

    def decompress(self, value):
        if value:
            return [value.id, value.count]
        return [None, None]


class ValueSelectWidget(forms.MultiWidget):
    """A quantity box and a checkbox, one of them hidden: the checkbox for yes-or-no extras, the box for counted
    ones."""

    def __init__(self, hidetext=False, disappear=False, *args, **kwargs):
        if hidetext:
            textattrs = {'value': 0, 'class': 'hide', "disappear": disappear}
            checkattrs = {"disappear": disappear}
        else:
            textattrs = {'value': 0, "disappear": disappear}
            checkattrs = {'class': 'hide', "disappear": disappear}

        widgets_override = (
            forms.TextInput(attrs=textattrs),
            forms.CheckboxInput(attrs=checkattrs)  # shown instead of the box for yes-or-no extras

        )
        super(ValueSelectWidget, self).__init__(widgets_override, *args, **kwargs)

    def decompress(self, value):
        if value:
            val = value.split(',')
            return [val[0], val[1]]
        else:
            return [None, None]


class ValueSelectField(forms.MultiValueField):
    """Pairs with ``ValueSelectWidget``: gives ``[quantity, ticked]``."""

    def __init__(self, fields=None, widget=None, hidetext=False, disappear=False, *args, **kwargs):
        # if not fields:
        fields = (
            forms.IntegerField(min_value=0, ),
            forms.BooleanField()
        )
        widget = ValueSelectWidget(hidetext=hidetext, disappear=disappear)
        # noinspection PyArgumentList
        super(ValueSelectField, self).__init__(fields=fields, widget=widget, *args, **kwargs)

    def compress(self, data_list):
        return data_list
