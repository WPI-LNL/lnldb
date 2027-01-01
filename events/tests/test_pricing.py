"""Frozen prices, automatic discounts, estimates and quotes, and an event's service lines."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.db.models import QuerySet
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import documents, groups, pricing, workflow
from events.models import (BaseEvent, Category, Discount, DiscountPrice, Document, Event2019, EventGroup, EventKind, Extra,
                           ExtraInstance, ExtraPrice, Fee, FeePrice, Pricelist, Rental, Service, ServiceInstance, ServicePrice,
                           ServicePrompt, StatusChange)
from events.states import State
from finance.calculators import event_prices
from finance.models import Billing, MultiBilling, ParsedTransaction, TransactionStatus

from .generators import Event2019Factory, EventFactory, OrgFactory, ServiceFactory, UserFactory


def blank_page(html, pdf_file, **_):
    """Stands in for WeasyPrint, which this may not be able to run: one blank page."""
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf_file)
    return pdf_file


no_weasyprint = mock.patch('pdfs.views.write_weasyprint_pdf', blank_page)


class Priced:
    """An event with lighting ($100), sound ($50), two hazers ($10 each), a rental ($200), a 20% combo discount and a 10%
    late fee on lighting."""

    def setUp(self):
        super().setUp()
        self.list = Pricelist.objects.create(name='FY27', rental_fee_percentage=15)
        self.lighting, self.sound = (Category.objects.create(name=name, purpose=name.lower()) for name in ('Lighting', 'Sound'))
        self.lights, self.desk = ServiceFactory.create(category=self.lighting), ServiceFactory.create(category=self.sound)
        self.lights_price = ServicePrice.objects.create(pricelist=self.list, service=self.lights, cost=100)
        ServicePrice.objects.create(pricelist=self.list, service=self.desk, cost=50)
        self.hazer = Extra.objects.create(name='Hazer', cost=99, desc='', category=self.lighting)
        ExtraPrice.objects.create(pricelist=self.list, extra=self.hazer, cost=10)
        self.combo = Discount.objects.create(name='Combo')
        self.combo.categories.set([self.lighting, self.sound])
        self.combo.required_categories.set([self.lighting, self.sound])
        DiscountPrice.objects.create(pricelist=self.list, discount=self.combo, percent=20)
        self.late = Fee.objects.create(name='Late')
        self.late.categories.set([self.lighting])
        FeePrice.objects.create(pricelist=self.list, fee=self.late, percent=10)
        self.event = self.booked()

    def booked(self, **values):
        event = Event2019Factory.create(**dict(dict(
            event_name='Spring Gala', pricelist=self.list, uses_new_discounts=True, state=State.ACCEPTED), **values))
        ServiceInstance.objects.create(event=event, service=self.lights)
        ServiceInstance.objects.create(event=event, service=self.desk)
        ExtraInstance.objects.create(event=event, extra=self.hazer, quant=2)
        Rental.objects.create(event=event, name='Lift', cost=200)
        event.applied_fees.add(self.late)
        pricing.apply_automatic_discounts(event)
        return event

    #: 170 of services and extras, less 20%, plus 10% of lighting's 120, and 200 of rental with its 15%
    TOTAL = Decimal('170') - 34 + 12 + 230

    def fresh(self, event=None):
        return Event2019.objects.get(pk=(event or self.event).pk)

    def raise_prices(self):
        ServicePrice.objects.update(cost=1000)
        ExtraPrice.objects.update(cost=1000)
        DiscountPrice.objects.update(percent=1)
        FeePrice.objects.update(percent=99)
        Pricelist.objects.update(rental_fee_percentage=99)


class FreezingTests(Priced, TestCase):
    def assertComesTo(self, total, event=None):
        """The event's own sums and finance's copy of them."""
        event = self.fresh(event)
        self.assertEqual(event.cost_total, total)
        self.assertEqual(event_prices([event.pk])[event.pk], total)

    def test_loaded_prices_are_the_same_and_ask_for_nothing_more(self):
        """``pricing.load``: once it has run, no figure on a page of events asks the database again."""
        def figures(event):
            return (event.cost_total, event.cost_total_pre_discount, event.lnl_services_subtotal, event.discount_values,
                    event.fee_values, event.discount_applied, event.rental_fee_total, event.oneoff_total,
                    [event.category_subtotal(category) for category in (self.lighting, self.sound)],
                    [line.cost for line in event.serviceinstance_set.all()],
                    [line.cost for line in event.extrainstance_set.all()], pricing.problems(event))
        frozen, unlisted = self.booked(), self.booked()
        pricing.freeze(frozen)
        Event2019.objects.filter(pk=unlisted.pk).update(pricelist=None)
        self.raise_prices()
        events = [self.event, frozen, unlisted]
        separately = [figures(self.fresh(event)) for event in events]
        loaded = [self.fresh(event) for event in events]
        pricing.load(loaded)
        with self.assertNumQueries(0):
            together = [figures(event) for event in loaded]
        self.assertEqual(together, separately)

    def test_a_frozen_event_keeps_its_price(self):
        self.assertComesTo(self.TOTAL)
        pricing.freeze(self.event)
        self.raise_prices()
        self.assertComesTo(self.TOTAL)
        self.assertNotEqual(self.fresh(self.booked()).cost_total, self.TOTAL)

    def test_a_bill_or_a_multi_bill_freezes_the_price(self):
        Billing.objects.create(event=self.event, amount=1, date_billed=datetime.date(2027, 1, 1))
        other = self.booked()
        bill = MultiBilling.objects.create(date_billed=datetime.date(2027, 1, 1), amount=1, org=OrgFactory.create())
        bill.events.add(other)
        self.raise_prices()
        for event in (self.event, other):
            self.assertComesTo(self.TOTAL, event)

    def test_what_a_discount_covers_is_frozen_too(self):
        """A quote or a bill fixes which categories each discount and fee covers, and each line's own category, so changing
        either later leaves the price alone. The page goes on naming the ones it covers."""
        pricing.freeze(self.event)
        power = Category.objects.create(name='Hoists')
        self.combo.categories.set([self.lighting])
        self.late.categories.set([self.sound])
        Service.objects.filter(pk=self.lights.pk).update(category=power)
        Extra.objects.filter(pk=self.hazer.pk).update(category=power)
        self.assertComesTo(self.TOTAL)
        event = self.fresh()
        self.assertEqual(sum(event.category_subtotal(category) for category in (self.lighting, self.sound)),
                         event.lnl_services_subtotal)
        self.assertEqual([set(row.covers.values()) for row, _, _ in event.discounts_listed],
                         [{self.lighting.name, self.sound.name}])
        self.assertEqual([section['title'] for section in documents._sections(event)][:2],
                         [self.lighting.name, self.sound.name])
        pricing.apply_automatic_discounts(event)  # saving its services doesn't take the discount back either
        self.assertComesTo(self.TOTAL)
        pricing.reprice(event)
        # 170, less 20% of nothing now in lighting, plus 10% of sound's 50, and the rental
        self.assertComesTo(170 + 5 + 230)

    def test_an_event_frozen_before_categories_were_keeps_its_price_until_it_is_billed_again(self):
        """Billed before the deploy, it has frozen prices but no categories of its own (finance 0003_production_rows),
        so its discounts go by today's."""
        pricing.freeze(self.event)
        self.event.serviceinstance_set.update(frozen_category=None)
        self.event.extrainstance_set.update(frozen_category=None)
        self.event.discount_rows.update(frozen_categories=None)
        self.event.fee_rows.update(frozen_categories=None)
        self.assertComesTo(self.TOTAL)
        self.combo.categories.set([self.sound])
        today = self.fresh().cost_total
        self.assertNotEqual(today, self.TOTAL)
        pricing.freeze(self.fresh())
        self.combo.categories.set([self.lighting])
        self.assertComesTo(today)

    def test_a_line_changed_later_is_read_again_until_the_next_freeze(self):
        pricing.freeze(self.event)
        ServicePrice.objects.filter(pk=self.lights_price.pk).update(cost=300)
        ExtraPrice.objects.update(cost=20)
        hazers = self.event.extrainstance_set.get()
        hazers.save()  # nothing changed, so nothing is read again
        self.assertEqual(pricing.loose_lines(self.event), [])
        hazers.quant = 3
        hazers.save()
        self.assertEqual((hazers.cost, pricing.loose_lines(self.event)), (20, ['Hazer']))
        self.assertEqual(self.event.serviceinstance_set.get(service=self.lights).cost, 100)
        pricing.freeze(self.event)
        ExtraPrice.objects.update(cost=500)
        self.assertEqual(self.event.extrainstance_set.get().cost, 20)
        self.assertEqual(pricing.loose_lines(self.event), [])

    def test_changing_the_service_reads_its_price(self):
        pricing.freeze(self.event)
        line = self.event.serviceinstance_set.get(service=self.lights)
        line.detail = 'Blue'
        line.save()
        self.assertIsNotNone(line.frozen_unit_price)
        line.service = self.desk
        line.save()
        self.assertEqual((line.cost, line.priced_category), (50, self.sound))
        self.assertEqual(pricing.loose_lines(self.event), [str(self.desk)])
        extra = self.event.extrainstance_set.get()
        extra.extra = Extra.objects.create(name='Snake', cost=5, desc='', category=self.sound)
        extra.save()
        self.assertEqual(extra.priced_category, self.sound)

    def test_repricing_unfreezes_at_todays_prices(self):
        pricing.freeze(self.event)
        ServicePrice.objects.filter(pk=self.lights_price.pk).update(cost=200)
        # 100 more lighting, less 20% and plus 10% of it
        self.assertEqual(pricing.price_after_repricing(self.event), self.TOTAL + 90)
        self.assertComesTo(self.TOTAL)  # only looking
        pricing.reprice(self.event)
        self.assertComesTo(self.TOTAL + 90)
        self.assertIsNone(self.fresh().prices_frozen_on)

    def test_old_discount_events_freeze_too(self):
        Event2019.objects.filter(pk=self.event.pk).update(uses_new_discounts=False)
        event = self.fresh()
        was = event.cost_total
        pricing.freeze(event)
        self.raise_prices()
        Service.objects.filter(pk=self.lights.pk).update(category=Category.objects.create(name='Hoists'))
        self.assertComesTo(was)


