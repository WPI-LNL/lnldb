"""Form tools shared across apps.

``FieldAccessForm`` decides field by field what one person may do on a form: edit, read only, or not see. Its
subclasses list ``FieldAccessLevel`` rules in an inner ``FieldAccess`` class; see the class for how they combine.
``LinesInlineFormSet`` and ``LinesModelFormSet`` are for a table of lines (the ``formset_table`` tag): opened, it shows
the saved lines and no blank ones. ``SplitDateTimeField`` is the date and time boxes every form uses. ``SecondarySubmit``,
``DeclineSubmit`` and ``DangerSubmit`` are the buttons that aren't gold. ``Section`` is a part of a long form under its
own heading, listed beside the form.
"""
import datetime

from crispy_forms.bootstrap import FormActions
from crispy_forms.layout import LayoutObject, Submit
from crispy_forms.utils import TEMPLATE_PACK, render_field
from django import forms
from django.core.exceptions import ValidationError
from django.forms import FileField
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.text import slugify

__author_orig__ = 'Killarny'
__author__ = 'Jake Merdich'
# FieldAccessForm comes from https://djangosnippets.org/snippets/1148/.


class SavedLinesFirst:
    """
    A table of lines opens with its saved lines and no blank ones under them; its Add button makes one when wanted.
    With nothing saved it opens with one blank line to start on. Mixed in before Django's formset class. A formset sent
    back keeps the lines the page sent, as Django counts them, and says so of one someone else has removed since.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.extra = 0 if self.initial_form_count() else 1

    def add_fields(self, form, index):
        super().add_fields(form, index)
        line = form.fields.get(self.model._meta.pk.name)
        if isinstance(line, forms.ModelChoiceField):  # the hidden box that says which saved line this is
            line.label = "This line"
            line.error_messages['invalid_choice'] = "Someone else removed it. Take the line out with its red ×."


class LinesInlineFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
    """An inline formset drawn as a table of lines (``SavedLinesFirst``)."""


class LinesModelFormSet(SavedLinesFirst, forms.BaseModelFormSet):
    """A model formset drawn as a table of lines (``SavedLinesFirst``)."""


class SplitDateTimeField(forms.SplitDateTimeField):
    """A date box and a time box. On the night the clocks go back, a time in the hour that comes twice is read as the first
    of the two, where Django refuses it. A time in the hour skipped in spring is still refused, and so is one past the
    last day a computer can hold, the end of the year 9999 in UTC."""

    def compress(self, data_list):
        if data_list and not any(value in self.empty_values for value in data_list):
            typed = datetime.datetime.combine(*data_list)
            moment = timezone.make_aware(typed)
            # Through UTC, where a time that doesn't exist comes back as another one
            try:
                utc = moment.astimezone(datetime.timezone.utc)
            except OverflowError:
                raise ValidationError(self.error_messages['invalid_date'], code='invalid_date') from None
            if timezone.make_naive(utc) == typed:
                return moment
        return super().compress(data_list)


class SecondarySubmit(Submit):
    """A second way to save, drawn as the site's gray button: a group of buttons has one gold one. crispy adds
    ``btn-primary`` to every ``Submit``, so a color is a subclass and never a ``css_class``."""
    field_classes = 'btn btn-outline-secondary'


class DeclineSubmit(Submit):
    """The button that turns something down (Decline, Revoke)."""
    field_classes = 'btn btn-outline-danger'


class DangerSubmit(Submit):
    """The last step of deleting, removing or canceling."""
    field_classes = 'btn btn-danger'


def form_footer(return_text="Save", *args):
    """A form's Save button row, with any other buttons after it."""
    return FormActions(
        Submit('save', return_text), *args
    )


class FieldAccessLevel:
    """One rule for a ``FieldAccessForm``: if ``rule(user, instance)`` is true, the fields in ``enable`` become
    editable and the fields in ``exclude`` are removed."""

    def __init__(self, rule, enable=None, exclude=None):
        self.rule = rule
        self.enable = enable
        self.exclude = exclude


