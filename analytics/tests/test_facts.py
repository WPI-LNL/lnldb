"""The per-event figures and the reports built from them: prices held to the model, a fixed number of queries, which
events count, charge lines from every source, and the reports' figures."""
import datetime
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from analytics import metrics
from analytics.facts import (BOOKED, CALLED_OFF, HELD, NOT_CONFIRMED, NOT_COUNTED_KIND, NOT_COUNTED_LEFT_OUT,
                             build_facts, charge_lines, counted)
from analytics.metrics import Options, year_figures
from analytics.models import ChargeClassification, ChargeSplit, EquipmentType, EventExclusion
from events.models import (ClientType, Discount, DiscountPrice, EventArbitrary, EventKind, Fee, FeePrice, Pricelist,
                           Rental, ServicePrice)
from finance.models import Billing, MultiBilling, MultiBillingCharge, money
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)


def options(**values):
    values.setdefault('today', TODAY)
    return Options(first_fy=values.pop('first_fy', 2026), last_fy=values.pop('last_fy', 2027), **values)


class FactTests(Catalogue, TestCase):
    def setUp(self):
        self.build_catalogue()

    def facts(self, first=2026, last=2027):
        facts = build_facts(first, last)
        return facts, charge_lines(facts)

    def one(self, event):
        facts, _ = self.facts()
        return [fact for fact in facts if fact.pk == event.pk][0]

    def test_every_pricing_path_is_the_models_price(self):
        pricelist = Pricelist.objects.create(name='2026', rental_fee_percentage=Decimal('10'))
        ServicePrice.objects.create(service=self.l2, pricelist=pricelist, cost=Decimal('333.33'))
        package = Discount.objects.create(name='Package')
        package.categories.set([self.lighting, self.sound])
        DiscountPrice.objects.create(discount=package, pricelist=pricelist, percent=Decimal('10'))
        late = Fee.objects.create(name='Late booking')
        late.categories.set([self.lighting])
        FeePrice.objects.create(fee=late, pricelist=pricelist, percent=Decimal('5'))

        old = self.book(show('Old discount', when(2025, 10, 1), self.student), self.l2, self.s2, haze=2)
        new = self.book(show('New', when(2025, 11, 1), self.student, pricelist=pricelist, uses_new_discounts=True),
                        self.l2, self.s2)
        new.applied_discounts.set([package])
        new.applied_fees.set([late])
        sga = self.book(show('SGA', when(2026, 9, 1), self.student, pricelist=pricelist, uses_new_discounts=True,
                             is_sga_funded=True), self.l2)
        for event in (old, new, sga):
            Rental.objects.create(event=event, name='Truss', cost=Decimal('300.00'), quantity=2)
            Rental.objects.create(event=event, name='Van', cost=Decimal('150.00'), rental_fee_applied=False)
            EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'), key_quantity=3)
            EventArbitrary.objects.create(event=event, key_name='Credit', key_value=Decimal('-15.00'))
        for event in (old, new, sga):
            model = type(event).objects.get(pk=event.pk)
            fact = self.one(event)
            self.assertEqual(fact.full_price, money(model.cost_total_pre_sga), event.event_name)
            self.assertEqual(fact.charged, money(model.cost_total), event.event_name)
            self.assertEqual(fact.value, model.lnl_services_subtotal, event.event_name)
        self.assertEqual(self.one(new).rental_fee, type(new).objects.get(pk=new.pk).rental_fee_total)
        self.assertEqual(self.one(old).rental_fee, Decimal('0.00'))

    def test_the_queries_do_not_grow_with_the_events(self):
        def queries_for(count):
            for index in range(count):
                event = self.book(show('Show %s' % index, when(2025, 9, 1 + index), self.student), self.l2)
                Rental.objects.create(event=event, name='Speakers', cost=Decimal('100.00'))
                EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('5.00'))
            with CaptureQueriesContext(connection) as captured:
                facts = build_facts(2026, 2026)
                charge_lines(facts)
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(10))

    def test_which_events_count(self):
        held = show('Held', when(2025, 9, 1), self.student)
        booked = show('Booked', when(2026, 12, 20), self.student)
        asked = show('Asked', when(2026, 12, 21), self.student, approved=False)
        off = show('Off', when(2025, 9, 2), self.student, cancelled=True)
        test = show('Test', when(2025, 9, 3), self.student, test_event=True)
        junk = show('Junk', when(2025, 9, 4), self.student)
        EventExclusion.objects.create(event=junk, reason='A joke charge')
        facts, _ = self.facts()
        by_name = {fact.name: fact for fact in facts}
        self.assertEqual(by_name['Held'].stage, HELD)
        self.assertEqual(by_name['Booked'].stage, BOOKED)
        self.assertEqual(by_name['Asked'].stage, NOT_CONFIRMED)
        self.assertEqual(by_name['Off'].stage, CALLED_OFF)
        self.assertEqual(by_name['Test'].why_not, NOT_COUNTED_KIND)
        self.assertEqual(by_name['Junk'].why_not, NOT_COUNTED_LEFT_OUT)
        self.assertEqual([f.name for f in counted(facts)], ['Held', 'Booked'])
        self.assertEqual([f.name for f in counted(facts, include_not_confirmed=True)], ['Held', 'Booked', 'Asked'])
        self.assertTrue(all(event for event in (held, booked, asked, off, test)))

    def test_the_fiscal_year_half_and_day(self):
        fact = self.one(show('Winter', when(2026, 1, 10), self.student))
        self.assertEqual((fact.fiscal_year, fact.half, fact.day_of_year), (2026, 'Spring', 193))
        fact = self.one(show('Fall', when(2026, 7, 1), self.student))
        self.assertEqual((fact.fiscal_year, fact.half, fact.day_of_year), (2027, 'Fall', 0))

    def test_billing_status(self):
        paid = show('Paid', when(2025, 9, 1), self.student)
        Billing.objects.create(event=paid, date_billed=datetime.date(2025, 9, 5), date_paid=datetime.date(2025, 10, 1),
                               amount=Decimal('100'))
        billed = show('Billed', when(2025, 9, 2), self.student)
        Billing.objects.create(event=billed, date_billed=datetime.date(2025, 9, 5), amount=Decimal('100'))
        show('Not billed', when(2025, 9, 3), self.student)
        internal = EventKind.objects.create(name='Internal work', billable=False)
        show('Training', when(2025, 9, 4), self.student, kind=internal)
        show('Off', when(2025, 9, 5), self.student, cancelled=True)
        facts, _ = self.facts()
        self.assertEqual({f.name: f.billing_status for f in facts},
                         {'Paid': 'Paid', 'Billed': 'Billed, unpaid', 'Not billed': 'Not billed',
                          'Training': 'Not billable', 'Off': 'Cancelled'})

    def test_charge_lines_from_every_source(self):
        pricelist = Pricelist.objects.create(name='2026', rental_fee_percentage=Decimal('15'))
        event = show('Festival', when(2025, 10, 1), self.department, pricelist=pricelist, uses_new_discounts=True)
        later = show('Festival day 2', when(2025, 10, 2), self.department)
        Rental.objects.create(event=event, name='Line array', cost=Decimal('1000.00'))
        EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'))
        bill = MultiBilling.objects.create(date_billed=datetime.date(2025, 10, 5), amount=Decimal('2000'),
                                           org=self.department)
        bill.events.set([event, later])
        MultiBillingCharge.objects.create(multibilling=bill, kind='rental', description='Staging for both days',
                                          unit_price=Decimal('800.00'))
        facts, lines = self.facts()
        by_item = {line.item: line for line in lines}
        self.assertEqual(set(by_item), {'Line array', 'Gels', "LNL's fee on this event's rentals",
                                        'Staging for both days'})
        self.assertEqual(by_item["LNL's fee on this event's rentals"].amount, Decimal('150.00'))
        self.assertEqual(by_item["LNL's fee on this event's rentals"].kind.purpose, 'rental-fee')
        self.assertEqual((by_item['Staging for both days'].kind.name, by_item['Staging for both days'].fact.pk),
                         ('Rented in', event.pk))
        self.assertEqual(by_item['Line array'].equipment_type.name, 'Sound and backline')

    def test_drawing_never_writes(self):
        event = show('Concert', when(2025, 10, 1), self.department)
        Rental.objects.create(event=event, name='Line array', cost=Decimal('1000.00'))
        ChargeClassification.objects.all().delete()
        facts, lines = self.facts()
        self.assertEqual(lines[0].kind.name, 'Rented in')
        self.assertEqual(lines[0].decided_by, 'rule, not saved')
        self.assertFalse(ChargeClassification.objects.exists())

    def test_a_person_s_classification_is_read(self):
        event = show('Concert', when(2025, 10, 1), self.department)
        row = Rental.objects.create(event=event, name='Sound and lighting package', cost=Decimal('1000.00'))
        stored = ChargeClassification.objects.get(rental=row)
        stored.source = 'hand'
        stored.save()
        ChargeSplit.objects.create(classification=stored, equipment_type=EquipmentType.objects.get(name='Lighting'),
                                   amount=Decimal('400.00'))
        ChargeSplit.objects.create(classification=stored,
                                   equipment_type=EquipmentType.objects.get(name='Sound and backline'),
                                   amount=Decimal('600.00'))
        _, lines = self.facts()
        self.assertEqual((lines[0].decided_by, [s.amount for s in lines[0].splits]),
                         ('hand', [Decimal('400.00'), Decimal('600.00')]))