class BreakdownTests(Priced, TestCase):
    """What the price breakdown lists, on the event page, a review, a quote's page and the bill payment form."""

    def rows(self, event):
        return render_to_string('price_breakdown.html', {'event': BaseEvent.objects.get(pk=event.pk)})

    def test_a_rental_is_listed_whatever_the_fee(self):
        self.assertEqual(self.rows(self.event).count('Lift'), 1)
        Pricelist.objects.update(rental_fee_percentage=0)
        page = self.rows(self.event)
        self.assertEqual((page.count('Lift'), page.count('sub-rental fee')), (1, 0))

    def test_services_left_on_a_gear_rental_are_taken_off_for_sga(self):
        gear = EventKind.objects.create(name='Gear out', priced_by_gear=True)
        page = self.rows(self.booked(kind=gear, is_sga_funded=True))
        self.assertInHTML('<td class="lnl-num text-danger">-$148.00</td>', page)  # 170 - 34 + 12
        self.assertNotIn('LNL services', self.rows(Event2019Factory.create(
            kind=gear, is_sga_funded=True, pricelist=self.list, uses_new_discounts=True)))

    def test_extras_are_listed_once_with_no_services_too(self):
        only = Event2019Factory.create(pricelist=self.list, uses_new_discounts=True)
        old = EventFactory.create()  # a 2012 event lists its extras by category
        for event in (only, old):
            ExtraInstance.objects.create(event=event, extra=self.hazer, quant=2)
            self.assertEqual(self.rows(event).count('Hazer'), 1)


