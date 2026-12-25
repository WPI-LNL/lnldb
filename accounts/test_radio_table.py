"""Edit radios when the table was opened before someone else added a radio: the radio it doesn't hold still counts
for the rule that no two radios share an MDC. Every name here is invented."""
from django.contrib.auth.models import Permission
from django.urls import reverse

from data.tests.util import ViewTestCase

from .models import Radio


class StaleRadioTableTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=['edit_mdc', 'use_radio']))
        self.spare = Radio.objects.create(name='Spare 1', mdc='0101')

    def save(self, *new):
        """Send the table as it was opened, with only Spare 1 saved, and ``new`` rows typed under it."""
        rows = ({'id': self.spare.pk, 'name': 'Spare 1', 'mdc': '0101', 'notes': ''}, *new)
        data = {'radios-TOTAL_FORMS': len(rows), 'radios-INITIAL_FORMS': 1}
        for number, row in enumerate(rows):
            data.update({'radios-%d-%s' % (number, name): value for name, value in row.items()})
        return self.client.post(reverse('accounts:mdc_radios'), data)

    def test_a_radio_added_meanwhile_keeps_its_mdc(self):
        Radio.objects.create(name='Shop', mdc='0202')  # added by someone else after the table was opened
        for typed in ('0202', '0202-B', ' 0202 '):  # the same, or the same first four characters
            with self.subTest(typed=typed):
                page = self.save({'name': 'Spare 2', 'mdc': typed, 'notes': ''})
                self.assertContains(page, 'Shop has 0202 too')
                self.assertFalse(Radio.objects.filter(name='Spare 2').exists())
        self.assertRedirects(self.save({'name': 'Spare 2', 'mdc': '0203', 'notes': ''}),
                             reverse('accounts:radio-checkout'))
        self.assertEqual(sorted(Radio.objects.values_list('name', 'mdc')),
                         [('Shop', '0202'), ('Spare 1', '0101'), ('Spare 2', '0203')])

    def test_a_members_radio_has_no_mdc_to_clash_with(self):
        Radio.objects.create(owner=self.user, manufacturer='Example', radio_model='One', serial='1')
        self.assertRedirects(self.save({'name': 'Spare 2', 'mdc': '0202', 'notes': ''}),
                             reverse('accounts:radio-checkout'))
