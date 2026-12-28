"""The PDF pages: workorders, bills, quotes and credits, alone and several in one file, who may open them, which
files a page may pull in, and how many queries they take."""
import contextlib
import datetime
import decimal
import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from pypdf import PdfReader, PdfWriter
from io import BytesIO
from unittest import mock

from events import documents
from data.tests.util import ViewTestCase
from events.tests.generators import mark, EventFactory, Event2019Factory, OrgFactory, UserFactory, ServiceFactory
from events.models import ExtraInstance, Extra, get_host, Category, Organization, Lighting, ServiceInstance, \
    Pricelist, Discount, Document, Event2019, EventRules, Fee, DiscountPrice, FeePrice, Rental, Quote
from projection.models import PITLevel, PitInstance, Projectionist
from .. import views


class CreditTests(TestCase):
    def test_a_credit_is_written_as_invoices_write_one(self):
        event = Event2019Factory.create(event_name='Show', uses_new_discounts=True)
        event.arbitraryfees.create(key_name='Sorry about the rain', key_value=-25, key_quantity=1)
        html = views._event_html(event)
        self.assertIn('-$25.00', html)
        self.assertNotIn('$-', html)


    def test_it_names_the_requester_the_worktag_and_who_made_it(self):
        """#754. Only an officer's name is printed as its maker, never the client reading it."""
        requester = UserFactory.create(first_name='Riley', last_name='Requester')
        officer = UserFactory.create(first_name='Olive', last_name='Officer')
        event = Event2019Factory.create(event_name='Show', uses_new_discounts=True, contact=requester, worktag='1234-AG')
        html = views._event_html(event, by=officer)
        for words in ('Riley Requester', '1234-AG', ' by Olive Officer'):
            self.assertIn(words, html)
        self.assertNotIn(' by ', views._event_html(event).split('Generated on:')[1].split('</span>')[0])


class LinkTests(TestCase):
    """ The pictures a PDF may hold: the site's own files, and nothing someone typed a link to. """

    def test_a_picture_from_elsewhere_is_left_out_of_the_workorder(self):
        event = Event2019Factory.create(event_name='Show', description='![plot](http://example.invalid/plot.png)')
        self.assertTrue(views.generate_pdfs_standalone([event.pk]).startswith(b'%PDF'))

    def test_only_files_of_the_site_are_found(self):
        self.assertTrue(views.link_callback('/static/img/pdf-lnl-logo.png', ''))
        upload = settings.MEDIA_URL + default_storage.save('photo.png', ContentFile(b'picture'))
        for address in ('http://example.invalid/a.png', '/static/../manage.py', '/static/none.png', upload):
            self.assertEqual(views.link_callback(address, ''), 'data:,', address)
            with self.assertRaises(Exception):
                views.url_fetcher('file://' + address)

    def test_a_file_is_not_found_by_where_it_is_on_the_server(self):
        """ Only ``/static/`` addresses are drawn: a path beside the site's code is not one. """
        for description, pictures in (('/static/img/pdf-lnl-logo.png', 1), ('static/img/pdf-lnl-logo.png', 0)):
            event = Event2019Factory.create(event_name='Show', description='![logo](%s)' % description)
            pdf = PdfReader(BytesIO(views.generate_pdfs_standalone([event.pk])))
            self.assertEqual(sum(len(page.images) for page in pdf.pages), pictures, description)

    def test_a_picture_is_drawn_wherever_the_site_was_started_from(self):
        with tempfile.TemporaryDirectory() as elsewhere, contextlib.chdir(elsewhere):
            pdf = PdfReader(views._xhtml2pdf('<p><img src="/static/img/pdf-lnl-logo.png"></p>'))
        self.assertEqual(sum(len(page.images) for page in pdf.pages), 1)


