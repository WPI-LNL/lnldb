"""``helpers/util.py``: following only this site's addresses, reading an id, and filling in a form class's arguments."""
from django import forms
from django.test import RequestFactory, SimpleTestCase

from .util import curry_class, own_page, row_id, row_ids


class OwnPageTests(SimpleTestCase):
    def test_only_a_page_of_this_site_is_followed(self):
        request = RequestFactory().get('/')
        for address, expected in (('/db/events/', '/db/events/'), ('http://testserver/db/', 'http://testserver/db/'),
                                  ('https://example.com/db/', '/db/'), ('//example.com', '/db/'), ('', '/db/'),
                                  (None, '/db/')):
            self.assertEqual(own_page(request, address, '/db/'), expected, address)


class RowIdTests(SimpleTestCase):
    def test_only_a_number_an_id_could_be_is_read(self):
        for text, expected in (('12', 12), (' 12 ', 12), ('', None), (None, None), ('abc', None), ('-1', None),
                               ('\u00b2', None), ('9' * 18, int('9' * 18)), ('9' * 19, None), ('9' * 5000, None)):
            self.assertEqual(row_id(text), expected, text)
        self.assertEqual(row_ids(['3', '\u00b2', '4']), [3, 4])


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
