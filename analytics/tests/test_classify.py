"""Charge lines: the lists, the rules, the stored classifications, the commands, and copies of events."""
import io
import json
import os
import tempfile
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from analytics.classify import Rules, classify, ensure_classified, line_for_oneoff, line_for_rental
from analytics.models import (ChargeClassification, ChargeKind, ChargeSplit, ClassificationRule, EquipmentType,
                              EventExclusion)
from events.models import ClientType, EventArbitrary, EventKind, Organization, Rental, Vendor
from events.tests.generators import Event2019Factory, OrgFactory, UserFactory


def kind(name):
    return ChargeKind.objects.get(name=name)


def gear(name):
    return EquipmentType.objects.get(name=name)


class Lines(object):
    def setUp(self):
        self.event = Event2019Factory.create(event_name='Spring Concert')

    def rental(self, name, cost='100.00', quantity=1, **values):
        return Rental.objects.create(event=self.event, name=name, cost=Decimal(cost), quantity=quantity, **values)

    def oneoff(self, name, value='100.00', quantity=1):
        return EventArbitrary.objects.create(event=self.event, key_name=name, key_value=Decimal(value),
                                             key_quantity=quantity)

    def decided(self, row):
        line = line_for_rental(row) if isinstance(row, Rental) else line_for_oneoff(row)
        decision = classify(line)
        return (decision.kind.name, decision.equipment_type.name if decision.equipment_type else None)


class SeededListTests(TestCase):
    def test_the_kinds(self):
        self.assertEqual(ChargeKind.objects.get(purpose=ChargeKind.RENTAL_FEE).name, 'LNL rental fee')
        self.assertEqual(ChargeKind.objects.get(purpose=ChargeKind.FALLBACK).name, 'Other charge')
        self.assertEqual(sorted(ChargeKind.objects.filter(pass_through=True).values_list('name', flat=True)),
                         ['Content (film rights and media)', 'Rental transport', 'Rented in'])
        self.assertTrue(kind('LNL gear rented out').takes_equipment_type)
        self.assertFalse(kind('Fee or surcharge').takes_equipment_type)

    def test_the_equipment_types(self):
        self.assertEqual(EquipmentType.objects.get(purpose=EquipmentType.MIXED).name, 'Mixed package')
        self.assertEqual(EquipmentType.objects.get(purpose=EquipmentType.FALLBACK).name, 'Other')
        self.assertEqual(list(gear('Lighting').goes_with.all()), [gear('Power and cable')])
        self.assertEqual(EquipmentType.objects.count(), 16)

    def test_no_seeded_rule_names_anything_real(self):
        """The rules that name an event or a client are loaded from a private file."""
        self.assertFalse(ClassificationRule.objects.filter(match_on=ClassificationRule.EVENT_NAME).exists())

    def test_one_list_entry_for_each_purpose(self):
        with self.assertRaises(ValidationError):
            ChargeKind(name='Another fallback', purpose=ChargeKind.FALLBACK).full_clean()
        with self.assertRaises(ValidationError):
            EquipmentType(name='Another mix', purpose=EquipmentType.MIXED).full_clean()


