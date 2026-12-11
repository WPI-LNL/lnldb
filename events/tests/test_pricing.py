"""Frozen prices, automatic discounts, estimates and quotes, and an event's service lines."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import documents, groups, pricing, workflow
from events.models import (Category, Discount, DiscountPrice, Document, Event2019, EventGroup, Extra, ExtraInstance,
                           ExtraPrice, Fee, FeePrice, Pricelist, Rental, ServiceInstance, ServicePrice, ServicePrompt,
                           StatusChange, Vendor)
from events.states import State
from finance.calculators import event_prices
from finance.models import Billing, MultiBilling, ParsedTransaction, TransactionStatus

from .generators import Event2019Factory, OrgFactory, ServiceFactory, UserFactory


def blank_page(html, pdf_file):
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
        self.lighting, self.sound = (Category.objects.create(name=name) for name in ('Lighting', 'Sound'))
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

    def test_a_frozen_event_keeps_its_price(self):
        self.assertComesTo(self.TOTAL)
        pricing.freeze(self.event)
        self.raise_prices()
        self.assertComesTo(self.TOTAL)
        self.assertNotEqual(self.fresh(self.booked()).cost_total, self.TOTAL)

    def test_billing_freezes(self):
        Billing.objects.create(event=self.event, amount=1, date_billed=datetime.date(2027, 1, 1))
        other = self.booked()
        bill = MultiBilling.objects.create(date_billed=datetime.date(2027, 1, 1), amount=1, org=OrgFactory.create())
        bill.events.add(other)
        self.raise_prices()
        for event in (self.event, other):
            self.assertComesTo(self.TOTAL, event)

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
        self.assertEqual(line.cost, 50)
        self.assertEqual(pricing.loose_lines(self.event), [str(self.desk)])

    def test_repricing(self):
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
        self.assertComesTo(was)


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

    def send(self, kind='quote', about=None, **data):
        about = about or self.event
        name = 'events:group-send-document' if isinstance(about, EventGroup) else 'events:send-document'
        return self.client.post(reverse(name, args=[kind, about.pk]),
                                dict({'to': ['client@example.com'], 'message': 'Attached.'}, **data))

    def test_sending_a_quote(self):
        url = reverse('events:send-document', args=['quote', self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow()
        self.assertContains(self.client.get(url), 'masque@example.com')
        mail.outbox = []
        self.assertEqual(self.send(others='dean@example.com').status_code, 302)
        document = Document.objects.get()
        self.assertEqual((document.kind, document.version, document.total, document.sent_to, document.sent_by),
                         ('quote', 1, self.TOTAL, 'client@example.com, dean@example.com', self.user))
        self.assertEqual(mail.outbox[0].to, ['client@example.com', 'dean@example.com'])
        self.assertEqual(mail.outbox[0].attachments[0][0], 'spring-gala-quote-1.pdf')
        self.raise_prices()
        self.assertEqual(self.fresh().cost_total, self.TOTAL)
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Quote 1')
        self.assertContains(page, reverse('events:accept-quote', args=[document.pk]))

    def test_an_estimate_freezes_nothing(self):
        self.allow()
        self.send('estimate')
        self.assertIsNone(self.fresh().prices_frozen_on)

    def test_a_second_quote_replaces_the_first(self):
        self.allow()
        self.send()
        first = Document.objects.get()
        documents.accept(first, 'Sam')
        self.assertEqual(documents.accepted_quote(self.event), first)
        Rental.objects.all().delete()
        self.send(to=[])
        second = Document.objects.get(version=2)
        self.assertEqual((second.total, second.sent_to), (self.TOTAL - 230, ''))
        self.assertIsNone(documents.accepted_quote(self.event))
        self.assertEqual([(d.version, d.counts) for d in documents.history(self.event)], [(2, True), (1, False)])
        self.assertContains(self.client.get(reverse('events:accept-quote', args=[first.pk]), follow=True), 'already')

    def test_a_revised_quote_says_so_until_it_is_accepted(self):
        self.allow()
        detail = reverse('events:detail', args=[self.event.pk])
        self.send()
        self.assertNotContains(self.client.get(detail), 'Revised quote')  # the first one is only waiting
        documents.accept(Document.objects.get(), 'Sam')
        self.assertNotContains(self.client.get(detail), 'Revised quote')
        self.send()
        self.assertContains(self.client.get(detail), 'Revised quote not yet accepted')
        documents.accept(Document.objects.get(version=2), 'Sam')
        self.assertNotContains(self.client.get(detail), 'Revised quote')

    def test_accepting_tells_exec_and_confirms_nothing(self):
        self.allow()
        self.assertIn("hasn't accepted a quote", workflow.warnings_for(self.event, State.CONFIRMED)[-1].text)
        self.send()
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
        self.assertContains(self.send(), 'has no percentage')
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.send(reason='The discount is gone on purpose').status_code, 302)

    def test_who_reads_one(self):
        self.allow()
        self.send()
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
        self.send()
        self.assertFalse(Document.objects.exists())

    def test_a_group(self):
        self.allow()
        group = EventGroup.objects.create(name='NSO', payer=self.payer)
        other = self.booked()
        for event in (self.event, other, self.booked(state=State.CANCELLED)):
            groups.join(event, group, self.user)
        self.assertEqual(self.send(about=group, to=['masque@example.com']).status_code, 302)
        document = Document.objects.get()
        self.assertEqual((document.group, document.total), (group, 2 * self.TOTAL))
        self.raise_prices()
        self.assertEqual(self.fresh(other).cost_total, self.TOTAL)
        documents.accept(document, 'Sam')
        self.assertEqual(documents.accepted_quote(self.fresh(other)), document)
        self.assertContains(self.client.get(group.get_absolute_url()), 'Accepted by Sam')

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
        self.client.post(reverse('finance:bill-email', args=[self.event.pk, bill.pk]), {
            'subject': 'Bill', 'message': 'Attached', 'email_to_orgs': [self.payer.pk]})
        document = Document.objects.get()
        self.assertEqual((document.kind, document.total, document.sent_to), ('invoice', self.TOTAL, 'masque@example.com'))

    def test_repricing_page(self):
        url = reverse('events:reprice', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 302)  # nothing to undo
        pricing.freeze(self.event)
        ServicePrice.objects.filter(pk=self.lights_price.pk).update(cost=200)
        page = self.client.get(url)
        self.assertEqual((page.context['was'], page.context['now']), (self.TOTAL, self.TOTAL + 90))
        self.assertOk(self.client.post(url, {}))  # needs a reason
        self.client.post(url, {'reason': 'Moved to next year'})
        self.assertEqual(self.fresh().cost_total, self.TOTAL + 90)


class DocumentLinkTests(Priced, ViewTestCase):
    """ The page a client opens from the email, with no sign-in. """

    def setUp(self):
        super().setUp()
        drawing = mock.patch('pdfs.views.write_weasyprint_pdf', blank_page)
        drawing.start()
        self.addCleanup(drawing.stop)
        self.client_org = OrgFactory.create(name='Masque')
        self.event.org.add(self.client_org)
        self.lights.help_desc = 'Six moving lights and someone to run them'
        self.lights.save()
        mail.outbox = []
        self.quote = documents.send(self.event, 'quote', self.user, ['client@example.com'], 'Attached.')
        self.url = reverse('events:document-page', args=[self.quote.pk, documents.key_for(self.quote)])

    def test_it_shows_what_was_sent_to_whoever_has_the_link(self):
        self.assertIn(self.url, mail.outbox[0].body)
        self.client.logout()
        pricing.reprice(self.event)
        self.raise_prices()
        page = self.client.get(self.url)
        for words in ('Six moving lights', 'Combo (20%)', '-$34.00', 'LNL rental fee (15%)', '378.00', 'Sign in to accept'):
            self.assertContains(page, words)
        self.assertEqual(page['X-Robots-Tag'], 'noindex')
        self.assertEqual(self.client.get(self.url + 'pdf/')['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.post(self.url).status_code, 403)

    def test_something_free_is_listed_too(self):
        free = ServiceFactory.create(category=self.lighting, longname='Stage management', base_cost=0)
        ServiceInstance.objects.create(event=self.event, service=free)
        documents.send(self.event, 'estimate', self.user)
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

    def test_a_wrong_link(self):
        other = documents.send(self.booked(), 'quote', self.user)
        self.assertEqual(self.client.get(
            reverse('events:document-page', args=[other.pk, documents.key_for(self.quote)])).status_code, 404)

    def test_accepting_takes_one_of_the_clients_people(self):
        self.assertContains(self.client.get(self.url), 'Pass this link on')
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.client_org.associated_users.add(self.user)
        self.assertContains(self.client.get(self.url), 'Accept for Spring Gala')
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(self.url, {'note': 'See you there'}), self.url)
        self.quote.refresh_from_db()
        self.assertEqual((self.quote.accepted_recorded_by, self.quote.accepted_note), (self.user, 'See you there'))
        self.assertIn('See you there', mail.outbox[0].body)
        self.assertEqual(self.fresh().state, State.ACCEPTED)
        self.client.post(self.url)
        self.assertEqual(len(mail.outbox), 1)  # once

    def test_an_old_version_cannot_be_accepted(self):
        self.client_org.associated_users.add(self.user)
        documents.send(self.event, 'quote', self.user)
        page = self.client.get(self.url)
        self.assertContains(page, 'A newer version has been sent')
        self.assertNotContains(page, 'Accept for')
        self.client.post(self.url)
        self.quote.refresh_from_db()
        self.assertIsNone(self.quote.accepted_on)

    def test_invoices_have_no_page(self):
        bill = documents.keep(self.event, 'invoice', b'%PDF', 10)
        self.assertEqual(self.client.get(
            reverse('events:document-page', args=[bill.pk, documents.key_for(bill)])).status_code, 404)


class LineTests(Priced, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_hidden_event', 'edit_event_text')))
        self.lines = list(self.event.serviceinstance_set.all())

    def test_the_order_is_kept(self):
        url = reverse('events:order-lines', args=[self.event.pk])
        order = ['service-%d' % line.pk for line in reversed(self.lines)]
        self.assertEqual(self.client.post(url, {'line': order}).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='adjust_event_charges'))
        self.assertEqual(self.client.post(url, {'line': ['rental-1']}).status_code, 400)
        self.assertOk(self.client.post(url, {'line': order}))
        self.assertEqual(list(self.event.serviceinstance_set.all()), self.lines[::-1])

    def test_another_events_lines_are_left_alone(self):
        self.user.user_permissions.add(Permission.objects.get(codename='adjust_event_charges'))
        line = self.booked().serviceinstance_set.first()
        self.client.post(reverse('events:order-lines', args=[self.event.pk]), {'line': ['service-%d' % line.pk]})
        line.refresh_from_db()
        self.assertEqual(line.order, 0)

    def test_answers_to_a_services_questions(self):
        mics = ServicePrompt.objects.create(service=self.desk, question='How many microphones?')
        gone = ServicePrompt.objects.create(service=self.desk, question='Tape deck?', active=False)
        line = self.event.serviceinstance_set.get(service=self.desk)
        url = reverse('events:requests', args=[self.event.pk])
        page = self.client.get(url)
        self.assertContains(page, str(self.desk))
        self.assertContains(page, 'How many microphones?')
        self.assertNotContains(page, gone.question)
        box = 'answer_%d_%d' % (line.pk, mics.pk)
        self.client.post(url, {box: '4', 'service_%d' % line.pk: 'One on a stand'})
        line.refresh_from_db()
        self.assertEqual(([answer.text for answer in line.answers.all()], line.detail), (['4'], 'One on a stand'))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'How many microphones?')
        self.client.post(url, {box: '', 'service_%d' % line.pk: ''})
        self.assertFalse(line.answers.exists())

    def test_a_retired_vendor_stays_on_its_rentals(self):
        from events.forms import RentalForm
        old = Vendor.objects.create(name='Old', active=False)
        self.assertNotIn(old, RentalForm().fields['vendor'].queryset)
        self.assertIn(old, RentalForm(instance=Rental(vendor=old)).fields['vendor'].queryset)

    def test_costs_from_finance(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_billing'))
        ParsedTransaction.objects.create(amount=Decimal('-450'), status=TransactionStatus.PENDING,
                                         linked_event=self.event, description='Film rights')
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Costs from finance')
        self.assertContains(page, 'Film rights')
