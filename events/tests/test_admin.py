import reversion
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.tests.generators import Event2019Factory, EventFactory


class EventAdminHistoryTests(ViewTestCase):
    """
    An event's History page in the admin lists the versions django-reversion saved.

    django-polymorphic's child admin chooses its own history templates, ending in Django's,
    which cannot read reversion's list: it showed empty rows on Django 4.2 and crashes on 5.1+.
    """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def check_history(self, event, admin_name):
        with reversion.create_revision():
            reversion.set_user(self.user)
            reversion.set_comment('Changed the name')
            event.event_name = 'Renamed sample event'
            event.save()

        for url in (reverse('admin:%s_history' % admin_name, args=[event.pk]),
                    reverse('admin:events_baseevent_history', args=[event.pk])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertContains(response, 'Changed the name')
            self.assertContains(response, 'Choose a date from the list below to revert')

    def test_a_2019_event(self):
        self.check_history(Event2019Factory.create(event_name='Sample event'), 'events_event2019')

    def test_an_old_style_event(self):
        self.check_history(EventFactory.create(event_name='Sample event'), 'events_event')