class RuleTests(Lines, TestCase):
    def test_the_prototypes_kinds(self):
        cases = [
            (self.rental('Line array'), ('Rented in', 'Sound and backline')),
            (self.oneoff('RENTAL Moving lights'), ('Rented in', 'Lighting')),
            (self.oneoff('LNL Rental Fee (+15%)'), ('LNL rental fee', None)),
            (self.oneoff('Credit for late start', '-50.00'), ('Discount or credit', None)),
            (self.oneoff('Equipment usage, 3 days'), ('LNL gear rented out', 'Production package (per day)')),
            (self.oneoff('Film rights'), ('Content (film rights and media)', None)),
            (self.rental('Truck transport'), ('Rental transport', 'Transport')),
            (self.oneoff('Late booking surcharge'), ('Fee or surcharge', None)),
            (self.oneoff('Gels'), ('Other charge', None)),
            (self.rental('Mystery box'), ('Rented in', 'Other')),
        ]
        for row, expected in cases:
            self.assertEqual(self.decided(row), expected, getattr(row, 'name', getattr(row, 'key_name', '')))

    def test_a_first_match_beats_the_words(self):
        self.assertEqual(self.decided(self.rental('Touch screen for the console')), ('Rented in', 'Lighting'))
        self.assertEqual(self.decided(self.rental('Truss for the lights')), ('Rented in', 'Rigging, truss and drape'))

    def test_mixed_packages(self):
        self.assertEqual(self.decided(self.rental('Sound and lighting package')), ('Rented in', 'Mixed package'))
        # A lighting package with its own power cable is lighting.
        self.assertEqual(self.decided(self.rental('Uplights with power')), ('Rented in', 'Lighting'))
        self.assertEqual(self.decided(self.rental('Speakers with power')), ('Rented in', 'Mixed package'))

    def test_amounts(self):
        ClassificationRule.objects.create(priority=1, pattern='', min_value=Decimal('5000'), applies_to='rental',
                                          kind=kind('Rented in'), equipment_type=gear('Staging'))
        self.assertEqual(self.decided(self.rental('Speakers', '6000.00')), ('Rented in', 'Staging'))
        self.assertEqual(self.decided(self.rental('Speakers', '60.00')), ('Rented in', 'Sound and backline'))

    def test_the_events_kind_and_name(self):
        gear_kind = EventKind.objects.create(name='Gear hire')
        ClassificationRule.objects.create(priority=25, applies_to='oneoff', event_kind=gear_kind,
                                          kind=kind('LNL gear rented out'))
        ClassificationRule.objects.create(priority=26, match_on=ClassificationRule.EVENT_NAME, pattern='wedding',
                                          kind=kind('LNL gear rented out'))
        line = self.oneoff('Speakers')
        self.assertEqual(self.decided(line)[0], 'Other charge')
        self.event.kind = gear_kind
        self.event.save()
        self.assertEqual(self.decided(EventArbitrary.objects.get(pk=line.pk)),
                         ('LNL gear rented out', 'Sound and backline'))
        other = Event2019Factory.create(event_name='A Wedding')
        wedding = EventArbitrary.objects.create(event=other, key_name='Speakers', key_value=10)
        self.assertEqual(self.decided(wedding)[0], 'LNL gear rented out')

    def test_a_rule_switched_off_does_nothing(self):
        ClassificationRule.objects.filter(pattern__startswith='transport').update(active=False)
        self.assertEqual(self.decided(self.rental('Truck transport'))[0], 'Rented in')

    def test_a_pattern_has_to_be_a_regular_expression(self):
        rule = ClassificationRule(priority=1, pattern='speaker(', kind=kind('Rented in'))
        with self.assertRaises(ValidationError):
            rule.full_clean()

    def test_a_rule_decides_something(self):
        with self.assertRaises(ValidationError):
            ClassificationRule(priority=1, pattern='x').full_clean()


