"""
Forms in parts (``data.forms.Section``): every part on the page under its own heading, listed at the left
(``lnldb_tags.form_sections``, ``partials/_form_nav.html``), in place of tabs that hid them.
"""
import logging

from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout
from django import forms
from django.template import Context, Template
from django.test import SimpleTestCase
from django.urls import reverse

from data.forms import Section
from data.templatetags.lnldb_tags import form_sections
from data.tests.util import ViewTestCase
from events.tests.generators import Event2019Factory, OrgFactory
from events.states import State


class PartsForm(forms.Form):
    name = forms.CharField()
    email = forms.EmailField(required=False)
    notes = forms.CharField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(Section('Contact details', 'name', 'email'), Section('Notes', 'notes'))


class SectionTests(SimpleTestCase):

    def draw(self, form):
        return Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))

    def test_each_part_is_a_section_under_its_heading(self):
        html = self.draw(PartsForm())
        self.assertIn('<section class="lnl-form-section" id="contact-details" aria-labelledby="contact-details-title">'
                      '<h2 class="lnl-section-title" id="contact-details-title">Contact details</h2>', html)
        self.assertIn('id="id_notes"', html)
        self.assertNotIn('tab-pane', html)

    def test_a_part_with_nothing_left_in_it_draws_nothing_and_is_not_listed(self):
        form = PartsForm()
        del form.fields['notes']
        self.assertNotIn('id="notes"', self.draw(form))
        self.assertEqual([section['title'] for section in form_sections(form)], ['Contact details'])

    def test_a_removed_field_draws_nothing_and_the_rest_of_its_part_stays(self):
        form = PartsForm()
        del form.fields['email']
        # crispy warns on the root logger when it is handed a field the form lacks. Other test modules switch warnings
        # off for the whole run, so they are on again for this test, or it could never fail.
        self.addCleanup(logging.disable, logging.root.manager.disable)
        logging.disable(logging.NOTSET)
        with self.assertNoLogs(level='WARNING'):
            html = self.draw(form)
        self.assertIn('id="id_name"', html)
        self.assertNotIn('id="id_email"', html)

    def test_an_error_while_drawing_a_field_is_not_hidden(self):
        """ Only a removed field is skipped: a real fault must reach the error page, not empty the form. """
        class Broken(forms.TextInput):
            def render(self, *args, **kwargs):
                raise ValueError('a fault in a widget')
        form = PartsForm()
        form.fields['email'].widget = Broken()
        with self.assertRaises(ValueError):
            self.draw(form)

    def test_the_list_counts_the_boxes_to_fix_in_each_part(self):
        form = PartsForm({'name': '', 'email': 'not an email', 'notes': ''})
        self.assertFalse(form.is_valid())
        self.assertEqual(form_sections(form), [{'key': 'contact-details', 'title': 'Contact details', 'errors': 2},
                                               {'key': 'notes', 'title': 'Notes', 'errors': 0}])

    def test_a_form_not_in_parts_lists_none(self):
        self.assertEqual(form_sections(forms.Form()), [])


class FormInPartsPageTests(ViewTestCase):

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def test_edit_client_lists_its_parts_at_the_left(self):
        client = OrgFactory.create()
        page = self.client.get(reverse('orgs:edit', args=[client.pk]))
        self.assertContains(page, '<nav class="lnl-form-nav" aria-label="Parts of this form">')
        for key in ('notes', 'contact', 'options', 'money', 'people'):
            self.assertContains(page, 'data-section="%s"' % key)
        self.assertNotContains(page, 'nav-tabs')
        self.assertContains(page, '<h1 class="lnl-page-title">Edit client</h1>', html=True)

    def test_confirm_event_lists_its_parts_and_its_services(self):
        event = Event2019Factory.create(state=State.REQUESTED)
        page = self.client.get(reverse('events:approve', args=[event.pk]))
        self.assertContains(page, 'data-section="event"')
        self.assertContains(page, '<a href="#services" data-section="services">Services</a>', html=True)
        self.assertNotContains(page, 'nav-tabs')

    def test_edit_member_is_in_parts_with_groups_to_tick(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Active')[0])
        page = self.client.get(reverse('accounts:update', args=[self.user.pk]))
        for key in ('name-and-login', 'contact', 'student', 'membership'):
            self.assertContains(page, 'data-section="%s"' % key)
        self.assertRegex(page.content.decode(), r'<input type="checkbox"[^>]*name="groups"')
        self.assertContains(page, 'value="Save changes"')
        self.assertNotContains(page, 'carrier')
        self.assertNotContains(page, 'col-lg-2')


class MeetingPageTests(ViewTestCase):

    def test_a_meeting_is_read_in_tabs(self):
        from model_bakery import baker
        self.user.is_superuser = True
        self.user.save()
        meeting = baker.make('meetings.Meeting', meeting_type=baker.make('meetings.MeetingType'))
        page = self.client.get(reverse('meetings:detail', args=[meeting.pk]))
        self.assertContains(page, '<ul class="nav nav-tabs lnl-scroll-tabs" id="meetingtabs">')
        self.assertNotContains(page, 'nav-pills')
