from django import forms
from django.test import SimpleTestCase

from .util import curry_class


class EventForm(forms.Form):
    """ A form that takes an extra constructor argument, as the event formsets' forms do """
    name = forms.CharField()

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)


class CurryClassTests(SimpleTestCase):
    def test_the_filled_in_argument_reaches_the_form(self):
        form = curry_class(EventForm, event='spring show')(data={'name': 'x'})
        self.assertEqual(form.event, 'spring show')
        self.assertTrue(form.is_valid())

    def test_each_form_of_a_formset_gets_the_argument(self):
        # Formsets call self.form(...). From Python 3.14 a functools.partial stored like this
        # binds like a method, and the formset arrived as the form's event.
        formset_class = forms.formset_factory(EventForm, extra=2)
        formset_class.form = curry_class(EventForm, event='spring show')
        formset = formset_class()
        self.assertEqual([f.event for f in formset.forms], ['spring show', 'spring show'])
        self.assertEqual(formset.empty_form.event, 'spring show')

    def test_it_is_still_the_same_kind_of_form(self):
        curried = curry_class(EventForm, event='spring show')
        self.assertTrue(issubclass(curried, EventForm))
        self.assertEqual(curried.__name__, 'EventForm')
        self.assertIn('name', curried.base_fields)

    def test_arguments_given_later_win(self):
        form = curry_class(EventForm, event='spring show')(event='fall show')
        self.assertEqual(form.event, 'fall show')
