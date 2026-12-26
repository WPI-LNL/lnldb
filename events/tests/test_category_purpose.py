"""Service categories, PIT levels and LNL's own client are found by what they are for: calling one something else changes
no price, page or list, and one the site needs can't be deleted."""
import datetime
from decimal import Decimal
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from data.search import Events
from data.tests.util import ViewTestCase
from events import lookups, pricing
from events.models import (Category, ClientCategory, Event2019, Event, ExtraInstance, Lighting, LocationRole, Sound)
from events.tests.generators import CategoryFactory, OrgFactory, ServiceFactory, UserFactory
from finance.activity import load_work
from finance.models import ServiceColor, _services_of, reset_finance_cache, service_colors
from finance.tests.test_activity import TODAY, Catalog, EventFactory, show, when
from projection.models import PITLevel, PitInstance, Projectionist, grid_levels, holding


def rename_every_category():
    for category in Category.objects.all():
        category.name = 'Kind %d' % category.pk
        category.save()


class RenamedCategoryTests(Catalog, TestCase):
    def setUp(self):
        self.addCleanup(reset_finance_cache)
        reset_finance_cache()
        self.build_catalog()
        self.old = self.book(show('Gala', when(2026, 3, 1)), self.l2, self.s2, self.dp, self.pd, haze=2)
        stage = {'longname': 'Level', 'base_cost': Decimal('200.00'), 'addtl_cost': 0}
        self.ancient = show('Battle of the Bands', when(2015, 3, 1), model=EventFactory,
                            lighting=Lighting.objects.create(category=self.lighting, **stage),
                            sound=Sound.objects.create(category=self.sound, **stage))
        ExtraInstance.objects.create(event=self.ancient, extra=self.haze, quant=2)

    def figures(self):
        old, ancient = Event2019.objects.get(pk=self.old.pk), Event.objects.get(pk=self.ancient.pk)
        return (old.discount_value, old.cost_total, ancient.cost_lighting_extras, ancient.cost_total,
                {work.event.pk: [line.net for line in work.lines] for work in load_work(today=TODAY)})

    def test_an_old_event_comes_to_the_same_whatever_its_categories_are_called(self):
        """ By the model and by finance's copy, on both old kinds of event, before and after its prices are frozen. """
        for frozen in (False, True):
            with self.subTest(frozen=frozen):
                if frozen:
                    pricing.freeze(self.old)
                before = self.figures()
                self.assertEqual(before[:4], (Decimal('120.00'), Decimal('780.00'), Decimal('50.00'), Decimal('390.00')))
                rename_every_category()
                self.assertEqual(self.figures(), before)

    def test_splitting_a_category_keeps_the_discount(self):
        """ Two may have one purpose, on purpose: a service moved to the new one is still lighting to an old event. """
        self.l2.category = Category.objects.create(name='Moving lights', purpose='lighting')
        self.l2.save()
        self.assertEqual(self.figures()[:2], (Decimal('120.00'), Decimal('780.00')))

    def test_the_old_events_are_found_by_a_renamed_service(self):
        rename_every_category()
        self.lighting.refresh_from_db()
        self.power.refresh_from_db()
        for category, found in ((self.lighting, {self.old.pk, self.ancient.pk}), (self.power, {self.old.pk})):
            events = Events().apply_filters(Events().model().objects.all(), {'service': category.name})
            self.assertEqual({event.pk for event in events}, found)

    def test_the_workorder_still_says_what_an_old_event_asked_for(self):
        self.ancient.lighting_reqs = 'Two washes, please'
        rename_every_category()
        self.lighting.refresh_from_db()
        page = render_to_string('pdf_templates/event-body.html', {
            'event': self.ancient, 'service': Lighting.objects.get(pk=self.ancient.lighting_id)})
        self.assertIn('Two washes, please', page)
        self.assertIn('Hazer (x2)', page)

    def test_finance_calls_an_old_events_services_what_they_are_called_now(self):
        ServiceColor.objects.create(category=self.sound, color='#123456')
        self.assertEqual(_services_of(self.ancient), ['Lighting', 'Sound'])
        self.assertEqual(service_colors()['Sound'], '#123456')
        self.sound.name = 'Audio'
        self.sound.save()
        self.assertEqual(_services_of(self.ancient), ['Lighting', 'Audio'])
        self.assertEqual(service_colors(), {'Audio': '#123456'})


class PurposeGuardTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)

    def test_a_row_with_a_purpose_is_not_deleted_and_the_page_says_why(self):
        for model, purpose, values in ((Category, 'rigging', {'name': 'Hoists'}),
                                       (PITLevel, 'license', {'name_short': 'Q', 'name_long': 'Qualified'})):
            with self.subTest(model=model.__name__):
                used = model.objects.create(purpose=purpose, **values)
                free = model.objects.create(**values)
                address = 'admin:%s_%s_' % (model._meta.app_label, model._meta.model_name)
                page = self.client.get(reverse(address + 'delete', args=[used.pk]))
                self.assertContains(page, 'the site uses it for')
                if model is Category:  # above the rows in use, which can be hundreds
                    ServiceFactory.create(category=used)
                    page = self.client.get(reverse(address + 'delete', args=[used.pk]))
                    self.assertIn('the site uses it for', page.context['protected'][1])
                    self.assertGreater(len(page.context['protected']), 1)
                self.client.post(reverse(address + 'delete', args=[used.pk]), {'post': 'yes'})
                self.client.post(reverse(address + 'changelist'), {
                    'action': 'delete_selected', '_selected_action': [used.pk, free.pk], 'post': 'yes'})
                self.assertEqual(model.objects.filter(pk__in=[used.pk, free.pk]).count(), 2)
                self.client.post(reverse(address + 'delete', args=[free.pk]), {'post': 'yes'})
                self.assertFalse(model.objects.filter(pk=free.pk).exists())

    def test_the_last_row_with_a_purpose_keeps_it_and_two_may_share_one(self):
        for model, purpose, values in ((Category, 'rigging', {'name': 'Hoists'}),
                                       (PITLevel, 'practical', {'name_short': 'Q', 'name_long': 'Tested'}),
                                       (LocationRole, 'rain', None)):
            with self.subTest(model=model.__name__):
                row = model.objects.create(purpose=purpose, **values) if values else model.objects.get(purpose=purpose)
                row.purpose = ''
                with self.assertRaisesMessage(ValidationError, 'Give it to another'):
                    row.full_clean()
                second = model(purpose=purpose, **(values or {'name': 'Tent'}))
                second.full_clean()
                second.save()
                row.full_clean()

    def test_changing_what_a_category_is_to_old_events_says_totals_may_change(self):
        category = Category.objects.create(name='Video')
        data = {'name': 'Video', 'order': 5}
        for purpose, warned in (('', False), ('sound', True)):
            response = self.client.post(reverse('admin:events_category_change', args=[category.pk]), {**data, 'purpose': purpose})
            self.assertEqual(any('different total' in str(message) for message in get_messages(response.wsgi_request)), warned)


class PitLevelPurposeTests(TestCase):
    def test_renamed_levels_keep_their_lists_and_stay_off_the_grid(self):
        first = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        practical = PITLevel.objects.create(name_short='PR', name_long='Practical done', ordering=7, purpose='practical')
        licensed = PITLevel.objects.create(name_short='OK', name_long='Qualified', ordering=8, purpose='license')
        person = Projectionist.objects.create(user=UserFactory.create())
        PitInstance.objects.create(projectionist=person, pit_level=licensed, created_on=datetime.date(2026, 1, 5))
        self.assertEqual(list(grid_levels()), [first])
        self.assertEqual(list(holding(Projectionist.objects.all(), PITLevel.Purpose.LICENSE)), [person])
        self.assertEqual(list(holding(Projectionist.objects.all(), PITLevel.Purpose.PRACTICAL)), [])
        PitInstance.objects.create(projectionist=person, pit_level=practical, created_on=datetime.date(2026, 1, 5))
        self.assertEqual(list(holding(Projectionist.objects.all(), *PITLevel.Purpose)), [person])


class OwnClientTests(TestCase):
    def test_anyone_may_pick_lnl_itself_whatever_its_short_name(self):
        own = ClientCategory.objects.get(counts_as='internal')
        lnl = OrgFactory.create(name='Example Lights', shortname='LX', category=own)
        OrgFactory.create(name='Example Players', shortname='nl')
        found = lookups.UserLimitedOrgLookup().get_query('example', mock.Mock(user=UserFactory.create()))
        self.assertEqual(list(found), [lnl])


class FillTests(TestCase):
    """ What the migrations give the rows that are already there. """

    def fill(self, name):
        import_module(name).fill(apps, None)

    def test_a_category_gets_the_purpose_its_name_had_in_code(self):
        rows = {name: Category.objects.create(name=name) for name in ('Lighting', 'Misc', 'lighting', 'Video')}
        self.fill('events.migrations.0105_category_purpose')
        self.assertEqual({name: Category.objects.get(pk=row.pk).purpose for name, row in rows.items()},
                         {'Lighting': 'lighting', 'Misc': 'misc', 'lighting': '', 'Video': ''})

    def test_the_license_and_the_practical_are_told_from_the_other_levels(self):
        for short in ('P1', 'P', 'PP', 'L'):
            PITLevel.objects.create(name_short=short, name_long=short)
        self.fill('projection.migrations.0020_pitlevel_purpose')
        self.assertEqual(dict(PITLevel.objects.values_list('name_short', 'purpose')),
                         {'P1': '', 'P': '', 'PP': 'practical', 'L': 'license'})

    def test_a_color_somebody_chose_stays(self):
        lighting, sound, video = (CategoryFactory.create(name=name) for name in ('Lighting', 'Sound', 'Video'))
        ServiceColor.objects.create(category=sound, color='#000000')
        self.fill('finance.migrations.0026_service_colors')
        self.assertEqual(dict(ServiceColor.objects.values_list('category', 'color')),
                         {lighting.pk: '#EDC948', sound.pk: '#000000'})
