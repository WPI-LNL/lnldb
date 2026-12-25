"""The bills of several events in one PDF, where one of them is a document a client was sent: it is handed over by the
document's own rule (``events.views.documents.can_read``), as on the document's own page."""
from io import BytesIO
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from pypdf import PdfReader, PdfWriter

from events import documents
from events.models import Document, EventGroup, Organization
from events.tests.generators import Event2019Factory, UserFactory, mark


class SentDocumentTests(TestCase):
    def setUp(self):
        self.event = Event2019Factory.create(event_name="Invented Gala")
        mark(self.event, approved=True)
        self.event.save()
        self.person = UserFactory.create(password='123', is_superuser=False)
        client = Organization.objects.create(name="Invented Society", phone="5550100", user_in_charge=self.person)
        self.event.org.add(client)
        page, sent = PdfWriter(), BytesIO()
        page.add_blank_page(100, 200)
        page.write(sent)
        documents.keep(self.event, Document.Kind.QUOTE, sent.getvalue(), 10)
        self.client.login(username=self.person.username, password='123')
        self.many = reverse('events:bill-pdf-multi', args=[str(self.event.pk)])

    def test_a_client_who_may_read_the_document_gets_it(self):
        response = self.client.get(self.many)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([tuple(page.mediabox)[2:] for page in PdfReader(BytesIO(response.content)).pages], [(100, 200)])

    def test_a_groups_document_is_there_once_for_all_of_its_events(self):
        group = EventGroup.objects.create(name="Invented Series")
        Document.objects.update(event=None, group=group)
        other = Event2019Factory.create(event_name="Invented Encore", group=group)
        mark(other, approved=True)
        other.save()
        other.org.set(self.event.org.all())
        type(self.event).objects.filter(pk=self.event.pk).update(group=group)
        many = reverse('events:bill-pdf-multi', args=['%d,%d' % (self.event.pk, other.pk)])
        self.assertEqual(len(PdfReader(BytesIO(self.client.get(many).content)).pages), 1)

    def test_the_documents_own_rule_is_asked(self):
        with mock.patch('events.views.documents.can_read', return_value=False) as asked:
            self.assertEqual(self.client.get(self.many).status_code, 403)
        self.assertEqual(asked.call_args.args[1], Document.objects.get())