class StoredTests(Lines, TestCase):
    def test_saving_a_line_classifies_it(self):
        row = self.rental('Line array')
        stored = ChargeClassification.objects.get(rental=row)
        self.assertEqual((stored.kind.name, stored.equipment_type.name, stored.source),
                         ('Rented in', 'Sound and backline', 'auto'))
        row.name = 'Truck transport'
        row.save()
        stored.refresh_from_db()
        self.assertEqual(stored.kind.name, 'Rental transport')

    def test_exactly_one_line(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            ChargeClassification.objects.create(kind=kind('Rented in'))
        row, oneoff = self.rental('Line array'), self.oneoff('Gels')
        ChargeClassification.objects.all().delete()
        with transaction.atomic(), self.assertRaises(IntegrityError):
            ChargeClassification.objects.create(kind=kind('Rented in'), rental=row, oneoff=oneoff)

    def test_deleting_the_line_takes_its_classification(self):
        row = self.rental('Line array')
        row.delete()
        self.assertFalse(ChargeClassification.objects.exists())

    def test_a_persons_choice_is_never_overwritten(self):
        row, other = self.rental('Line array'), self.rental('Speakers')
        ChargeClassification.objects.filter(rental=row).update(source='hand', kind=kind('Other charge'),
                                                               equipment_type=None)
        ChargeClassification.objects.filter(rental=other).update(reviewed=True, equipment_type=gear('Staging'))
        call_command('classify_charges', '--all', stdout=io.StringIO())
        self.assertEqual(ChargeClassification.objects.get(rental=row).kind.name, 'Other charge')
        self.assertEqual(ChargeClassification.objects.get(rental=other).equipment_type.name, 'Staging')
        row.save()
        self.assertEqual(ChargeClassification.objects.get(rental=row).kind.name, 'Other charge')

    def test_the_command_backfills_and_reports(self):
        row = self.rental('Line array')
        ChargeClassification.objects.all().delete()
        out = io.StringIO()
        call_command('classify_charges', '--dry-run', stdout=out)
        self.assertIn('Would change 1 of 1 line', out.getvalue())
        self.assertFalse(ChargeClassification.objects.exists())
        call_command('classify_charges', stdout=out)
        self.assertTrue(ChargeClassification.objects.filter(rental=row).exists())
        out = io.StringIO()
        call_command('classify_charges', stdout=out)
        self.assertIn('Changed 0 of 0 lines', out.getvalue())

    def test_a_rule_changed_later_reaches_auto_rows_with_all(self):
        row = self.rental('Line array')
        ClassificationRule.objects.create(priority=1, pattern='line array', kind=kind('LNL gear rented out'))
        self.assertEqual(ensure_classified([line_for_rental(row)], Rules())[0][2].kind.name, 'LNL gear rented out')

    def test_the_vendor_comes_from_the_rental(self):
        vendor = Vendor.objects.create(name='Example Rentals')
        row = self.rental('Line array', vendor=vendor)
        self.assertEqual(line_for_rental(row).vendor, vendor)


class SplitTests(Lines, TestCase):
    def setUp(self):
        super().setUp()
        self.row = self.rental('Sound and lighting package', '1000.00')
        self.stored = ChargeClassification.objects.get(rental=self.row)

    def split(self, *amounts):
        for name, amount in amounts:
            ChargeSplit.objects.create(classification=self.stored, equipment_type=gear(name), amount=Decimal(amount))

    def test_splits_that_add_up(self):
        self.split(('Sound and backline', '600.00'), ('Lighting', '400.00'))
        self.assertEqual(self.stored.split_gap(), Decimal('0.00'))
        self.stored.full_clean()

    def test_splits_that_dont_add_up_need_a_reason(self):
        self.split(('Sound and backline', '600.00'), ('Lighting', '399.99'))
        self.assertEqual(self.stored.split_gap(), Decimal('0.01'))
        with self.assertRaises(ValidationError):
            self.stored.full_clean()
        self.stored.split_note = 'The vendor rounded the quote'
        self.stored.full_clean()

    def test_no_splits_is_not_a_gap(self):
        self.assertIsNone(self.stored.split_gap())


class LoadChoicesTests(TestCase):
    def setUp(self):
        self.org = OrgFactory.create(name='Chess Club')
        self.event = Event2019Factory.create(event_name='Pricing worksheet')

    def load(self, data, *args):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'choices.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle)
        out = io.StringIO()
        call_command('load_analytics_choices', path, *args, stdout=out)
        return out.getvalue()

    def data(self):
        return {
            'client_types': [{'client': 'Chess Club', 'type': 'Student organization'},
                             {'client': 'Nobody by this name', 'type': 'Department'}],
            'exclusions': [{'event': self.event.pk, 'name': 'Pricing worksheet', 'reason': 'Not an event'},
                           {'event': self.event.pk, 'name': 'Some other name', 'reason': 'Wrong one'},
                           {'event': self.event.pk + 1000, 'name': 'Pricing worksheet', 'reason': 'Wrong id'}],
            'rules': [{'priority': 30, 'match_on': 'event', 'pattern': 'example wedding',
                       'kind': 'LNL gear rented out'},
                      {'priority': 30, 'pattern': 'x', 'kind': 'Not a kind'}],
        }

    def test_it_loads_what_matches_and_skips_the_rest(self):
        out = self.load(self.data())
        self.org.refresh_from_db()
        self.assertEqual((self.org.client_type.name, self.org.client_type_source), ('Student organization', 'loaded'))
        self.assertEqual(EventExclusion.objects.get().event.pk, self.event.pk)
        self.assertTrue(ClassificationRule.objects.filter(pattern='example wedding').exists())
        self.assertIn("no client named 'Nobody by this name'", out)
        self.assertIn("named 'Some other name'", out)
        self.assertIn('Loaded 3, skipped 4.', out)

    def test_twice_changes_nothing_more(self):
        self.load(self.data())
        out = self.load(self.data())
        self.assertIn('Loaded 0', out)
        self.assertEqual(EventExclusion.objects.count(), 1)
        self.assertEqual(ClassificationRule.objects.filter(pattern='example wedding').count(), 1)

    def test_a_type_set_by_hand_stays(self):
        self.org.set_client_type(ClientType.objects.get(name='Department'))
        out = self.load(self.data())
        self.org.refresh_from_db()
        self.assertEqual(self.org.client_type.name, 'Department')
        self.assertIn('its type was set by hand', out)

    def test_a_dry_run_changes_nothing(self):
        self.load(self.data(), '--dry-run')
        self.assertIsNone(Organization.objects.get(pk=self.org.pk).client_type)
        self.assertFalse(EventExclusion.objects.exists())


class CopyTests(Lines, TestCase):
    def test_a_copy_keeps_each_lines_classification_and_no_exclusion(self):
        from events.copying import What, copy_event
        row = self.rental('Sound and lighting package', '1000.00')
        stored = ChargeClassification.objects.get(rental=row)
        stored.kind, stored.source = kind('Rented in'), 'hand'
        stored.save()
        ChargeSplit.objects.create(classification=stored, equipment_type=gear('Lighting'), amount=Decimal('1000.00'))
        EventExclusion.objects.create(event=self.event, reason='Junk')
        copy = copy_event(self.event, 7, What(), UserFactory.create())
        copied = ChargeClassification.objects.get(rental__event=copy)
        self.assertEqual((copied.source, [s.amount for s in copied.splits.all()]), ('hand', [Decimal('1000.00')]))
        self.assertFalse(EventExclusion.objects.filter(event=copy).exists())