class ReportTests(Catalogue, TestCase):
    """FY26: Masque's show with lighting and sound, a hired line array split two ways, and the Music Department's
    sound-only show. FY27: Masque's lighting show, SGA-funded."""

    def setUp(self):
        self.build_catalogue()
        pricelist = Pricelist.objects.create(name='2026', rental_fee_percentage=Decimal('10'))
        self.fall = self.book(show('Masque Show', when(2025, 10, 1), self.student, pricelist=pricelist,
                                   uses_new_discounts=True), self.l2, self.s2)
        rental = Rental.objects.create(event=self.fall, name='Sound and lighting package', cost=Decimal('1000.00'))
        stored = ChargeClassification.objects.get(rental=rental)
        ChargeSplit.objects.create(classification=stored, equipment_type=EquipmentType.objects.get(name='Lighting'),
                                   amount=Decimal('300.00'))
        ChargeSplit.objects.create(classification=stored,
                                   equipment_type=EquipmentType.objects.get(name='Sound and backline'),
                                   amount=Decimal('700.00'))
        self.book(show('Concert', when(2026, 3, 1), self.department), self.s2)
        self.book(show('Masque Fall', when(2026, 9, 10), self.student, pricelist=pricelist, uses_new_discounts=True,
                       is_sga_funded=True), self.l2)
        self.facts = build_facts(2026, 2027)
        self.lines = charge_lines(self.facts)

    def section(self, report, title):
        return [s for s in report.sections if s.title == title][0]

    def test_the_years_figures(self):
        figures = year_figures(self.facts, self.lines, options())
        self.assertEqual(figures[2026]['events'], 2)
        self.assertEqual(figures[2026]['full_price'], Decimal('400.00') + 300 + 1000 + 100 + 300)
        self.assertEqual(figures[2026]['rented_in'], Decimal('1000.00'))
        self.assertEqual(figures[2026]['rental_fee'], Decimal('100.00'))
        self.assertEqual(figures[2026]['pass_through'], Decimal('1000.00'))
        self.assertEqual((figures[2026]['student_events'], figures[2026]['department_events']), (1, 1))
        self.assertEqual((figures[2027]['full_price'], figures[2027]['charged']),
                         (Decimal('400.00'), Decimal('0.00')))

    def test_the_headline_has_a_column_a_year_and_the_change(self):
        """While the last year runs, the change is only on the same-stretch rows: a part year less a whole one
        would mislead."""
        report = metrics.headline(self.facts, self.lines, options())
        self.assertEqual([c.label for c in report.columns], ['Line', 'FY26', 'FY27 so far', 'Change, same stretch'])
        money_rows = {row.cells['line']: row.cells for row in self.section(report, 'Money').rows}
        self.assertEqual(money_rows['Covered by SGA']['y2027'], Decimal('400.00'))
        self.assertIsNone(money_rows['Full price'].get('change'))
        same = money_rows['Full price, same stretch']
        self.assertEqual(same['change'], same['y2027'] - same['y2026'])
        self.assertEqual([row.cells['line'] for row in self.section(report, 'Money').rows][:2],
                         ['Full price', 'Full price, same stretch'])
        self.assertIn('against', report.stats[0].sub)

    def test_a_finished_year_has_the_change_on_every_row(self):
        report = metrics.headline(self.facts, self.lines, options(first_fy=2025, last_fy=2026))
        self.assertEqual(report.columns[-1].label, 'Change')
        money_rows = {row.cells['line']: row.cells for row in self.section(report, 'Money').rows}
        self.assertEqual(money_rows['Full price']['change'], money_rows['Full price']['y2026'])
        self.assertEqual(report.stats[0].sub, '')

    def test_a_table_with_no_same_stretch_has_no_change_while_the_year_runs(self):
        report = metrics.rentals(self.facts, self.lines, options())
        hired = self.section(report, 'Hired in, by equipment type')
        self.assertNotIn('change', [column.key for column in hired.columns])

    def test_trends_folds_the_earlier_years(self):
        report = metrics.trends(self.facts, self.lines, options())
        titles = [(s.title, s.folded, s.chart) for s in report.sections if s.title.startswith('Client types')]
        self.assertEqual(titles, [('Client types, FY27 so far', False, 'client-types'),
                                  ('Client types, FY26', True, '')])

    def test_a_split_counts_toward_its_own_types(self):
        report = metrics.rentals(self.facts, self.lines, options())
        rows = {row.cells['line']: row.cells for row in self.section(report, 'Hired in, by equipment type').rows}
        self.assertEqual((rows['Sound and backline']['y2026'], rows['Lighting']['y2026']),
                         (Decimal('700.00'), Decimal('300.00')))

    def test_buy_or_rent(self):
        sound = EquipmentType.objects.get(name='Sound and backline')
        sound.purchase_price, sound.yearly_upkeep, sound.replace_share = Decimal('2000'), Decimal('100'), Decimal('0.5')
        sound.save()
        report = metrics.rentals(self.facts, self.lines, options())
        rows = {row.cells['type']: row.cells for row in self.section(report, 'Buy or rent').rows}
        # FY26 is the only complete year: 700 hired, half replaced, less 100 upkeep, is 250 a year.
        self.assertEqual((rows['Sound and backline']['average'], rows['Sound and backline']['gain']),
                         (Decimal('700.00'), Decimal('250.00')))
        self.assertEqual(rows['Sound and backline']['payback'], Decimal('8.0'))
        self.assertEqual(rows['Sound and backline']['five'], Decimal('-750.00'))
        self.assertTrue(rows['Lighting']['price'].is_unknown)

    def test_client_types_by_year(self):
        report = metrics.client_types(self.facts, self.lines, options())
        fy26 = {row.cells['type']: row.cells for row in self.section(report, 'FY26').rows}
        self.assertEqual(fy26['Student organization']['events'], 1)
        self.assertEqual(fy26['Department']['events_share'], Decimal('50.0'))

    def test_a_type_set_on_the_client_moves_the_figures(self):
        self.student.set_client_type(ClientType.objects.get(name='External'))
        facts = build_facts(2026, 2027)
        report = metrics.client_types(facts, charge_lines(facts), options())
        self.assertIn('External', [row.cells['type'] for row in self.section(report, 'FY26').rows])

    def test_leaving_lnls_own_out(self):
        self.fall.lnl_own = True
        self.fall.save()
        facts = build_facts(2026, 2027)
        self.assertEqual(year_figures(facts, charge_lines(facts), options(include_lnl_own=False))[2026]['events'], 1)

    def test_the_events_table_names_only_what_the_person_may_see(self):
        report = metrics.events_table(self.facts, self.lines, options(visible={self.fall.pk}))
        self.assertEqual([row.cells['event'] for row in report.sections[0].rows], ['Masque Show'])
        self.assertIn("2 events you can't see by name are left out", report.warnings[0])

    def test_every_report_draws_with_no_events(self):
        for build in (metrics.headline, metrics.client_types, metrics.service_mix, metrics.halves, metrics.billing,
                      metrics.top_clients, metrics.rentals, metrics.events_table, metrics.charges_table):
            build([], [], options())
