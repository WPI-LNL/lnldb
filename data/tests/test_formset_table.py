"""
The shared table of lines: the ``formset_table`` tag, and the pages outside finance that use it (an event's crew
chiefs, hours, attachments and charges, its services, office hours and PITs). The X and the Add button themselves are
``static/js/formset_rows.js``.
"""
import datetime

from django import forms
from django.template import Context, Template
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from data.tests.util import ViewTestCase
from events.models import EventArbitrary, OfficeHour
from events.tests.generators import Event2019Factory, LeadFactory, LocationFactory, ServiceFactory, term_around
from projection.models import PITLevel, PitInstance, Projectionist


class LineForm(forms.Form):
    """A row with a field of each kind the tag treats differently."""
    name = forms.CharField()
    cost = forms.IntegerField(label='Price each')
    token = forms.CharField(widget=forms.HiddenInput)


LineFormSet = forms.formset_factory(LineForm, extra=2, can_delete=True)


class FormsetTableTests(SimpleTestCase):

    def draw(self, formset, columns=''):
        template = Template('{% load lnldb_tags %}{% formset_table formset ' + columns + ' %}')
        return template.render(Context({'formset': formset}))

    def test_every_row_has_the_x_and_its_hidden_box(self):
        html = self.draw(LineFormSet(prefix='line'))
        # Two blank rows, and the empty one the Add button copies.
        self.assertEqual(html.count('lnl-row-drop'), 3)
        for number in ('0', '1', '__prefix__'):
            self.assertInHTML('<span class="lnl-row-flag"><input type="checkbox" name="line-%s-DELETE" '
                              'id="id_line-%s-DELETE"></span>' % (number, number), html)

    def test_the_add_button_names_the_formset_its_rows_and_its_empty_row(self):
        html = self.draw(LineFormSet(prefix='line'), 'add_label="Add a price"')
        self.assertIn('data-add-row="line" data-rows="#line-rows" data-empty="#line-empty"', html)
        self.assertIn('<tbody id="line-rows">', html)
        self.assertIn('<template id="line-empty">', html)
        self.assertIn('Add a price', html)

    def test_with_no_columns_every_visible_field_is_drawn_under_its_label(self):
        html = self.draw(LineFormSet(prefix='line'))
        self.assertInHTML('<tr><th>Name</th><th>Price each</th><th class="lnl-x-col"></th></tr>', html)
        self.assertIn('name="line-0-token"', html)

    def test_columns_are_drawn_in_the_order_given(self):
        html = self.draw(LineFormSet(prefix='line'), 'cost="Cost" name="Who"')
        self.assertInHTML('<tr><th>Cost</th><th>Who</th><th class="lnl-x-col"></th></tr>', html)

    def test_errors_go_under_the_row_by_column_name(self):
        formset = LineFormSet({'line-TOTAL_FORMS': 1, 'line-INITIAL_FORMS': 0, 'line-0-name': 'Cable'}, prefix='line')
        self.assertFalse(formset.is_valid())
        html = self.draw(formset, 'name="Name" cost="Cost"')
        self.assertEqual(html.count('lnl-row-errors'), 1)
        self.assertInHTML('<div>Cost: This field is required.</div>', html)
        self.assertInHTML('<div>Token: This field is required.</div>', html)


class FormsetPageTests(ViewTestCase):
    """ Every page outside finance with a table of lines draws the shared one, and its X removes a line. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.event = Event2019Factory.create(event_name='Spring Concert', uses_new_discounts=True)

    def test_pages_draw_the_shared_table(self):
        pit = Projectionist.objects.create(user=self.user)
        LeadFactory.create(event=self.event, crew_chief=self.user)
        ServiceFactory.create()  # the services page draws a table for each category with a service to add
        pages = [reverse(name, args=[self.event.pk]) for name in (
            'events:chiefs', 'events:files', 'events:services', 'events:oneoffs', 'events:rentals', 'events:occurrences',
            'my:hours-bulk')]
        pages += [reverse('my:office-hours'), reverse('projection:edit', args=[pit.pk])]
        for url in pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'data-add-row=', count=1)
                self.assertContains(response, 'lnl-row-drop')
                self.assertNotContains(response, 'Delete?')
        self.assertNotContains(self.client.get(reverse('projection:new')), 'data-add-row=')
        # Services have their own page, so New, Edit and Confirm have no table of them
        for url in (reverse('events:new'), reverse('events:edit', args=[self.event.pk]),
                    reverse('events:approve', args=[Event2019Factory.create(approved=False).pk])):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), 'data-add-row=')

    def test_removing_a_saved_line_deletes_it_and_a_new_one_is_left_out(self):
        kept = EventArbitrary.objects.create(event=self.event, key_name='Trucking', key_value=20)
        gone = EventArbitrary.objects.create(event=self.event, key_name='Typo', key_value=1)
        url = reverse('events:oneoffs', args=[self.event.pk])
        page = self.client.get(url)
        self.assertContains(page, '<tr data-saved>', count=2)
        prefix = page.context['formset'].prefix
        rows = ({'id': kept.pk, 'key_name': 'Trucking', 'key_value': 20, 'key_quantity': 1},
                {'id': gone.pk, 'key_name': 'Typo', 'key_value': 1, 'key_quantity': 1, 'DELETE': 'on'},
                # The page switches off the boxes of a new row that was removed, so only its DELETE arrives.
                {'DELETE': 'on'})
        data = {prefix + '-TOTAL_FORMS': 3, prefix + '-INITIAL_FORMS': 2}
        for number, row in enumerate(rows):
            data.update({'%s-%d-%s' % (prefix, number, name): value for name, value in row.items()})
        self.assertRedirects(self.client.post(url, data), reverse('events:detail', args=[self.event.pk]) + '#billing',
                             fetch_redirect_response=False)
        self.assertEqual(list(self.event.arbitraryfees.all()), [kept])

    def test_removing_office_hours_and_a_pit(self):
        hour = OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self), day=2,
                                         location=LocationFactory.create(setup_only=True),
                                         hour_start=datetime.time(8), hour_end=datetime.time(9))
        self.client.post(reverse('my:office-hours'), {
            'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 1, 'form-0-id': hour.pk, 'form-0-DELETE': 'on'})
        self.assertFalse(OfficeHour.objects.exists())

        pit = PitInstance.objects.create(projectionist=Projectionist.objects.create(user=self.user),
                                         pit_level=PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1),
                                         created_on=timezone.now())
        self.client.post(reverse('projection:edit', args=[pit.projectionist.pk]), {
            'nested-TOTAL_FORMS': 1, 'nested-INITIAL_FORMS': 1, 'nested-0-id': pit.pk, 'nested-0-DELETE': 'on'})
        self.assertFalse(PitInstance.objects.exists())
