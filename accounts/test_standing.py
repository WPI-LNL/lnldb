"""A person's standing in one word (``User.group_str``) for every mix of groups, and what each step of the new member
wizard hands its form."""
from itertools import combinations

from django import test
from django.contrib.auth.models import Group

from .models import User
from .onboarding import OnboardingWizard


class StandingTests(test.TestCase):
    #: The membership groups, highest standing first: the first one a person is in is their standing.
    ORDER = ('Officer', 'Active', 'Associate', 'Away', 'Inactive')

    def test_the_highest_group_is_the_standing_and_alumni_goes_in_front(self):
        groups = {name: Group.objects.get_or_create(name=name)[0]
                  for name in (*self.ORDER, 'Alumni', 'Repeater Manager')}
        person = User.objects.create(username='pexample')
        self.assertEqual(person.group_str, 'Unclassified')
        for size in range(1, len(groups) + 1):
            for names in combinations(groups, size):
                person.groups.set([groups[name] for name in names])
                standing = next((name for name in self.ORDER if name in names), 'Unclassified')
                self.assertEqual(User.objects.get(pk=person.pk).group_str,
                                 ('Alum ' if 'Alumni' in names else '') + standing, names)


class WizardStepTests(test.TestCase):
    def kwargs(self, person, step):
        wizard = OnboardingWizard()
        wizard.request = test.RequestFactory().get('/')
        wizard.request.user = person
        return wizard.get_form_kwargs(step)

    def test_each_step_is_handed_what_its_form_takes(self):
        housed = User.objects.create(username='housed', addr='1 Elm St')
        new = User.objects.create(username='new')
        self.assertEqual([self.kwargs(housed, step) for step in ('0', '1', '2', None)],
                         [{}, {'has_address': True}, {'onboarding': True}, {}])
        self.assertEqual([self.kwargs(new, step) for step in ('0', '1', '2', None)],
                         [{}, {'has_address': False}, {'onboarding': True}, {}])
        new.addr = ''
        self.assertEqual(self.kwargs(new, '1'), {'has_address': False})
