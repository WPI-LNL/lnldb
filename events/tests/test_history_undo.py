"""The admin's History never touches what belongs to an event. A version holds none of its crew, services or log, so
``events.admin.EventVersionAdmin`` puts back only a deleted event, and a record saved with one goes back without it."""
import reversion
from django.urls import reverse
from reversion.models import Version

from events.models import BaseEvent, Event, Event2019, EventGroup, ServiceInstance
from helpers.test_undo import GoesBack

from .generators import crew_row, Event2019Factory, EventFactory, OrgFactory, ServiceFactory, UserFactory


def rows_of(event):
    """How many rows of each model point at the event, leaving out those with none."""
    counts = {str(relation.field): relation.related_model._base_manager.filter(**{relation.field.name: event.pk}).count()
              for model in (BaseEvent, type(event)) for relation in model._meta.related_objects
              if not getattr(relation, 'parent_link', False)}
    return {name: count for name, count in counts.items() if count}


class EventUndoTests(GoesBack):
    def filled(self, factory):
        """An event with crew, hours, a log, a part and, on a 2019 event, a service."""
        event = factory.create()
        crew_row(tier='chief', person=UserFactory.create(), event=event)
        event.hours.create(user=UserFactory.create(), hours=2)
        event.status_changes.create(to_state='confirmed')
        event.occurrences.create(name='Setup', start=event.datetime_start, end=event.datetime_end)
        if factory is Event2019Factory:
            ServiceInstance.objects.create(event=event, service=ServiceFactory.create())
        return event

    def save_twice(self, *records):
        for _ in range(2):
            with reversion.create_revision():
                for record in records:
                    record.save()

    def refused(self, event, admin_name, version, *args):
        before, address = rows_of(event), reverse('admin:events_' + admin_name, args=[*args, version.pk])
        self.assertGreaterEqual(len(before), 4)
        for ask in (self.client.get, self.client.post):
            self.assertContains(ask(address, follow=True), 'Make the change by hand')
        self.assertEqual(rows_of(event), before)

    def test_an_older_version_of_an_event_is_not_put_back(self):
        for factory, admin_name in ((Event2019Factory, 'event2019'), (EventFactory, 'event')):
            event = self.filled(factory)
            self.save_twice(event)
            version = Version.objects.get_for_object(event).last()
            self.refused(event, admin_name + '_revision', version, event.pk)
            both = Version.objects.get_for_object_reference(BaseEvent, event.pk).last()
            self.refused(event, 'baseevent_revision', both, event.pk)

    def test_a_group_or_client_saved_with_an_event_goes_back_without_it(self):
        client = OrgFactory.create(name='Kite Society', user_in_charge=self.user, address='1 Road', phone='5085550100',
                                   email='a@example.com', exec_email='a@example.com')
        client.associated_users.add(self.user)
        for record in (client, EventGroup.objects.create(name='Kite Weekend')):
            event, deleted = self.filled(Event2019Factory), Event2019Factory.create()
            self.save_twice(record, event, deleted)
            deleted.delete()
            before, name = rows_of(event), record.name
            type(record).objects.filter(pk=record.pk).update(name='Renamed')
            BaseEvent.objects.filter(pk=event.pk).update(event_name='Renamed')
            self.assertEqual(self.go_back(Version.objects.get_for_object(record).last()), '')
            record.refresh_from_db()
            self.assertEqual((record.name, rows_of(event)), (name, before))
            self.assertEqual(BaseEvent.objects.get(pk=event.pk).event_name, 'Renamed')
            self.assertFalse(BaseEvent.objects.filter(pk=deleted.pk).exists())

    def test_a_deleted_event_comes_back_alone_and_the_page_says_so(self):
        """From its own admin's list or from the one of all events, whatever it was saved with."""
        client = OrgFactory.create(name='Kite Society')
        for factory, admin_model in ((Event2019Factory, Event2019), (EventFactory, Event), (Event2019Factory, BaseEvent)):
            event, stays = factory.create(event_name='Kite Night'), self.filled(Event2019Factory)
            event.org.add(client)
            event.arbitraryfees.create(key_name='Ladder', key_value=5, key_quantity=1)
            self.save_twice(event, stays, client)
            version = Version.objects.get_for_object_reference(admin_model, event.pk).first()
            pk, before = event.pk, rows_of(stays)
            event.delete()
            type(client).objects.filter(pk=client.pk).update(name='Renamed')
            address = reverse('admin:%s_recover' % admin_model._meta.label_lower.replace('.', '_'), args=[version.pk])
            self.assertContains(self.client.get(address), "Its crew, services, bills, files and log don&#x27;t.")
            self.assertFalse(BaseEvent.objects.filter(pk=pk).exists())
            self.assertEqual(self.go_back(version, 'recover'), '')
            event = BaseEvent.objects.get(pk=pk)
            self.assertEqual((type(event), event.event_name), (factory._meta.model, 'Kite Night'))
            self.assertEqual((event.org.get().name, event.arbitraryfees.get().key_name), ('Renamed', 'Ladder'))
            self.assertEqual(rows_of(stays), before)

    def test_what_going_back_would_lose(self):
        """Why django-reversion's own way back is never used here."""
        event = self.filled(Event2019Factory)
        self.save_twice(event)
        before = rows_of(event)
        Version.objects.get_for_object(event).last().revision.revert(delete=True)
        self.assertTrue(BaseEvent.objects.filter(pk=event.pk).exists())
        self.assertEqual((len(before), rows_of(event)), (5, {}))
