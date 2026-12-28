"""What people see of themselves and each other: what they typed in the new member wizard when they go back, two people
with one name in a picker, client names on a profile, hours in quarters, and a locked person's own profile. Every name
here is invented."""
from django.contrib.auth.models import Group, Permission
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import Hours
from events.tests.generators import Event2019Factory, OrgFactory, UserFactory

from . import lookups
from .models import Officer, User


class WizardKeepsWhatWasTypedTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.associate = Group.objects.get_or_create(name='Associate')[0]
        self.associate.user_set.add(self.user)
        self.address = reverse('accounts:onboarding-wizard')

    def step(self, number, **typed):
        return self.client.post(self.address, {'onboarding_wizard-current_step': number, **{
            '%s-%s' % (number, name): value for name, value in typed.items()}})

    def first(self):
        return self.step('0', first_name='Pat', last_name='Example', nickname='Patch', email='pat@example.com')

    def test_going_back_to_the_start_keeps_every_step(self):
        self.first()
        self.step('1', phone='5085550100', city='Worcester')
        page = self.client.get(self.address)  # a second tab, or the address typed again
        self.assertContains(page, 'Step 1 of 3')
        self.assertContains(page, 'value="Patch"')
        page = self.first()
        self.assertContains(page, 'Step 2 of 3')
        self.assertContains(page, '5085550100')
        self.assertContains(page, 'On file: Worcester.')  # saved when the step was passed, so it is on file now
        self.user.refresh_from_db()
        self.assertEqual((self.user.nickname, self.user.phone), ('Patch', '(508) 555-0100'))  # saved as each step passed

    def test_a_second_tab_does_not_stop_the_first_from_finishing(self):
        self.first()
        self.step('1', phone='5085550100')
        self.client.get(self.address)
        self.assertRedirects(self.step('2', answer='agreed'), reverse('home'))
        self.user.refresh_from_db()
        self.assertEqual((self.user.nickname, self.user.phone, self.user.onboarded), ('Patch', '(508) 555-0100', True))
        self.assertNotContains(self.client.get(self.address), '5085550100')  # finished, so it starts from the profile
        self.assertEqual(self.client.session['wizard_onboarding_wizard']['step_data'], {})

    def test_the_next_person_on_the_same_browser_sees_none_of_it(self):
        other = UserFactory.create(is_superuser=False, password='12345', email='other@example.com')
        self.associate.user_set.add(other)
        for leave in (lambda: self.client.post(reverse('accounts:logout')), lambda: None):  # signed out first, or not
            self.client.force_login(self.user)
            self.first()
            self.step('1', phone='5085550100')
            leave()
            self.client.force_login(other)
            page = self.client.get(self.address)
            self.assertNotContains(page, 'Patch')
            self.assertContains(page, 'other@example.com')
            page = self.step('0', first_name='Lee', last_name='Other', email='other@example.com')
            self.assertContains(page, 'Step 2 of 3')
            self.assertNotContains(page, '5085550100')


class SameNameTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.active = Group.objects.get_or_create(name='Active')[0]
        self.active.user_set.add(self.user)

    def found(self, channel, typed):
        return [row['match'] for row in self.client.get('/db/lookups/ajax_lookup/' + channel, {'term': typed}).json()]

    def test_two_people_with_one_name_show_their_usernames(self):
        for username, last in (('pexample', 'Example'), ('pexample2', 'Example'), ('pother', 'Other')):
            self.active.user_set.add(User.objects.create(username=username, first_name='Pat', last_name=last))
        for channel in ('Users', 'Attendees', 'Members'):
            with self.subTest(channel=channel):
                page = ' '.join(self.found(channel, 'pat'))
                self.assertIn('<strong>Pat Example [pexample]</strong>', page)
                self.assertIn('<strong>Pat Example [pexample2]</strong>', page)
                self.assertIn('<strong>Pat Other</strong>', page)  # nobody else has this name

    def test_the_box_gets_a_nickname_as_plain_text(self):
        self.active.user_set.add(User.objects.create(username='pexample', first_name='Pat', nickname='Patch',
                                                     last_name='Example'))
        for channel in ('Users', 'Attendees', 'Members'):
            with self.subTest(channel=channel):
                row, = [row for row in self.client.get('/db/lookups/ajax_lookup/' + channel, {'term': 'pat'}).json()
                        if 'Example' in row['value']]
                self.assertEqual(row['value'], 'Pat "Patch" Example')  # put in the box with .val(), as text
                self.assertIn('&quot;Patch&quot;', row['match'])  # the menu row is HTML, so stays escaped

    def test_a_name_is_escaped_with_its_username(self):
        for username in ('one', 'two'):
            User.objects.create(username=username, first_name='<b>Pat', last_name='Example')
        self.assertIn('&lt;b&gt;Pat Example [one]', lookups.UserLookup().format_match(
            lookups.UserLookup().get_query('example', None)[0]))


class ProfilePageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        Group.objects.get_or_create(name='Associate')[0].user_set.add(self.user)
        self.own, self.theirs = (OrgFactory(name=name) for name in ('Example Club', 'Other Club'))
        self.member = UserFactory.create(is_superuser=False)
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.member)
        for org in (self.own, self.theirs):
            org.associated_users.add(self.member)
        self.theirs.user_in_charge = self.member
        self.theirs.save()
        self.own.associated_users.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        self.address = reverse('accounts:detail', args=[self.member.pk])

    def test_a_client_is_a_link_only_for_whoever_may_open_it(self):
        links = {org: 'href="%s"' % reverse('orgs:detail', args=[org.pk]) for org in (self.own, self.theirs)}
        for org, status in ((self.own, 200), (self.theirs, 403)):
            self.assertOk(self.client.get(reverse('orgs:detail', args=[org.pk])), status)
        page = self.client.get(self.address)
        self.assertContains(page, links[self.own])
        self.assertNotContains(page, links[self.theirs])
        self.assertContains(page, 'Other Club')
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        self.assertContains(self.client.get(self.address), links[self.theirs], count=2)  # owner of, and member of

    def test_more_clients_ask_the_database_no_more(self):
        def add(n):
            for _ in range(n):
                org = OrgFactory(user_in_charge=self.member)
                org.associated_users.add(self.member)
        self.assertQueriesHold(self.address, add)

    def test_hours_are_shown_in_quarters(self):
        event = Event2019Factory()
        hours = Hours.objects.create(event=event, user=self.member, hours='0.75')
        for total, shown in (('0.75', '0.75'), ('8.50', '8.50'), ('9.00', '9')):
            Hours.objects.filter(pk=hours.pk).update(hours=total)
            self.assertContains(self.client.get(self.address),
                                '<tr><th scope="row">Hours worked</th><td>%s</td></tr>' % shown, html=True)


class LockedTests(ViewTestCase):
    def test_a_locked_person_changes_no_group_title_or_radio_id_of_their_own(self):
        associate, active, _ = (Group.objects.get_or_create(name=name)[0] for name in ('Associate', 'Active', 'Officer'))
        associate.user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=['change_membership', 'edit_mdc', 'view_member']))
        position = Officer.objects.create(title='Example Officer')
        typed = {'groups': [active.pk], 'title': position.pk, 'mdc': '0101', 'away_exp': '2031-01-01',
                 'repeater_agreement': 'agreed'}

        def save(person):
            page = self.client.post(reverse('accounts:update', args=[person.pk]), {
                'first_name': 'Pat', 'last_name': 'Example', 'email': 'pat@example.com', **typed})
            self.assertEqual(page.status_code, 302, page.context and page.context['form'].errors)
            person = User.objects.get(pk=person.pk)
            position.refresh_from_db()
            return [group.name for group in person.groups.all()], person.mdc, position.user

        User.objects.filter(pk=self.user.pk).update(locked=True)
        self.assertEqual(save(self.user), (['Associate'], None, None))
        # Somebody else's is still theirs to change, and their own once it is unlocked
        other = UserFactory.create(is_superuser=False)
        associate.user_set.add(other)
        self.assertEqual(save(other), (['Active'], '0101', other))
        typed.update(title='', mdc='0202')
        User.objects.filter(pk=self.user.pk).update(locked=False)
        self.assertEqual(save(self.user)[:2], (['Active'], '0202'))
