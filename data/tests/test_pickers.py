"""
The name pickers (django-ajax-selects): the site's own templates in ``site_tmpl/ajax_select/`` draw a field that takes
one value differently from one that takes several, and keep the ids ``ajax_select.js`` looks for. The × on each name
and the focus are ``static/js/lnl.js``, "Pickers".
"""
import ast
import pathlib

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from django import forms
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import TestCase


class PickerForm(forms.Form):
    requester = AutoCompleteSelectField('Users', required=False)
    crew = AutoCompleteSelectMultipleField('Users', required=False)
    payer = AutoCompleteSelectField('Users', required=False, help_text="Who is billed.")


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
        for path in root.rglob('*.py'):
            if {'venv', '.venv', '.claude', 'migrations', 'node_modules', 'tests'} & set(path.relative_to(root).parts):
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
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
