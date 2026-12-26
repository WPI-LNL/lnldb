"""A permission on one object (``data.backends.PermissionShimBackend`` and the rules in ``*/perms.py``): the rules of a
permission answer for objects of the permission's own model, and the global permission for any object."""
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings

import lnldb.urls  # noqa: F401  (reads every perms.py)
from events.models import BaseEvent, Organization
from events.tests.generators import Event2019Factory, OrgFactory, UserFactory


def asking(person):
    """The person as a new request finds them, with nothing kept from an earlier question."""
    return get_user_model().objects.get(pk=person.pk)


class OrderTests(TestCase):
    def test_the_rules_are_asked_in_the_order_they_are_listed(self):
        """The same in every process: a set's order would differ from one to the next."""
        from accounts.perms import PERMISSION_LOGICS as PEOPLE
        from events.perms import PERMISSION_LOGICS as EVENTS
        for logics in (EVENTS, PEOPLE):
            for name in {name for name, _ in logics}:
                self.assertEqual(list(apps.get_model(name)._permission_logics),
                                 [rule for model, rule in logics if model == name], name)

    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def test_a_yes_the_event_itself_gives_asks_nothing_about_its_clients(self):
        person = UserFactory.create(is_superuser=False)
        event = Event2019Factory.create(contact=person)
        event.org.add(OrgFactory.create())
        event, person = BaseEvent.objects.get(pk=event.pk), asking(person)
        person.has_perm('events.view_hidden_event', Event2019Factory.create())  # what is read once, for any event
        with self.assertNumQueries(0):
            self.assertTrue(person.has_perm('events.view_hidden_event', event))


class OwnModelTests(TestCase):
    def setUp(self):
        self.person = UserFactory.create(password='123', is_superuser=False)
        self.event = Event2019Factory.create(event_name='Spring Concert')
        # A client that happens to have the event's key
        self.client_row = OrgFactory.create(pk=self.event.pk, name='Chess Club')
        self.assertEqual(self.event.pk, self.client_row.pk)

    def test_a_clients_rules_answer_for_the_client_only(self):
        Organization.objects.filter(pk=self.client_row.pk).update(user_in_charge=self.person)
        client_row = Organization.objects.get(pk=self.client_row.pk)
        person = asking(self.person)
        self.assertTrue(person.has_perm('events.edit_org_billing', client_row))
        self.assertFalse(person.has_perm('events.edit_org_billing', self.event))
        self.assertFalse(asking(self.person).has_perm('events.edit_org_billing', self.event))

    def test_an_events_rules_answer_for_the_event_only(self):
        self.event.contact = self.person
        self.event.save()
        event = BaseEvent.objects.get(pk=self.event.pk)
        person = asking(self.person)
        self.assertTrue(person.has_perm('events.view_hidden_event', event))
        self.assertFalse(person.has_perm('events.view_hidden_event', self.client_row))
        self.assertFalse(asking(self.person).has_perm('events.view_hidden_event', self.client_row))
        # Still theirs afterwards, and by the event's own class as well
        self.assertTrue(person.has_perm('events.view_hidden_event', self.event))

    def test_the_global_permission_counts_for_any_object(self):
        self.person.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        person = asking(self.person)
        self.assertTrue(person.has_perm('events.view_hidden_event', self.event))
        self.assertTrue(person.has_perm('events.view_hidden_event', self.client_row))

    def test_a_permission_with_no_rules_is_only_ever_global(self):
        person = asking(self.person)
        self.assertFalse(person.has_perm('meetings.view_mtg', self.event))
        self.person.user_permissions.add(Permission.objects.get(codename='view_mtg'))
        self.assertTrue(asking(self.person).has_perm('meetings.view_mtg', self.event))

    # With DEBUG on, the permission library also looks up each permission it is asked about. Production doesn't.
    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def test_checking_an_object_asks_the_database_nothing_more(self):
        self.event.contact = self.person
        self.event.save()
        event, person = BaseEvent.objects.get(pk=self.event.pk), asking(self.person)
        person.has_perm('events.view_hidden_event', event)  # the person's own permissions are read once
        with self.assertNumQueries(0):
            person.has_perm('events.view_hidden_event', event)
            person.has_perm('events.view_hidden_event', self.client_row)
