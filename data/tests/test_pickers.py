"""
The name pickers (django-ajax-selects): the site's own templates in ``site_tmpl/ajax_select/`` draw a field that takes
one value differently from one that takes several, and keep the ids ``ajax_select.js`` looks for. The × on each name
and the focus are ``static/js/lnl.js``, "Pickers".
"""
import ast
import os
import pathlib

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from django import forms
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse

from data.forms import FieldAccessForm, FieldAccessLevel
from events.models import Event2019
from events.tests.generators import Event2019Factory
from helpers.widgets import UNPICKED
from .util import ViewTestCase


class PickerForm(forms.Form):
    requester = AutoCompleteSelectField('Users', required=False)
    crew = AutoCompleteSelectMultipleField('Users', required=False)
    payer = AutoCompleteSelectField('Users', required=False, help_text="Who is billed.")


class ReadOnlyPickerForm(FieldAccessForm):
    contact = AutoCompleteSelectField('Users', required=False)

    class FieldAccess:
        anyone = FieldAccessLevel(lambda user, event: True, enable=['description'])

    class Meta:
        model = Event2019
        fields = ['description', 'contact']


class LookupTests(ViewTestCase):
    def ask(self, channel, term):
        return self.client.get(reverse('ajax_lookup', args=[channel]), {'term': term})

    def test_an_empty_search_finds_nothing(self):
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual([found['value'] for found in self.ask('Users', 'testuser').json()], [str(self.user)])
        for channel in ('Users', 'Members', 'Orgs'):
            self.assertEqual(self.ask(channel, '  ').json(), [], channel)

    def test_a_channel_there_is_not(self):
        self.assertEqual(self.ask('Nope', 'pat').status_code, 404)

    def test_a_read_only_picker_never_counts_as_changed(self):
        event = Event2019Factory.create(contact=self.user, description='Old')
        form = ReadOnlyPickerForm(self.user, {'description': 'New'}, instance=event)
        self.assertEqual(form.changed_data, ['description'])


class NoNumberTests(TestCase):
    """A picker's hidden value that isn't a number, which only a hand-altered post sends, is read as nothing picked: an
    error only where something must be picked."""

    def test_it_is_read_as_nothing_picked_and_the_form_draws_again(self):
        class Form(PickerForm):
            needed = AutoCompleteSelectField('Users')

        person = get_user_model().objects.create(username='pat')
        for wrong in ('abc', '\u00b2', '1 OR 1'):
            form = Form({'requester': wrong, 'needed': wrong, 'crew': '|%s|%d|' % (wrong, person.pk)})
            self.assertEqual(list(form.errors), ['needed'], wrong)
            self.assertEqual((form.cleaned_data['requester'], form.cleaned_data['crew']), (None, [str(person.pk)]))
            self.assertIn('pat', form.as_p())  # drawn again, with the one real person still in the box
        form = Form({'requester': person.pk, 'needed': str(person.pk), 'crew': '|%d|' % person.pk})
        self.assertTrue(form.is_valid())
        self.assertEqual((form.cleaned_data['requester'], form.cleaned_data['crew']), (person, [str(person.pk)]))

    def test_someone_deleted_while_the_form_was_open(self):
        class Form(PickerForm):
            trainees = AutoCompleteSelectMultipleField('Users')

        person, gone = [get_user_model().objects.create(username=name) for name in ('pat', 'sam')]
        gone_id = gone.pk
        gone.delete()
        form = Form({'requester': gone_id, 'crew': '|%d|%d|' % (person.pk, gone_id), 'trainees': '|%d|' % gone_id})
        self.assertEqual(form.errors, {'requester': ['That one has been deleted. Pick another.'],
                                       'trainees': ['This field is required.']})
        self.assertEqual(form.cleaned_data['crew'], [str(person.pk)])
        self.assertIn('pat', form.as_p())


