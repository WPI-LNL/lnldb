"""The admin's Home sections: a section the reference load made no row for can be given one, and no other row can be added."""
from django.test import TestCase
from django.urls import reverse

from data.models import HOME_SECTIONS, HomeSection
from events.tests.generators import UserFactory

ADD = reverse('admin:data_homesection_add')


class MissingRowTests(TestCase):
    def setUp(self):
        self.client.force_login(UserFactory.create(password='x', is_superuser=True, is_staff=True))

    def test_a_section_with_no_row_can_be_given_one_where_it_already_sat(self):
        # The tests' database has no officer positions, so the load made this section no row
        self.assertFalse(HomeSection.objects.filter(key='minutes').exists())
        self.assertContains(self.client.get(reverse('admin:data_homesection_changelist')), ADD)
        response = self.client.post(ADD, {'key': 'minutes', 'active': 'on', 'order': '0'})
        self.assertRedirects(response, reverse('admin:data_homesection_changelist'))
        row = HomeSection.objects.get(key='minutes')
        self.assertEqual(row.order, {key: order for key, name, place, order in HOME_SECTIONS}['minutes'])
        # Its section can't be changed afterwards
        page = self.client.get(reverse('admin:data_homesection_change', args=[row.pk]))
        self.assertNotContains(page, 'name="key"')

    def test_an_order_typed_for_the_new_row_is_kept(self):
        self.client.post(ADD, {'key': 'minutes', 'active': 'on', 'order': '7'})
        self.assertEqual(HomeSection.objects.get(key='minutes').order, 7)

    def test_a_section_is_never_given_a_second_row(self):
        self.assertTrue(HomeSection.objects.filter(key='term').exists())
        response = self.client.post(ADD, {'key': 'term', 'active': 'on', 'order': '0'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HomeSection.objects.filter(key='term').count(), 1)

    def test_nothing_is_added_once_every_section_has_its_row(self):
        for key, name, place, order in HOME_SECTIONS:
            HomeSection.objects.get_or_create(key=key, defaults={'order': order})
        self.assertNotContains(self.client.get(reverse('admin:data_homesection_changelist')), ADD)
        self.assertEqual(self.client.get(ADD).status_code, 403)