class PdfViewTest(TestCase):
    def setUp(self):
        self.e = EventFactory.create(event_name="First Test Event")
        self.e2 = EventFactory.create(event_name="Other Test Event")
        self.e3 = Event2019Factory.create(event_name="First 2019 Test Event")
        self.e4 = Event2019Factory.create(event_name="Another 2019 Test Event")
        self.e5 = Event2019Factory.create(event_name="New Discounts Test")
        self.user = UserFactory.create(password='123')
        self.client.login(username=self.user.username, password='123')

        self.category = Category.objects.create(name="Lighting", purpose="lighting")
        lighting = Lighting.objects.create(longname="Basic Lighting", base_cost=10.00,
                                           addtl_cost=5.00, category=self.category)
        self.lighting = ServiceInstance.objects.create(service=lighting, event=self.e3)
        self.extra = Extra.objects.create(name="Test Extra", cost=10.00, desc="A test extra", category=self.category)
        self.extra_instance = ExtraInstance.objects.create(event=self.e4, extra=self.extra, quant=1)

        self.organization = Organization.objects.create(name="Test org", phone="1234567890", user_in_charge=self.user)
        self.e4.org.add(self.organization)

        self.pricelist = Pricelist.objects.create(name="Test Pricelist")
        self.e5.pricelist = self.pricelist
        self.e5.uses_new_discounts = True
        self.e5.save()

        lighting_service = ServiceFactory(category=self.category, longname="First Lighting Service")
        ServiceInstance.objects.create(service=lighting_service, event=self.e5)
        lighting_service_2 = ServiceFactory(category=self.category, longname="Second Lighting Service")
        ServiceInstance.objects.create(service=lighting_service_2, event=self.e5)
        ExtraInstance.objects.create(extra=self.extra, event=self.e5, quant=3)

        sound = Category.objects.create(name="Sound", purpose="sound")
        sound_service = ServiceFactory(category=sound, longname="Sound Service")
        ServiceInstance.objects.create(service=sound_service, event=self.e5)
        sound_extra = Extra.objects.create(name="Test Sound Extra", cost=99.02, desc="A test sound extra", category=sound)
        ExtraInstance.objects.create(extra=sound_extra, event=self.e5, quant=1)

        rigging = Category.objects.create(name="Rigging", purpose="rigging")
        rigging_service = ServiceFactory(category=rigging, longname="Rigging Service")
        ServiceInstance.objects.create(service=rigging_service, event=self.e5)

        combo_discount = Discount.objects.create(name="Combo Discount")
        combo_discount.categories.add(self.category)
        combo_discount.categories.add(sound)
        self.e5.applied_discounts.add(combo_discount)
        DiscountPrice.objects.create(pricelist=self.pricelist, discount=combo_discount, percent=10)

        test_fee = Fee.objects.create(name="Test Fee")
        test_fee.categories.add(self.category)
        self.e5.applied_fees.add(test_fee)
        FeePrice.objects.create(pricelist=self.pricelist, fee=test_fee, percent=25)

        Rental.objects.create(event=self.e5, name="rental lights", cost=43, quantity=4, rental_fee_applied=True)
        Rental.objects.create(event=self.e5, name="rental transportation", cost=72, quantity=1, rental_fee_applied=False)


    def test_get_category_data(self):
        event_data = {
            'event': self.e,
            'is_event2019': False,
            'has_crew_sheet': False,
            'pull_places': [],
        }
        response = views.get_category_data(self.e)
        self.assertEqual(response, event_data)

        # New events
        event_data = {
            'event': self.e3,
            'is_event2019': True,
            'has_crew_sheet': False,
            'pull_places': [],
            'categories_data': [
                {
                    'category': self.category,
                    'serviceinstances_data': [{'attachment': False, 'serviceinstance': self.lighting}]
                }
            ]
        }
        response = views.get_category_data(self.e3)
        self.assertEqual(response, event_data)

    def test_get_extras(self):
        event_data = {
            'event': self.e,
            'is_event2019': False,
            'extras': {},
            'categories': [],
            'document': 'QUOTE',
            'made_by': None,
            'expiry_date': timezone.now() + datetime.timedelta(days=7),
            'quote_note': EventRules().quote_note,
        }
        response = views.get_quote_data(self.e)
        self.assertTrue(abs(response['expiry_date'] - event_data['expiry_date']) < datetime.timedelta(minutes=1))
        response.pop('expiry_date')
        event_data.pop('expiry_date')
        self.assertEqual(response, event_data)

        response = views.get_quote_data(self.e4)
        self.assertEqual(list(response['extras'][self.category]), [self.extra_instance])

    def test_event_pdf(self):
        response = self.client.get(reverse('events:pdf', args=[self.e.pk]))
        self.assertEqual(response.status_code, 200)

        # Test with new "2019" Events
        response = self.client.get(reverse('events:pdf', args=[self.e3.pk]))
        self.assertEqual(response.status_code, 200)

        # If passed "raw" parameter, display as HTML
        html_response = self.client.get(reverse('events:pdf', args=[self.e.pk]), {'raw': True})
        self.assertEqual(html_response.status_code, 200)
        self.assertContains(html_response, "WPI Lens and Lights Workorder")

    def test_a_workorder_with_nothing_booked_has_no_empty_event_type(self):
        self.assertContains(self.client.get(reverse('events:pdf', args=[self.e3.pk]), {'raw': True}), '>\n                        Service\n')
        self.assertNotContains(self.client.get(reverse('events:pdf', args=[self.e4.pk]), {'raw': True}), '>\n                        Service\n')

    def test_an_old_style_bill_has_no_heading_over_nothing(self):
        """A client reads it: no None for a worktag nobody gave, and no Overview with nothing under it."""
        from django.utils.formats import date_format
        Event2019.objects.filter(pk=self.e4.pk).update(worktag=None, description=None)
        url = reverse('events:bills:pdf', args=[self.e4.pk]) + '?raw=1'
        page = self.client.get(url)
        for words in ('None', 'Billed account:', 'Overview:'):
            self.assertNotContains(page, words)
        # The day it was made is written as the rest of the bill writes a day: no "May." or "Dec."
        self.assertContains(page, 'Generated date:</b> %s</p>' % date_format(timezone.localtime(), 'M j, Y'))
        Event2019.objects.filter(pk=self.e4.pk).update(worktag='1234-AG', description='A show in the quad')
        page = self.client.get(url)
        self.assertContains(page, '<b>Billed account:</b>')
        self.assertContains(page, '1234-AG')
        self.assertContains(page, 'Overview:</b> A show in the quad')

    def test_a_groups_document_writes_a_credit_as_an_invoice_does(self):
        """-$25.00, never $-25.00: an event can come to less than nothing when a credit is larger than its charges."""
        from types import SimpleNamespace
        from django.template.loader import render_to_string
        event = SimpleNamespace(datetime_start=timezone.now(), event_name='Spring Show', location='Example Hall',
                                is_sga_funded=False, cost_total=decimal.Decimal('-25'))
        page = render_to_string('pdf_templates/group-document.html', {
            'group': 'Spring Week', 'document': 'QUOTE', 'events': [event], 'total': decimal.Decimal('1234.5')})
        self.assertIn('<td>-$25.00</td>', page)
        self.assertIn('$1,234.50', page)
        self.assertNotIn('$-', page)
        # Nobody is named as paying, so there is no "For:" with nothing after it.
        self.assertNotIn('For:', page)
        self.assertIn('For:', render_to_string('pdf_templates/group-document.html', {
            'group': SimpleNamespace(payer='Example Club'), 'document': 'QUOTE', 'events': [event], 'total': 0}))

    def test_pdf_bill(self):
        response = self.client.get(reverse("events:bills:pdf", args=[self.e.pk]))
        self.assertEqual(response.status_code, 200)
        mark(self.e2, reviewed=True)
        self.e2.save()
        html_response = self.client.get(reverse("events:bills:pdf", args=[self.e2.pk]), {'raw': True})
        self.assertEqual(html_response.status_code, 200)
        self.assertContains(html_response, "INVOICE")

        # Test with new "2019" event (with extras)
        html_response = self.client.get(reverse("events:bills:pdf", args=[self.e4.pk]), {'raw': True})
        self.assertEqual(html_response.status_code, 200)
        self.assertContains(html_response, "QUOTE")

    def test_new_pdf_bill(self):
        html_response = self.client.get(reverse("events:bills:pdf", args=[self.e5.pk]), {'raw': True})
        self.assertEqual(html_response.status_code, 200)

        response = self.client.get(reverse("events:bills:pdf", args=[self.e5.pk]))
        self.assertEqual(response.status_code, 200)

        pdf = PdfReader(BytesIO(response.content))
        text = ''.join(page.extract_text() for page in pdf.pages)
        self.assertTrue("QUOTE" in text)
        self.assertTrue("New Discounts Test" in text)
        self.assertTrue("First Lighting Service" in text)
        self.assertTrue("Test Extra" in text)
        self.assertTrue("Combo Discount" in text)
        self.assertTrue("Test Fee" in text)
        self.assertTrue("Sound Service" in text)
        self.assertTrue("Test Sound Extra" in text)
        self.assertTrue("Rigging Service" in text)
        self.assertTrue("rental lights" in text)
        self.assertTrue("LNL sub-rental fee" in text)
        self.assertTrue("rental transportation" in text)

    def test_bill_pdf_standalone(self):
        # Test that a file is successfully returned
        self.assertIsNotNone(views.generate_event_bill_pdf_standalone(event=self.e4))

        # test with the new template
        self.assertIsNotNone(views.generate_event_bill_pdf_standalone(event=self.e5))

    def test_pdf_multi(self):
        response = self.client.get(reverse('events:pdf-multi', args=["%s,%s" % (self.e.pk, self.e2.pk)]))
        self.assertEqual(response.status_code, 200)

        # Test with no ids
        response = self.client.get(reverse('events:pdf-multi'))
        self.assertEqual(response.content, b"Should probably give some ids to return pdfs for.")

        # Test with "2019" event
        response = self.client.get(reverse('events:pdf-multi', args=["%s,%s" % (self.e3.pk, self.e4.pk)]))
        self.assertEqual(response.status_code, 200)

        # A number too long to be an event's
        response = self.client.get(reverse('events:pdf-multi', args=['9' * 30]))
        self.assertEqual(response.status_code, 404)

    def test_an_old_invoice_made_without_a_request_has_the_sites_address(self):
        """ As when it is attached to an email. """
        self.e4.state = 'reviewed'
        self.assertIn('href="%s%s"' % (get_host(), reverse('events:worktag-form', args=[self.e4.pk])),
                      views._event_html(self.e4))

    def test_bill_pdf_multi(self):
        html_response = self.client.get(reverse('events:bill-pdf-multi', args=["%s,%s" % (self.e.pk, self.e2.pk)]),
                                        {'raw': True})
        self.assertEqual(html_response.status_code, 200)
        self.assertTrue(b'QUOTE' in html_response.content)

        # Test with no ids
        response = self.client.get(reverse('events:bill-pdf-multi'))
        self.assertEqual(response.content, b"Should probably give some ids to return pdfs for.")

        # Test with "2019" event
        response = self.client.get(reverse('events:bill-pdf-multi', args=["%s,%s" % (self.e3.pk, self.e4.pk)]))
        self.assertEqual(response.status_code, 200)

        # The bills of both looks in one PDF, then the workorders of the same events
        every = ["%s,%s,%s,%s,%s" % (self.e.pk, self.e2.pk, self.e3.pk, self.e4.pk, self.e5.pk)]
        drawn = []

        def weasyprint(html, pdf_file):
            drawn.append(html)
            writer = PdfWriter()
            writer.add_blank_page(100, 200)
            writer.write(pdf_file)
        with mock.patch('pdfs.views.write_weasyprint_pdf', weasyprint):
            bills = PdfReader(BytesIO(self.client.get(reverse('events:bill-pdf-multi', args=every)).content))
        text = ''.join(page.extract_text() for page in bills.pages)
        for event in (self.e, self.e2, self.e3, self.e4):
            self.assertIn(event.event_name, text)
        self.assertEqual((len(drawn), self.e5.event_name in drawn[0]), (1, True))
        response = self.client.get(reverse('events:pdf-multi', args=every))
        self.assertEqual(response.status_code, 200)

        pdf = PdfReader(BytesIO(response.content))
        text = ''.join(page.extract_text() for page in pdf.pages)
        self.assertTrue("First Test Event" in text)
        self.assertTrue("Other Test Event" in text)
        self.assertTrue("First 2019 Test Event" in text)
        self.assertTrue("Another 2019 Test Event" in text)
        self.assertTrue("New Discounts Test" in text)

    def test_a_rental_with_no_fee_is_still_on_the_bill(self):
        url = reverse('events:bills:pdf', args=[self.e5.pk]) + '?raw=1'
        for percent, charged in ((10, True), (0, False)):
            Pricelist.objects.filter(pk=self.pricelist.pk).update(rental_fee_percentage=percent)
            page = self.client.get(url)
            self.assertContains(page, 'rental lights', count=1)
            self.assertContains(page, 'rental transportation', count=1)
            self.assertEqual('LNL sub-rental fee' in page.content.decode(), charged)

    def test_an_sga_funded_bills_sub_rentals_heading_keeps_its_cents(self):
        Rental.objects.filter(event=self.e5).delete()
        Rental.objects.create(event=self.e5, name="rental screen", cost=110.75, quantity=1, rental_fee_applied=True)
        Pricelist.objects.filter(pk=self.pricelist.pk).update(rental_fee_percentage=15)
        self.e5.is_sga_funded = True
        self.e5.save()
        page = self.client.get(reverse('events:bills:pdf', args=[self.e5.pk]) + '?raw=1')
        self.assertContains(page, '<span class="right category-header">$110.75</span>')

    def test_only_a_quote_expires(self):
        url = reverse('events:bills:pdf', args=[self.e5.pk]) + '?raw=1'
        self.assertContains(self.client.get(url), 'Expires on')
        mark(self.e5, reviewed=True)
        self.e5.save()
        page = self.client.get(url)
        self.assertContains(page, 'INVOICE')
        self.assertNotContains(page, 'Expires on')

    def log_in_with(self, *codenames):
        """ Someone with only these permissions, rather than setUp's superuser. """
        user = UserFactory.create(password='123', is_superuser=False)
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.login(username=user.username, password='123')
        return user

    def test_multi_pdfs_need_a_login(self):
        self.client.logout()
        for name in ('events:pdf-multi', 'events:bill-pdf-multi'):
            url = reverse(name, args=[str(self.e.pk)])
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn('login', response.url)

    def test_multi_pdfs_with_no_such_event(self):
        for name in ('events:pdf-multi', 'events:bill-pdf-multi'):
            self.assertEqual(self.client.get(reverse(name, args=['999998,999999'])).status_code, 404)

    def test_multi_pdfs_take_so_many_events(self):
        """ As many as the event list shows on a page, and some over. The same event twice counts once. """
        many = ','.join(str(self.e3.pk + n) for n in range(views.MOST_AT_ONCE + 1))
        for name in ('events:pdf-multi', 'events:bill-pdf-multi'):
            self.assertEqual(self.client.get(reverse(name, args=[many])).status_code, 400)
        again = ','.join([str(self.e3.pk)] * (views.MOST_AT_ONCE + 1))
        self.assertEqual(self.client.get(reverse('events:pdf-multi', args=[again])).status_code, 200)

    def test_pdf_multi_asks_what_each_workorder_asks(self):
        url = reverse('events:pdf-multi', args=["%s,%s" % (self.e3.pk, self.e4.pk)])
        type(self.e3).objects.filter(pk__in=[self.e3.pk, self.e4.pk]).update(visibility='members')
        self.log_in_with('view_event')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.log_in_with('view_events', 'view_event_reports')
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_hidden_events_workorder_is_only_for_those_who_may_see_the_event(self):
        """A member may read the workorders of listed events, but a hidden event's only with ``view_hidden_event``."""
        type(self.e3).objects.filter(pk=self.e3.pk).update(visibility='officers')
        url = reverse('events:pdf', args=[self.e3.pk])
        self.log_in_with('view_events', 'view_event_reports')
        self.assertEqual(self.client.get(url).status_code, 403)
        multi = reverse('events:pdf-multi', args=["%s,%s" % (self.e3.pk, self.e4.pk)])
        self.assertEqual(self.client.get(multi).status_code, 403)
        self.log_in_with('view_events', 'view_event_reports', 'view_hidden_event')
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_hidden_events_bill_is_only_for_those_who_may_see_the_event(self):
        """ The same goes for its bill, and the quotes that were kept. """
        type(self.e3).objects.filter(pk=self.e3.pk).update(visibility='officers')
        document = documents.keep(self.e3, Document.Kind.QUOTE, b'%PDF-1.4', 10)
        pages = [reverse('events:bills:pdf', args=[self.e3.pk]), reverse('events:bill-pdf-multi', args=[str(self.e3.pk)]),
                 reverse('events:view-quote', args=[Quote.objects.create(event=self.e3, html='<p>Old</p>').pk]) + '?raw=1',
                 document.private_file_url()]
        needs = ['view_events', 'view_event_billing', 'bill_event']
        for permissions, status in ((needs, 403), ([*needs, 'view_hidden_event'], 200)):
            self.log_in_with(*permissions)
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, status, page)

    def test_bill_pdf_multi_asks_what_each_bill_asks(self):
        """ An event that isn't approved takes bill_event too, and one refusal refuses them all. """
        mark(self.e3, approved=True)
        self.e3.save()
        url = reverse('events:bill-pdf-multi', args=["%s,%s" % (self.e3.pk, self.e4.pk)])
        self.log_in_with('view_events', 'view_event_billing')
        self.assertEqual(self.client.get(url).status_code, 403)
        mark(self.e4, approved=True)
        self.e4.save()
        self.assertEqual(self.client.get(url).status_code, 200)

        # One of e4's client's people gets e4's bill, but not a PDF with someone else's event in it.
        self.organization.associated_users.add(self.log_in_with())
        self.assertEqual(self.client.get(reverse('events:bill-pdf-multi', args=[str(self.e4.pk)])).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_a_client_gets_the_quote_they_were_sent_until_the_review(self):
        """ On its own page and in one PDF with others: never a price LNL hasn't sent. """
        page = PdfWriter()
        page.add_blank_page(100, 200)
        sent = BytesIO()
        page.write(sent)
        documents.keep(self.e4, Document.Kind.QUOTE, sent.getvalue(), 10)
        mark(self.e4, approved=True)
        self.e4.save()
        self.organization.associated_users.add(self.log_in_with())
        many = reverse('events:bill-pdf-multi', args=[str(self.e4.pk)])

        def sizes():
            return [tuple(page.mediabox)[2:] for page in PdfReader(BytesIO(self.client.get(many).content)).pages]
        self.assertEqual(self.client.get(reverse('events:bills:pdf', args=[self.e4.pk])).status_code, 302)
        self.assertEqual(sizes(), [(100, 200)])
        mark(self.e4, reviewed=True)
        self.e4.save()
        self.assertNotIn((100, 200), sizes())

    def test_estimate(self):
        """ Before review the quote can say ESTIMATE in its corner instead. An invoice never does. """
        url = reverse("events:bills:pdf", args=[self.e.pk])
        for reviewed, asked, word in ((False, '', 'QUOTE'), (False, '&estimate=1', 'ESTIMATE'),
                                      (True, '&estimate=1', 'INVOICE')):
            mark(self.e, reviewed=reviewed)
            self.e.save()
            response = self.client.get(url + '?raw=1' + asked)
            self.assertContains(response, '>%s</h1>' % word)

    def test_looking_keeps_nothing(self):
        """ Only making a quote or sending a bill keeps one (events/documents.py). """
        self.client.get(reverse("events:bills:pdf", args=[self.e.pk]))
        self.assertIsNotNone(views.generate_event_bill_pdf_standalone(event=self.e4))
        self.client.get(reverse('events:bill-pdf-multi', args=["%s,%s" % (self.e2.pk, self.e3.pk)]))
        self.assertFalse(Quote.objects.exists())
        self.assertFalse(Document.objects.exists())

    def test_an_old_quote_still_opens_as_it_was(self):
        quote = Quote.objects.create(event=self.e, html='<html><body><p>Two hundred dollars</p></body></html>')
        url = reverse("events:view-quote", args=[quote.pk])
        self.assertContains(self.client.get(url, {'raw': 1}), 'Two hundred dollars')
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(self.client.get(url).content)).pages)
        self.assertIn('Two hundred dollars', text)