class TypedOnlyTests(TestCase):
    """A name typed in a picker and never picked from its list."""

    @classmethod
    def setUpTestData(cls):
        cls.pat = get_user_model().objects.create_user('pat', first_name='Pat', last_name='Example')

    def test_it_is_an_error_and_comes_back_in_its_box(self):
        form = PickerForm({'requester': '', 'requester_text': 'Sam "Q"', 'crew': '|%d|' % self.pat.pk, 'crew_text': 'Rob'})
        self.assertEqual(form.errors, {'requester': [UNPICKED], 'crew': [UNPICKED]})
        html = form.as_p()
        self.assertRegex(html, r'<input type="text" name="requester_text"[^>]* value="Sam &quot;Q&quot;"')
        self.assertRegex(html, r'<input type="text" name="crew_text"[^>]* value="Rob"')
        self.assertIn('Pat', html)  # the one who was picked is still there

    def test_a_form_with_nothing_left_in_a_box_is_not_refused(self):
        pat, several = str(self.pat.pk), '|%d|' % self.pat.pk
        for sent in ({}, {'requester': '', 'requester_text': '', 'crew': '|', 'crew_text': '  '}, {'requester': pat, 'crew': several},
                     {'requester': pat, 'requester_text': 'Pat', 'crew': several, 'crew_text': str(self.pat)}):
            form = PickerForm(sent)
            self.assertTrue(form.is_valid(), (sent, form.errors))
            self.assertEqual(form.cleaned_data['requester'], self.pat if sent.get('requester') else None)

    def test_a_new_row_with_only_that_in_it_is_not_dropped(self):
        rows = forms.formset_factory(PickerForm, extra=2)
        for sent in ({'form-0-requester_text': 'Sam'}, {'form-1-crew_text': 'Sam'}):
            formset = rows(dict(sent, **{'form-TOTAL_FORMS': 2, 'form-INITIAL_FORMS': 0}))
            self.assertFalse(formset.is_valid(), sent)
            self.assertEqual(formset.total_error_count(), 1)


class PickerTests(TestCase):

    def draw(self, form):
        return Template('{% load crispy_forms_tags %}{{ form|crispy }}').render(Context({'form': form}))

    def test_one_value_and_several_are_drawn_differently(self):
        html = self.draw(PickerForm())
        self.assertIn('id="id_requester_wrapper" class="lnl-picker lnl-picker-one"', html)
        self.assertIn('id="id_crew_wrapper" class="lnl-picker lnl-picker-many"', html)

    def test_the_ids_the_library_script_looks_for_are_kept(self):
        html = self.draw(PickerForm())
        for name, kind in (('requester', 'autocompleteselect'), ('crew', 'autocompleteselectmultiple')):
            self.assertIn('id="id_%s_text"' % name, html)
            self.assertIn('id="id_%s" ' % name, html)
            self.assertIn('id="id_%s_on_deck" class="results_on_deck"' % name, html)
            self.assertIn('data-ajax-select="%s"' % kind, html)

    def test_the_box_says_what_to_do_in_place_of_the_librarys_help(self):
        html = self.draw(PickerForm())
        self.assertIn('id="id_requester_text"', html)
        self.assertIn('placeholder="Type to search"', html)
        self.assertIn('placeholder="Type to add one or more"', html)
        # The several-value field's own default help is crispy's, and lnl.js takes it away.
        self.assertEqual(html.count('Enter text to search.'), 1)

    def test_a_fields_own_help_still_shows(self):
        html = Template('{{ form.payer }}').render(Context({'form': PickerForm()}))
        self.assertIn('Who is billed.', html)

    def test_a_picker_with_help_of_its_own_leaves_it_to_the_form(self):
        """crispy prints a field's help under it, so a picker that prints it too shows it twice: every picker with a
        help_text in the code says ``show_help_text=False``."""
        missing = []
        root = pathlib.Path(__file__).resolve().parents[2]
        # Folders with none of our code are never opened: the virtualenv and the worktrees are most of the files here.
        skip = {'venv', '.venv', '.claude', '.git', 'migrations', 'node_modules', 'tests'}
        paths = []
        for folder, folders, names in os.walk(root):
            folders[:] = [name for name in folders if name not in skip]
            paths += [pathlib.Path(folder, name) for name in names if name.endswith('.py')]
        self.assertGreater(len(paths), 100)
        for path in paths:
            text = path.read_text(encoding='utf-8')
            if 'AutoCompleteSelect' not in text:  # reading a file as code is the slow part
                continue
            for node in ast.walk(ast.parse(text)):
                name = getattr(getattr(node, 'func', None), 'id', None) or getattr(getattr(node, 'func', None), 'attr', None)
                if not isinstance(node, ast.Call) or name not in ('AutoCompleteSelectField', 'AutoCompleteSelectMultipleField'):
                    continue
                given = {k.arg: k.value for k in node.keywords}
                quiet = given.get('show_help_text')
                if 'help_text' in given and not (isinstance(quiet, ast.Constant) and quiet.value is False):
                    missing.append('%s:%s' % (path.relative_to(root), node.lineno))
        self.assertEqual(missing, [])

    def test_chosen_names_come_before_the_box_to_add_another(self):
        pat = get_user_model().objects.create_user('pat', first_name='Pat', last_name='Example')
        html = self.draw(PickerForm(initial={'requester': pat.pk, 'crew': [pat.pk]}))
        crew = html[html.index('id="id_crew_wrapper"'):]
        self.assertLess(crew.index('id="id_crew_on_deck"'), crew.index('id="id_crew_text"'))
        self.assertIn('placeholder="Add another"', crew)
        # A one-value picker's chosen name is in its deck from the start, where it stands in for the box.
        self.assertIn('<div id="id_requester_on_deck" class="results_on_deck"><div>&nbsp;<strong>', html)
