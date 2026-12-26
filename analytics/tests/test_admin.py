"""Analytics' lists in the Django admin."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from analytics.models import ChargeKind, EquipmentType


class PurposeTests(TestCase):
    """ The charts look for some rows by their purpose, so those stay. """

    def test_only_a_row_with_no_purpose_is_deleted(self):
        self.client.force_login(get_user_model().objects.create_superuser('root9', 'root9@example.com', 'x'))
        for model in (ChargeKind, EquipmentType):
            at = 'admin:analytics_%s_' % model._meta.model_name
            used = model.objects.exclude(purpose='').first()
            plain = model.objects.create(name='Kites', order=900)
            with self.subTest(model=model.__name__):
                self.client.post(reverse(at + 'delete', args=[used.pk]), {'post': 'yes'})
                self.client.post(reverse(at + 'changelist'), {
                    'post': 'yes', 'action': 'delete_selected', '_selected_action': [used.pk]})
                self.assertTrue(model.objects.filter(pk=used.pk).exists())
                self.client.post(reverse(at + 'delete', args=[plain.pk]), {'post': 'yes'})
                self.assertFalse(model.objects.filter(pk=plain.pk).exists())