class DiscountTests(Priced, TestCase):
    def test_an_automatic_discount_goes_when_it_is_no_longer_earned(self):
        self.assertEqual(list(self.event.applied_discounts.all()), [self.combo])
        self.event.serviceinstance_set.filter(service=self.desk).delete()
        pricing.apply_automatic_discounts(self.event)
        self.assertFalse(self.event.applied_discounts.exists())

    def test_one_ticked_by_hand_stays(self):
        self.event.applied_discounts.clear()
        self.event.serviceinstance_set.filter(service=self.desk).delete()
        self.event.applied_discounts.add(self.combo)
        pricing.apply_automatic_discounts(self.event)
        self.assertEqual(list(self.event.applied_discounts.all()), [self.combo])

    def test_a_missing_percentage_is_said_out_loud(self):
        self.assertEqual(pricing.problems(self.event), [])
        DiscountPrice.objects.all().delete()
        self.assertIn('has no percentage for "Combo"', pricing.problems(self.event)[0])
        self.assertIn('has no percentage', workflow.warnings_for(self.event, State.REVIEWED)[0].text)
        self.event.pricelist = None
        self.event.save()
        self.assertIn('It has no price list', pricing.problems(self.event)[0])


@no_weasyprint
class DocumentTests(Priced, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.payer = OrgFactory.create(name='Masque', exec_email='masque@example.com')
        self.event.org.add(self.payer)
        self.event.contact = UserFactory.create(email='client@example.com', is_superuser=False)
        self.event.save()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_event_billing', 'view_hidden_event', 'adjust_event_charges')))

    def allow(self):
        self.user.user_permissions.add(Permission.objects.get(codename='send_event_documents'))

    def make(self, kind='quote', about=None, **data):
        about = about or self.event
        name = 'events:group-make-document' if isinstance(about, EventGroup) else 'events:make-document'
        return self.client.post(reverse(name, args=[kind, about.pk]), data)

    def test_making_a_quote_emails_nobody(self):
        url = reverse('events:make-document', args=['quote', self.event.pk])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.allow()
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            made = self.make()
        document = Document.objects.get()
        detail = reverse('events:detail', args=[self.event.pk])
        self.assertRedirects(made, '%s?download=%d#billing' % (detail, document.pk), fetch_redirect_response=False)
        self.assertEqual((document.kind, document.version, document.total, document.sent_to, document.sent_by),
                         ('quote', 1, self.TOTAL, '', self.user))
        self.assertEqual(mail.outbox, [])
        self.assertEqual(documents.file_name(document), 'spring-gala-quote-1.pdf')
        self.raise_prices()
        self.assertEqual(self.fresh().cost_total, self.TOTAL)
        page = self.client.get(detail, {'download': document.pk})
        self.assertContains(page, 'Quote 1')
        self.assertContains(page, 'data-auto-download href="%s?download"' % reverse('events:document', args=[document.pk]))
        self.assertContains(page, reverse('events:accept-quote', args=[document.pk]))
        self.assertNotContains(self.client.get(detail), 'data-auto-download')

    def test_a_quote_waits_for_an_answer(self):
        self.allow()
        self.make()
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Waiting for the client')
        self.assertContains(page, 'Record their yes')
        self.assertNotContains(page, 'Accepted by')
        self.assertNotContains(page, 'Quote 1</a> for')  # it is this event's own

    def test_a_price_change_after_the_quote_says_so(self):
        self.allow()
        detail = reverse('events:detail', args=[self.event.pk])
        self.make('estimate')
        Rental.objects.all().delete()
        self.assertIsNone(documents.stale_quote(self.fresh()))  # estimates are rough
        self.make()
        self.assertIsNone(documents.stale_quote(self.fresh()))
        self.assertNotContains(self.client.get(detail), 'The price has changed')
        Rental.objects.create(event=self.event, name='Haze machine', quantity=1, cost=50, rental_fee_applied=False)
        quote, now = documents.stale_quote(self.fresh())
        self.assertEqual((quote.version, now), (1, quote.total + 50))
        self.assertContains(self.client.get(detail), 'The price has changed since quote 1')
        Event2019.objects.filter(pk=self.event.pk).update(state=State.ACCEPTED)
        self.assertTrue(any('price has changed' in caution.text
                            for caution in workflow.warnings_for(self.fresh(), State.CONFIRMED)))
        self.make()
        self.assertIsNone(documents.stale_quote(self.fresh()))

    def test_an_estimate_freezes_nothing(self):
        self.allow()
        self.make('estimate')
        self.assertIsNone(self.fresh().prices_frozen_on)

    def test_a_second_quote_replaces_the_first(self):
        self.allow()
        self.make()
        first = Document.objects.get()
        documents.accept(first, 'Sam')
        self.assertEqual(documents.accepted_quote(self.event), first)
        Rental.objects.all().delete()
        self.make()
        second = Document.objects.get(version=2)
        self.assertEqual(second.total, self.TOTAL - 230)
        self.assertIsNone(documents.accepted_quote(self.event))
        self.assertEqual([(d.version, d.counts) for d in documents.history(self.event)], [(2, True), (1, False)])
        self.assertContains(self.client.get(reverse('events:accept-quote', args=[first.pk]), follow=True), 'already')

    def test_versions_are_numbered_one_at_a_time(self):
        with mock.patch.object(QuerySet, 'select_for_update', autospec=True, side_effect=QuerySet.select_for_update) as lock:
            documents.keep(self.event, 'estimate', b'', 0)
        self.assertEqual([call.args[0].model for call in lock.call_args_list], [BaseEvent])

    def test_a_revised_quote_says_so_until_it_is_accepted(self):
        self.allow()
        detail = reverse('events:detail', args=[self.event.pk])
        self.make()
        self.assertNotContains(self.client.get(detail), 'Revised quote')  # the first one is only waiting
        documents.accept(Document.objects.get(), 'Sam')
        self.assertNotContains(self.client.get(detail), 'Revised quote')
        self.make()
        self.assertContains(self.client.get(detail), 'Revised quote not yet accepted')
        documents.accept(Document.objects.get(version=2), 'Sam')
        self.assertNotContains(self.client.get(detail), 'Revised quote')

    def test_accepting_tells_exec_and_confirms_nothing(self):
        self.allow()
        self.assertIn("hasn't accepted a quote", workflow.warnings_for(self.event, State.CONFIRMED)[-1].text)
        self.make()
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('events:accept-quote', args=[Document.objects.get().pk]), {'who': 'Sam Client'})
        document = Document.objects.get()
        self.assertEqual((document.accepted_by, document.accepted_recorded_by), ('Sam Client', self.user))
        self.assertIn('Sam Client accepted quote 1', mail.outbox[0].body)
        event = self.fresh()
        self.assertEqual(event.state, State.ACCEPTED)
        self.assertFalse(any('quote' in caution.text for caution in workflow.warnings_for(event, State.CONFIRMED)))
        self.assertFalse(StatusChange.objects.filter(event=event, to_state=State.CONFIRMED).exists())

    def test_a_wrong_price_needs_a_reason(self):
        self.allow()
        DiscountPrice.objects.all().delete()
        self.assertContains(self.make(), 'has no percentage')  # shown before anything is made
        self.assertContains(self.make(checked=1), 'This field is required')
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.make(checked=1, reason='The discount is gone on purpose').status_code, 302)

    def test_who_reads_one(self):
        self.allow()
        self.make()
        url = Document.objects.get().file.url
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.event.contact)
        self.assertEqual(self.client.get(url).status_code, 200)
        # Before review a client sees what was sent, not the price as it stands
        self.assertRedirects(self.client.get(reverse('events:bills:pdf', args=[self.event.pk])), url,
                             fetch_redirect_response=False)
        self.client.force_login(UserFactory.create(is_superuser=False))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_nothing_to_quote(self):
        self.allow()
        for values in ({'lnl_own': True}, {'state': State.REVIEWED}, {'state': State.CANCELLED}):
            self.assertFalse(documents.can_quote(self.booked(**values)), values)
        Event2019.objects.filter(pk=self.event.pk).update(state=State.REVIEWED)
        self.make()
        self.assertFalse(Document.objects.exists())

    def test_a_groups_quote_covers_its_events_and_accepting_it_accepts_theirs(self):
        self.allow()
        group = EventGroup.objects.create(name='NSO', payer=self.payer)
        other = self.booked()
        for event in (self.event, other, self.booked(state=State.CANCELLED)):
            groups.join(event, group, self.user)
        self.assertEqual(self.make(about=group).status_code, 302)
        document = Document.objects.get()
        self.assertEqual((document.group, document.total), (group, 2 * self.TOTAL))
        self.raise_prices()
        self.assertEqual(self.fresh(other).cost_total, self.TOTAL)
        documents.accept(document, 'Sam')
        self.assertEqual(documents.accepted_quote(self.fresh(other)), document)
        self.assertContains(self.client.get(group.get_absolute_url()), 'Accepted by Sam')

    def test_a_groups_quote_is_for_a_client_on_every_event_in_it(self):
        self.allow()
        group, other = EventGroup.objects.create(name='NSO', payer=self.payer), self.booked()
        for event in (self.event, other):
            groups.join(event, group, self.user)
        self.make(about=group)
        document = Document.objects.get()
        client = UserFactory.create(is_superuser=False)
        self.client.force_login(client)
        url, page = reverse('events:document', args=[document.pk]), reverse('events:detail', args=[self.event.pk])
        for event, code in ((self.event, 403), (other, 200)):
            type(event).objects.filter(pk=event.pk).update(contact=client)
            self.assertEqual(self.client.get(url).status_code, code)
            self.assertEqual(url in self.client.get(page).content.decode(), code == 200)

    def test_reviewing_one_of_a_groups_events_changes_no_price(self):
        self.allow()
        group, other = EventGroup.objects.create(name='NSO', payer=self.payer), self.booked()
        for event in (self.event, other):
            groups.join(event, group, self.user)
        self.make(about=group)
        Event2019.objects.filter(pk=other.pk).update(state=State.REVIEWED)
        self.assertIsNone(documents.stale_quote(group))
        self.assertIsNone(documents.stale_quote(self.fresh()))
        Event2019.objects.filter(pk=other.pk).update(state=State.CANCELLED)
        self.assertEqual(documents.stale_quote(group)[1], self.TOTAL)

    def test_a_quote_made_after_a_review_is_for_the_rest(self):
        self.allow()
        group, other = EventGroup.objects.create(name='NSO', payer=self.payer), self.booked(state=State.HAPPENED)
        for event in (self.event, other):
            groups.join(event, group, self.user)
        workflow.move(self.fresh(other), State.REVIEWED, self.user)
        self.make(about=group)
        self.assertEqual(Document.objects.get().total, self.TOTAL)
        self.assertIsNone(documents.stale_quote(group))
        self.raise_prices()
        pricing.reprice(self.fresh())
        self.assertGreater(documents.stale_quote(group)[1], self.TOTAL)

    def test_a_preview_keeps_nothing(self):
        self.allow()
        page = self.client.get(reverse('events:preview-document', args=['quote', self.event.pk]))
        self.assertEqual((page.status_code, page['Content-Type']), (200, 'application/pdf'))
        self.assertFalse(Document.objects.exists())
        self.assertIsNone(self.fresh().prices_frozen_on)

    def test_the_bill_emailed_is_kept(self):
        self.user.user_permissions.add(Permission.objects.get(codename='bill_event'))
        Event2019.objects.filter(pk=self.event.pk).update(state=State.REVIEWED, billing_org=self.payer)
        bill = Billing.objects.create(event=self.event, amount=self.TOTAL, date_billed=timezone.localdate())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('finance:bill-email', args=[self.event.pk, bill.pk]), {
                'subject': 'Bill', 'message': 'Attached', 'email_to_orgs': [self.payer.pk]})
        document = Document.objects.get()
        self.assertEqual((document.kind, document.total, document.sent_to), ('invoice', self.TOTAL, 'masque@example.com'))

    def test_repricing_page(self):
        url = reverse('events:reprice', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)  # changing the charges isn't enough
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_fund'))
        self.assertEqual(self.client.get(url).status_code, 302)  # nothing to undo
        pricing.freeze(self.event)
        ServicePrice.objects.filter(pk=self.lights_price.pk).update(cost=200)
        page = self.client.get(url)
        self.assertEqual((page.context['was'], page.context['now']), (self.TOTAL, self.TOTAL + 90))
        self.assertOk(self.client.post(url, {}))  # needs a reason
        self.client.post(url, {'reason': 'Moved to next year'})
        self.assertEqual(self.fresh().cost_total, self.TOTAL + 90)

    def test_the_repricing_page_asks_no_more_for_more_services(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_event_fund'))
        pricing.freeze(self.event)

        def add(n):
            for _ in range(n):
                service = ServiceFactory.create(category=self.sound)
                ServicePrice.objects.create(pricelist=self.list, service=service, cost=20)
                ServiceInstance.objects.create(event=self.event, service=service)
        self.assertQueriesHold(reverse('events:reprice', args=[self.event.pk]), add)


@no_weasyprint
class SnapshotTests(Priced, ViewTestCase):
    """The lines kept with each estimate and quote, as it was made."""

    def test_something_free_is_listed_too(self):
        free = ServiceFactory.create(category=self.lighting, longname='Stage management', base_cost=0)
        ServiceInstance.objects.create(event=self.event, service=free)
        documents.make(self.event, 'estimate', self.user)
        self.assertIn('0.00', [row['unit'] for row in Document.objects.get(kind='estimate').lines[0]['sections'][0]['rows']])

    def test_the_lines_add_up(self):
        for funded in (False, True):
            Event2019.objects.filter(pk=self.event.pk).update(is_sga_funded=funded)
            event = self.fresh()
            shown, = documents.snapshot(event)
            paid = sum(Decimal(row['total']) for section in shown['sections'] if not section['covered']
                       for row in section['rows'])
            self.assertEqual(paid, event.cost_total, funded)
            self.assertEqual(Decimal(shown['total']), event.cost_total)


class LineTests(Priced, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_hidden_event', 'edit_event_text')))
        self.lines = list(self.event.serviceinstance_set.all())

    def test_answers_to_a_services_questions(self):
        mics = ServicePrompt.objects.create(service=self.desk, question='How many microphones?')
        gone = ServicePrompt.objects.create(service=self.desk, question='Tape deck?', active=False)
        line = self.event.serviceinstance_set.get(service=self.desk)
        url = reverse('events:services', args=[self.event.pk])
        self.assertRedirects(self.client.get(reverse('events:requests', args=[self.event.pk])), url)
        page = self.client.get(url)
        self.assertContains(page, str(self.desk))
        self.assertContains(page, 'How many microphones?')
        self.assertNotContains(page, gone.question)
        box, prefix = 'line_%d_answer_%d' % (line.pk, mics.pk), 'line_%d_' % line.pk
        kept = {}
        for category in (self.lighting, self.sound):
            kept.update({'new_%d-TOTAL_FORMS' % category.pk: 0, 'new_%d-INITIAL_FORMS' % category.pk: 0})
        kept.update({'line_%d_service' % other.pk: other.service_id for other in self.event.serviceinstance_set.all()})
        self.client.post(url, dict(kept, **{box: '4', prefix + 'detail': 'One on a stand'}))
        line.refresh_from_db()
        self.assertEqual(([answer.text for answer in line.answers.all()], line.detail), (['4'], 'One on a stand'))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'How many microphones?')
        self.client.post(url, dict(kept, **{box: '', prefix + 'detail': ''}))
        self.assertFalse(line.answers.exists())

    def test_costs_from_finance(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_billing'))
        ParsedTransaction.objects.create(amount=Decimal('-450'), status=TransactionStatus.PENDING,
                                         linked_event=self.event, description='Film rights')
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Costs from finance')
        self.assertContains(page, 'Film rights')


class QuoteAcceptedEmailTests(TestCase):
    def test_exec_are_told_nothing_is_confirmed_only_while_it_is_not(self):
        for state, waits in ((State.ACCEPTED, True), (State.CONFIRMED, False)):
            with self.subTest(state=state), mock.patch('events.documents.tell_exec') as tell:
                quote = Document.objects.create(event=Event2019Factory.create(state=state), kind=Document.Kind.QUOTE,
                                                version=1, total=10)
                documents.accept(quote, 'Sam')
                self.assertEqual('Nothing is confirmed' in tell.call_args[0][1], waits)
