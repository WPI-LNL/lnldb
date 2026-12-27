"""
The shared table of lines: the ``formset_table`` tag, and the pages outside finance that use it (an event's crew
chiefs, schedule, hours, attachments and charges, its services, office hours and PITs). The X and the Add button themselves are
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
        self.assertInHTML('<tr><th scope="col">Name</th><th scope="col">Price each</th>'
                          '<th scope="col" class="lnl-x-col"><span class="visually-hidden">Remove</span></th></tr>', html)
        self.assertIn('name="line-0-token"', html)

    def test_columns_are_drawn_in_the_order_given(self):
        html = self.draw(LineFormSet(prefix='line'), 'cost="Cost" name="Who"')
        self.assertInHTML('<tr><th scope="col">Cost</th><th scope="col">Who</th>'
                          '<th scope="col" class="lnl-x-col"><span class="visually-hidden">Remove</span></th></tr>', html)

    def test_errors_go_under_the_row_by_column_name(self):
        formset = LineFormSet({'line-TOTAL_FORMS': 1, 'line-INITIAL_FORMS': 0, 'line-0-name': 'Cable'}, prefix='line')
        self.assertFalse(formset.is_valid())
        html = self.draw(formset, 'name="Name" cost="Cost"')
        self.assertEqual(html.count('lnl-row-errors'), 1)
        # Django points the box at this id, so a screen reader says what is wrong with it.
        self.assertInHTML('<div id="id_line-0-cost_error">Cost: This field is required.</div>', html)
        self.assertRegex(html, r'<input[^>]*name="line-0-cost"[^>]*aria-describedby="id_line-0-cost_error"')
        self.assertInHTML('<div>Token: This field is required.</div>', html)


class HelpedForm(forms.Form):
    room = forms.CharField(help_text="Such as Campus Center 339")


class HelpTests(SimpleTestCase):
    def test_a_boxs_help_is_there_for_a_screen_reader(self):
        """Django points the box at the help by its id, and a table has no room to show it."""
        formset = forms.formset_factory(HelpedForm, extra=1, can_delete=True)(prefix='line')
        html = Template('{% load lnldb_tags %}{% formset_table formset %}').render(Context({'formset': formset}))
        self.assertIn('aria-describedby="id_line-0-room_helptext"', html)
        self.assertIn('<span class="visually-hidden" id="id_line-0-room_helptext">Such as Campus Center 339</span>', html)


class KindsForm(forms.Form):
    """A row with one control of each kind ``line_cell`` draws differently."""
    name = forms.CharField()
    size = forms.ChoiceField(choices=[('s', 'Small'), ('l', 'Large')])
    shown = forms.BooleanField(required=False)
    parts = forms.MultipleChoiceField(choices=[('1', 'Setup'), ('2', 'Show'), ('3', 'Strike')], required=False,
                                      widget=forms.CheckboxSelectMultiple)


KindsFormSet = forms.formset_factory(KindsForm, extra=1, can_delete=True)


class LineCellTests(SimpleTestCase):
    """ Each control in a table of lines: Bootstrap's look for its kind, its column's name, a switch, a fold. """

    def draw(self, formset):
        template = Template('{% load lnldb_tags %}{% formset_table formset name="Name" size="Size" shown="Show on '
                            'calendar" parts="Called for" %}')
        return template.render(Context({'formset': formset}))

    def bound(self, **row):
        data = {'kind-TOTAL_FORMS': 1, 'kind-INITIAL_FORMS': 0}
        data.update({'kind-0-%s' % name: value for name, value in row.items()})
        formset = KindsFormSet(data, prefix='kind')
        formset.is_valid()
        return formset

    def test_each_control_has_bootstraps_look_and_its_columns_name(self):
        html = self.draw(KindsFormSet(prefix='kind'))
        self.assertIn('<table class="table lnl-lines">', html)
        self.assertInHTML('<input type="text" name="kind-0-name" class="form-control" aria-label="Name" '
                          'id="id_kind-0-name">', html)
        self.assertIn('<select name="kind-0-size" class="form-select" aria-label="Size"', html)

    def test_a_yes_or_no_is_a_switch(self):
        html = self.draw(KindsFormSet(prefix='kind'))
        self.assertInHTML('<div class="form-check form-switch"><input type="checkbox" name="kind-0-shown" '
                          'class="form-check-input" aria-label="Show on calendar" role="switch" '
                          'id="id_kind-0-shown"></div>', html)

    def test_a_box_with_an_error_is_red(self):
        html = self.draw(self.bound(size='l'))
        self.assertIn('class="form-control is-invalid"', html)

    def test_several_boxes_fold_to_a_line_that_says_what_is_ticked(self):
        def summary(formset):
            html = self.draw(formset)
            start = html.index('<span class="lnl-choices-sum">') + len('<span class="lnl-choices-sum">')
            return html[start:html.index('</span>', start)]
        self.assertEqual(summary(KindsFormSet(prefix='kind')), 'None')
        self.assertEqual(summary(self.bound(name='Pat', size='s', parts=['2'])), '1 of 3')
        self.assertEqual(summary(self.bound(name='Pat', size='s', parts=['1', '2', '3'])), 'All')
        html = self.draw(KindsFormSet(prefix='kind'))
        self.assertIn('<button type="button" class="form-select" data-bs-toggle="dropdown" data-bs-auto-close="outside" '
                      'data-bs-popper-config=\'{"strategy":"fixed"}\' aria-expanded="false">'
                      '<span class="visually-hidden">Called for: </span>', html)
        # Each box is a line of the menu, drawn like the Columns menu's.
        self.assertInHTML('<label class="dropdown-item lnl-choices-item"><input type="checkbox" name="kind-0-parts" '
                          'value="2" class="form-check-input" id="id_kind-0-parts_1"> Show</label>', html)

    def test_a_menu_of_boxes_with_an_error_is_red(self):
        html = self.draw(self.bound(name='Pat', size='s', parts=['9']))
        self.assertIn('class="form-select is-invalid" data-bs-toggle="dropdown"', html)

    def test_a_field_can_say_what_none_and_all_mean(self):
        formset = KindsFormSet(prefix='kind')
        for form in formset:
            form.fields['parts'].none_text = form.fields['parts'].all_text = 'All occurrences'
        self.assertIn('data-none="All occurrences" data-all="All occurrences"', self.draw(formset))


class FormsetPageTests(ViewTestCase):
    """ Every page outside finance with a table of lines draws the shared one, and its X removes a line. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.event = Event2019Factory.create(event_name='Spring Concert', uses_new_discounts=True)

    def test_pages_draw_the_shared_table(self):
        term_around(timezone.localdate(), test=self)  # the office hours page needs a term around today to draw its table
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

    def test_more_lines_take_no_more_queries(self):
        # A dropdown fed from the database is read once for the table, not once a line.
        projectionist = Projectionist.objects.create(user=self.user)
        level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)

        def passed(n):
            for _ in range(n):
                PitInstance.objects.create(projectionist=projectionist, pit_level=level, created_on=timezone.localdate())
        url = reverse('projection:edit', args=[projectionist.pk])
        self.assertQueriesHold(url, passed)
        self.assertContains(self.client.get(url), '<option value="%d" selected>PIT 1 (P1)</option>' % level.pk, count=5)

    def test_a_table_opens_with_its_saved_lines_and_one_blank_line_only_when_it_has_none(self):
        url = reverse('events:oneoffs', args=[self.event.pk])
        self.assertEqual(self.client.get(url).context['formset'].total_form_count(), 1)
        EventArbitrary.objects.create(event=self.event, key_name='Trucking', key_value=20)
        EventArbitrary.objects.create(event=self.event, key_name='Parking', key_value=5)
        page = self.client.get(url)
        self.assertEqual(page.context['formset'].total_form_count(), 2)
        self.assertContains(page, '<tr data-saved>', count=2)

    def test_edit_crew_and_edit_schedule_have_cancel_and_say_what_they_are_for(self):
        for name, tab, sub in (('events:chiefs', '#crew', 'One row per person and department'),
                               ('events:occurrences', '#schedule', 'Setup, each show, strike')):
            with self.subTest(name=name):
                page = self.client.get(reverse(name, args=[self.event.pk]))
                self.assertContains(page, 'class="btn btn-outline-secondary lnl-form-cancel" href="%s"'
                                    % (reverse('events:detail', args=[self.event.pk]) + tab))
                self.assertContains(page, sub)

    def test_called_for_folds_to_all_occurrences(self):
        baker.make('events.EventOccurrence', event=self.event, name='Setup')
        baker.make('events.EventOccurrence', event=self.event, name='Show')
        page = self.client.get(reverse('events:chiefs', args=[self.event.pk]))
        self.assertContains(page, '<span class="lnl-choices-sum">All occurrences</span>')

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

    def test_a_saved_line_someone_else_removed_says_what_to_do(self):
        gone = EventArbitrary.objects.create(event=self.event, key_name='Typo', key_value=1)
        url = reverse('events:oneoffs', args=[self.event.pk])
        prefix, pk = self.client.get(url).context['formset'].prefix, gone.pk
        gone.delete()
        data = {'TOTAL_FORMS': 1, 'INITIAL_FORMS': 1, '0-id': pk, '0-key_name': 'Typo', '0-key_value': 1, '0-key_quantity': 1}
        page = self.client.post(url, {'%s-%s' % (prefix, name): value for name, value in data.items()})
        self.assertContains(page, 'Someone else removed it. Take the line out with its red ×.')
        self.assertNotContains(page, 'Select a valid choice')
        self.client.post(url, {'%s-%s' % (prefix, name): value for name, value in dict(data, **{'0-DELETE': 'on'}).items()})
        self.assertFalse(self.event.arbitraryfees.exists())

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