class QueryTests(ViewTestCase):
    """ A PDF of several rows asks the database no more as it gets longer. """

    def setUp(self):
        super().setUp()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)

    def test_the_projectionist_list(self):
        level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        licensed = PITLevel.objects.create(name_short='L', name_long='License', ordering=9, purpose='license')

        def add(n):
            for number in range(n):
                person = Projectionist.objects.create(user=UserFactory.create())
                PitInstance.objects.create(projectionist=person, pit_level=level, created_on=timezone.now().date())
                if number % 2:
                    PitInstance.objects.create(projectionist=person, pit_level=licensed,
                                               created_on=timezone.now().date())
        self.assertQueriesHold(reverse('projection:pdf') + '?raw=1', add)
        # A name and "(license expired)" fit on one line: the names' column is wider than a level's.
        self.assertContains(self.client.get(reverse('projection:pdf') + '?raw=1'), '<th width="28%" align="left"> Name </th>')

    def test_an_alum_is_listed_with_nothing_said_of_a_lapsed_license(self):
        lapsed = timezone.localdate() - timezone.timedelta(days=30)
        for last_name in ('Current', 'Retired'):
            Projectionist.objects.create(user=UserFactory.create(first_name='Pat', last_name=last_name),
                                         license_expiry=lapsed)
        Group.objects.get_or_create(name='Alumni')[0].user_set.add(get_user_model().objects.get(last_name='Retired'))
        page = self.client.get(reverse('projection:pdf') + '?raw=1')
        self.assertContains(page, 'Pat Current (license expired)')
        self.assertContains(page, 'Pat Retired')
        self.assertNotContains(page, 'Pat Retired (license')

    def test_workorders_in_one_pdf(self):
        """Each with a service, a crew chief in a department, a pull list line and a client."""
        from events.models import Position, PositionArea, PullItem
        service, client = ServiceFactory(longname='Test Service'), OrgFactory.create()

        def workorder():
            event = Event2019Factory.create(contact=self.user)
            event.org.add(client)
            ServiceInstance.objects.create(service=service, event=event)
            chief = Position.objects.create(event=event, person=UserFactory.create(), tier=Position.CHIEF)
            PositionArea.objects.create(position=chief, category=service.category)
            PullItem.objects.create(event=event, item='Cable', quantity=2)
            return str(event.pk)

        def count(ids):
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(reverse('events:pdf-multi', args=[','.join(ids)]), {'raw': 1})
                self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Cable', count=len(ids))
            return len(queries)
        ids = [workorder() for _ in range(5)]
        count(ids[:2])  # the first look fills Django's own caches
        self.assertEqual(count(ids), count(ids[:2]))

    def test_the_projectionist_list_leaves_out_a_deactivated_account(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        for name, active in (('Here', True), ('Gone', False)):
            person = Projectionist.objects.create(user=UserFactory.create(password='x', first_name=name, last_name='Person', is_active=active))
            PitInstance.objects.create(projectionist=person, pit_level=level, created_on=timezone.now().date())
        page = self.client.get(reverse('projection:pdf') + '?raw=1')
        self.assertContains(page, 'Here Person')
        self.assertNotContains(page, 'Gone Person')

    def test_the_projectionist_list_is_in_the_order_of_the_pages(self):
        """ By last name, then first, as Projectionists lists them: it was in the order the rows were made. """
        level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        for first, last in (('Pat', 'Zimmer'), ('Sam', 'Abbott'), ('Alex', 'Zimmer'), ('Lee', 'Moreno')):
            person = Projectionist.objects.create(user=UserFactory.create(first_name=first, last_name=last))
            PitInstance.objects.create(projectionist=person, pit_level=level, created_on=timezone.now().date())
        page = self.client.get(reverse('projection:pdf') + '?raw=1').content.decode()
        found = sorted(('Sam Abbott', 'Lee Moreno', 'Alex Zimmer', 'Pat Zimmer'), key=page.index)
        self.assertEqual(found, ['Sam Abbott', 'Lee Moreno', 'Alex Zimmer', 'Pat Zimmer'])

    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def test_bills_in_one_pdf(self):
        pricelist = Pricelist.objects.create(name="Test Pricelist")
        service = ServiceFactory(longname="Test Service")
        extra = Extra.objects.create(name="Test Extra", cost=10, desc="A test extra", category=service.category)
        client = OrgFactory.create()

        def bill():
            event = Event2019Factory.create(pricelist=pricelist, uses_new_discounts=True, contact=self.user)
            event.org.add(client)
            ServiceInstance.objects.create(service=service, event=event)
            ExtraInstance.objects.create(extra=extra, event=event, quant=2)
            return str(event.pk)

        def count(ids):
            with CaptureQueriesContext(connection) as queries, \
                    mock.patch('pdfs.views.write_weasyprint_pdf', lambda html, pdf_file: pdf_file), \
                    mock.patch('pdfs.views.PdfWriter'):
                self.assertEqual(self.client.get(reverse('events:bill-pdf-multi', args=[','.join(ids)])).status_code, 200)
            return len(queries)
        ids = [bill() for _ in range(5)]
        count(ids[:2])  # the first look fills Django's own caches
        self.assertEqual(count(ids), count(ids[:2]))
