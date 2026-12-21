"""
The form templates this site has instead of Django's own, held to what Django draws.
"""
from django import forms
from django.forms.renderers import DjangoTemplates, TemplatesSetting
from django.test import SimpleTestCase


class TaggedSelect(forms.Select):
    """ A select whose options carry attributes of their own, as finance's fund and line pickers do. """

    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option['attrs'].update({'data-note': 'a "quoted" & <odd> one', 'hidden': True, 'disabled': False})
        return option


class SelectTemplateTests(SimpleTestCase):
    """ ``site_tmpl/django/forms/widgets/select.html``. """
    choices = [('', '---------'), ('Lights & sound', [(1, 'One'), (2, '<Two>')]), (3, 'Three')]

    def test_it_draws_what_djangos_does(self):
        for widget in (forms.Select, TaggedSelect, forms.SelectMultiple):
            for chosen in (None, 2, '3', [1, 3]):
                with self.subTest(widget=widget.__name__, chosen=chosen):
                    select = widget(attrs={'class': 'form-select', 'required': True, 'disabled': False},
                                    choices=self.choices)
                    self.assertHTMLEqual(select.render('pick', chosen, renderer=TemplatesSetting()),
                                         select.render('pick', chosen, renderer=DjangoTemplates()))
