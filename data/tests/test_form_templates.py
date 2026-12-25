"""
The form templates this site has instead of Django's own, held to what Django draws.
"""
from crispy_forms.helper import FormHelper
from crispy_forms.utils import render_crispy_form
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


class Kept:
    """ A file a row already has, as a form sees it: where it is stored, and the page that sends it. """
    name = 'receipts/2026/12/Qx7random.pdf'
    url = '/files/7/'

    def __init__(self, instance=None):
        self.instance = instance

    def __str__(self):
        return self.name


class FileForm(forms.Form):
    scan = forms.FileField(required=False, help_text="A PDF or a picture.")
    photo = forms.FileField()
    many = forms.FileField(required=False, widget=forms.FileInput(attrs={'accept': '.csv'}))


class FileBoxTests(SimpleTestCase):
    """ ``lnldb_tags.file_box`` and ``site_tmpl/bootstrap5/layout/field_file.html``: a kept file in any form. """

    def draw(self, **initial):
        form = FileForm(initial=initial)
        form.helper = FormHelper()
        form.helper.form_tag = False
        return render_crispy_form(form)

    def test_a_kept_file_is_a_link_by_name_never_by_where_it_is_stored(self):
        page = self.draw(scan=Kept(), photo=Kept())
        self.assertNotIn('Currently', page)
        self.assertNotIn('receipts/2026', page)
        self.assertInHTML('<a href="/files/7/">Qx7random.pdf</a>', page, count=2)
        # It can be taken off only where the field may be left empty, by the tick Django's own widget reads.
        self.assertInHTML('<label class="lnl-file-clear"><input type="checkbox" class="form-check-input" '
                          'name="scan-clear" id="scan-clear_id"> Remove</label>', page)
        self.assertNotIn('photo-clear', page)
        self.assertIn('A PDF or a picture.', page)
        cleaned = FileForm({'scan-clear': 'on'}, initial={'scan': Kept(), 'photo': Kept()})
        self.assertTrue(cleaned.is_valid(), cleaned.errors)
        self.assertIs(cleaned.cleaned_data['scan'], False)  # Django's word for "take it off"

    def test_a_row_that_keeps_the_uploaded_name_shows_that(self):
        """ An event's and a meeting's files are stored under a random name, with the real one beside it. """
        class Row:
            file_name = 'Stage plot.pdf'
        page = self.draw(scan=Kept(Row()))
        self.assertInHTML('<a href="/files/7/">Stage plot.pdf</a>', page)
        self.assertNotIn('Qx7random', page)

    def test_with_nothing_kept_it_is_the_plain_box(self):
        page = self.draw()
        self.assertNotIn('lnl-file-kept', page)
        self.assertInHTML('<input type="file" name="scan" class="form-control" id="id_scan" aria-describedby="id_scan_helptext">', page)
        self.assertInHTML('<input type="file" name="photo" class="form-control" id="id_photo" required>', page)
        self.assertInHTML('<input type="file" name="many" class="form-control" id="id_many" accept=".csv">', page)

    def test_a_refused_file_is_marked(self):
        form = FileForm({}, {})
        form.helper = FormHelper()
        page = render_crispy_form(form)
        self.assertIn('class="form-control is-invalid"', page)
        self.assertIn('This field is required.', page)