class FieldAccessForm(forms.ModelForm):
    """A model form whose fields are editable, read-only or removed, depending on who is filling it in.

    Every ``FieldAccessLevel`` whose rule passes adds its fields. A field some passing level excludes is removed. A
    field some passing level enables is editable. Every other field is shown read-only and ignored on save. A
    superuser can edit everything. The form keeps the person as ``self.user``.

    Example:

    class MyForm(FieldAccessForm):
        class FieldAccess:
            staff = FieldAccessLevel(lambda u, i: u.is_staff,
                enable = ('field1', 'field2'),
                exclude = ('field3',))
    """

    def __init__(self, request_user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = request_user
        if self.user.is_superuser:
            return
        instance = kwargs.get('instance')
        # Rules can be on the form or on the model.
        holders = [getattr(self, 'FieldAccess', None), getattr(self.Meta.model, 'FieldAccess', None)]
        levels = [getattr(holder, name) for holder in holders if holder for name in dir(holder) if not name.startswith('_')]
        passing = [level for level in levels if level.rule(self.user, instance)]
        enable = [name for level in passing for name in level.enable or ()]
        exclude = [name for level in passing for name in level.exclude or ()]

        # Remove the excluded fields, and make every field that wasn't enabled read-only.
        for field_name, field in list(self.fields.items()):
            if field_name in exclude:
                self.fields.pop(field_name)
            elif field_name not in enable:
                field.widget.attrs['readonly'] = 'readonly'
                field.widget.attrs['disabled'] = 'disabled'
                field.disabled = True
                field.required = False
                field.value = getattr(instance, field_name, '')

    @cached_property
    def changed_data(self):
        """Never a read-only field: a people picker counts as changed when the browser sends nothing for it."""
        return [name for name in super().changed_data if not self.fields[name].disabled]

    def _clean_fields(self):
        # Kept instead of Django's own, which cleans a locked field from its saved value: that crashes on a new record's
        # many-to-many fields, refuses the client picker's saved object, and runs clean_<name> and model checks on boxes
        # the person can't change. Tried and taken back 2026-12-28.
        for name, field in self.fields.items():
            # A read-only field is skipped: what the browser sent for it is ignored.
            if field.disabled:
                continue

            value = field.widget.value_from_datadict(self.data, self.files, self.add_prefix(name))
            try:
                if isinstance(field, FileField):
                    initial = self.initial.get(name, field.initial)
                    value = field.clean(value, initial)
                else:
                    value = field.clean(value)
                self.cleaned_data[name] = value
                if hasattr(self, 'clean_%s' % name):
                    value = getattr(self, 'clean_%s' % name)()
                    self.cleaned_data[name] = value
            except ValidationError as e:
                self.add_error(name, e)


class DynamicFieldContainer(LayoutObject):
    """A crispy-forms layout piece that draws its fields only if the form still has them, so a layout can name
    fields a ``FieldAccessForm`` may have removed."""

    def __init__(self, *fields):
        self.fields = fields

    def render(self, form, context, template_pack=TEMPLATE_PACK):
        # A field removed for this person is skipped by name. Any other trouble is a bug and has to reach the error page.
        return ''.join(render_field(field, form, context, template_pack=template_pack) for field in self.fields
                       if not isinstance(field, str) or field in form.fields)


class Section(LayoutObject):
    """
    A part of a form in parts, under its own heading, in place of a tab: every field stays on the page, findable by
    scrolling, and the page lists the form's sections at its left (``lnldb_tags.form_sections`` and
    ``partials/_form_nav.html``), marking the one on screen and how many boxes in each need fixing. A field the form no
    longer has (``FieldAccessForm`` removed it) is left out, and a section left with nothing draws nothing.
    """

    def __init__(self, name, *fields, css_id=None):
        self.name = name
        self.fields = list(fields)
        self.css_id = css_id or slugify(name)

    def names(self):
        """The form fields this section names, however deep in it."""
        return [pointer.name for pointer in self.get_field_names()]

    def present(self, form):
        """Whether the form still has any field this section names."""
        return any(name in form.fields for name in self.names())

    def render(self, form, context, template_pack=TEMPLATE_PACK, **kwargs):
        if not self.present(form):
            return ''
        inside = DynamicFieldContainer(*self.fields).render(form, context, template_pack)
        return format_html('<section class="lnl-form-section" id="{0}" aria-labelledby="{0}-title">'
                           '<h2 class="lnl-section-title" id="{0}-title">{1}</h2>{2}</section>',
                           self.css_id, self.name, mark_safe(inside))
