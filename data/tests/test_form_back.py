"""Which record a form page's Cancel and way back lead to when the view names more than one (``form_back`` and
``form_back_link`` in ``lnldb_tags``)."""
from django.test import TestCase
from django.urls import reverse

from data.templatetags.lnldb_tags import form_back, form_back_link
from events.tests.generators import Event2019Factory, UserFactory


class RecordOrderTests(TestCase):
    def test_the_event_comes_before_the_object_and_the_object_before_the_instance(self):
        event = Event2019Factory.create(event_name='Gala')
        ada = UserFactory.create(first_name='Ada', last_name='Example')
        rae = UserFactory.create(first_name='Rae', last_name='Example')
        to_event, to_ada = reverse('events:detail', args=[event.pk]), reverse('accounts:detail', args=[ada.pk])
        self.assertEqual(form_back({'instance': rae, 'object': ada, 'event': event}), to_event)
        self.assertEqual(form_back({'instance': rae, 'object': ada}), to_ada)
        # The way back is named after the same record
        self.assertEqual(form_back_link({'instance': rae, 'object': ada, 'event': event}), (to_event, str(event)))
        self.assertEqual(form_back_link({'instance': rae, 'object': ada}), (to_ada, str(ada)))

    def test_it_comes_back_to_the_tab_the_form_belongs_to(self):
        event = Event2019Factory.create(event_name='Gala')
        crew = reverse('events:detail', args=[event.pk]) + '#crew'
        self.assertEqual(form_back({'event': event, 'back_tab': 'crew'}), crew)
        self.assertEqual(form_back_link({'event': event, 'back_tab': 'crew'}), (crew, str(event)))
