"""Groups are found by their role (``GroupRole``), never by their name."""
import datetime
import re
from importlib import import_module
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db.models import ProtectedError
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from access import tempids
from data.tests.util import ViewTestCase
from events import crew, home
from helpers import challenges
from helpers.challenges import MEMBER_ROLES, Role, has_role, missing_roles, with_role
from meetings.models import Meeting, MeetingType
from projection.models import ALUMNI, Projectionist

from . import lookups, mdc, radios
from .membership import membership_changes
from .models import GroupRole, Officer

User = get_user_model()


class RoleCase(ViewTestCase):
    """One person in each role's group, named after the role, and ``self.user`` a superuser."""

    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.user = User.objects.get(pk=self.user.pk)
        self.people, self.groups = {}, {}
        for role in Role:
            self.groups[role] = Group.objects.get_or_create(name=role.label)[0]
            self.people[role] = User.objects.create(
                username=role.value, first_name='Pat', last_name=role.label, email='%s@example.com' % role.value)
            self.people[role].groups.add(self.groups[role])

    def rename(self):
        for number, group in enumerate(self.groups.values()):
            group.name = 'Renamed %d' % number
            group.save()

    def without(self, *roles):
        GroupRole.objects.filter(role__in=roles).delete()


class RenameTests(RoleCase):
    def answers(self):
        """What the site says about everyone, by username, asked in every way it asks."""
        def names(people):
            return sorted(person.username for person in people)
        request = RequestFactory().get('/')
        request.user = self.user
        users = list(User.objects.order_by('pk'))
        page = self.client.get
        return {
            'standing': [(user.username, user.group_str, user.is_lnl, challenges.is_officer(user), tempids.may_ask(user),
                          tempids.needs_card(user), crew.may_be_chief(user)) for user in users],
            'chiefs': crew.who_may_be_chief([user.pk for user in users]),
            'lists': {name: names(page(reverse('accounts:' + name)).context['users'])
                      for name in ('officers', 'active', 'away', 'associate', 'alumni', 'inactive')},
            'pickers': {picker.__name__: names(picker().get_query('pat', request))
                        for picker in (lookups.UserLookup, lookups.AttendeeLookup, lookups.MemberLookup,
                                       lookups.OfficerLookup, lookups.AssocMemberLookup)},
            'search': {name: names(hit.obj for hit in page(reverse('search'), {'q': 'pat', 'in': 'people', 'group': name})
                                   .context['page'].object_list) for name in [*map(str, Role.labels[:6]), 'none']},
            'radios': (names(mdc.not_agreed()), names(radios._managers())),
            'quorum': page(reverse('accounts:secretary_dashboard')).context['num_active'],
            'suggested': names(membership_changes()['members_to_deactivate']),
            'police': (names(page(reverse('members:authorization')).context['callers']),
                       names(page(reverse('members:authorization')).context['fl'])),
            'api': page('/api/v1/officers').json(),
            'details': home._members_missing_details(),
            'retired': [p.user.username for p in Projectionist.objects.filter(ALUMNI) if p.is_alumni],
            'meeting': [page(reverse('meetings:detail', args=[self.meeting.pk])).context[key]
                        for key in ('active_present', 'active_total')],
            'opens': names(User.objects.filter(with_role(*MEMBER_ROLES))),
        }

    def test_renaming_every_group_changes_no_answer(self):
        Officer.objects.create(title='Example Officer', user=self.people[Role.OFFICER])
        Projectionist.objects.create(user=self.people[Role.ALUMNI])
        self.meeting = Meeting.objects.create(
            meeting_type=MeetingType.objects.first() or MeetingType.objects.create(name='Example'),
            datetime=timezone.now() - datetime.timedelta(days=1))
        self.meeting.attendance.set(self.people.values())
        before = self.answers()
        self.assertEqual(before['quorum'], 1)
        self.assertEqual({name: len(found) for name, found in before['lists'].items()}, dict.fromkeys(before['lists'], 1))
        self.assertEqual(before['police'], (['authorized-caller', 'facilities-liaison', 'officer'], ['facilities-liaison']))
        self.assertEqual((before['retired'], before['meeting'], len(before['api'])), (['alumni'], [1, 1], 1))
        self.assertEqual([len(before['search'][name]) for name in Role.labels[:6]], [1] * 6)
        self.rename()
        self.assertEqual(self.answers(), before)

    def test_changing_someones_groups_still_works(self):
        self.rename()
        officer, member = self.people[Role.OFFICER], self.people[Role.ACTIVE]
        title = Officer.objects.create(title='Example Officer', user=officer)
        with mock.patch('accounts.views.lookup_user', return_value=None):
            self.client.post(reverse('accounts:update', args=[officer.pk]), {
                'username': officer.username, 'first_name': 'Pat', 'last_name': 'Officer', 'email': officer.email,
                'groups': [self.groups[Role.ACTIVE].pk]})
        title.refresh_from_db()
        self.assertIsNone(title.user)
        self.assertFalse(has_role(User.objects.get(pk=officer.pk), Role.OFFICER))
        self.assertTrue(has_role(member, Role.ACTIVE))

    def test_several_groups_can_be_on_the_police_lists(self):
        more = Group.objects.create(name='Weekend callers')
        GroupRole.objects.create(role=Role.AUTHORIZED_CALLER, group=more)
        self.people[Role.ACTIVE].groups.add(more, self.groups[Role.AUTHORIZED_CALLER])
        callers = self.client.get(reverse('members:authorization')).context['callers']
        self.assertEqual(sorted(person.username for person in callers),
                         ['active', 'authorized-caller', 'facilities-liaison', 'officer'])


class MissingRoleTests(RoleCase):
    """A role no group has: nobody has it, nothing crashes, and the pages say so."""

    def test_nobody_is_let_in(self):
        self.without(*Role)
        for person in User.objects.filter(is_superuser=False):
            self.assertFalse(has_role(person, *Role) or person.is_lnl or tempids.may_ask(person))
            request = RequestFactory().get('/')
            request.user = person
            self.assertRaises(PermissionDenied, lookups.require_member, request)
        self.assertEqual(self.client.get('/api/v1/officers').status_code, 404)

    def test_the_pages_say_which(self):
        page = self.client.get(reverse('home'))
        self.assertNotContains(page, 'No group is set')
        self.without(Role.ACTIVE)
        self.assertEqual(missing_roles(), ['Active'])
        for url in (reverse('home'), reverse('accounts:active'), reverse('accounts:secretary_dashboard')):
            self.assertContains(self.client.get(url), 'No group is set as Active')
        self.assertContains(self.client.get(reverse('admin:accounts_grouprole_changelist')), 'No group is set as Active')
        self.assertNotContains(self.client.get(reverse('accounts:officers')), 'No group is set')
        self.without(*Role)
        for name in ('officers', 'active', 'away', 'associate', 'alumni', 'inactive', 'allmembers', 'mdc', 'shame'):
            self.assertOk(self.client.get(reverse('accounts:' + name)))

    def test_an_officer_keeps_their_title_when_no_group_is_officer(self):
        self.without(Role.OFFICER, Role.ASSOCIATE)
        self.user.groups.add(self.groups[Role.ACTIVE])  # Membership shows only to someone in LNL
        officer = self.people[Role.OFFICER]
        title = Officer.objects.create(title='Example Officer', user=officer)
        page = self.client.post(reverse('accounts:update', args=[officer.pk]), {
            'username': officer.username, 'first_name': 'Pat', 'last_name': 'Officer', 'email': officer.email,
            'title': title.pk, 'groups': [self.groups[Role.ACTIVE].pk]}, follow=True)
        self.assertContains(page, 'No group is set as Officer')
        title.refresh_from_db()
        self.assertEqual(title.user, officer)


class GuardTests(RoleCase):
    def setUp(self):
        super().setUp()
        self.role = GroupRole.objects.get(role=Role.ACTIVE)
        self.list = reverse('admin:accounts_grouprole_changelist')

    def test_a_group_with_a_role_cannot_be_deleted_and_the_admin_says_why(self):
        self.assertRaises(ProtectedError, self.groups[Role.ACTIVE].delete)
        url = reverse('admin:auth_group_delete', args=[self.groups[Role.ACTIVE].pk])
        page = self.client.get(url)
        self.assertContains(page, 'Give its roles to another group first')
        self.client.post(url, {'post': 'yes'})
        self.client.post(reverse('admin:auth_group_changelist'), {
            'action': 'delete_selected', '_selected_action': [self.groups[Role.ACTIVE].pk], 'post': 'yes'})
        self.assertTrue(Group.objects.filter(pk=self.groups[Role.ACTIVE].pk).exists())
        spare = Group.objects.create(name='Spare')
        self.client.post(reverse('admin:auth_group_delete', args=[spare.pk]), {'post': 'yes'})
        self.assertFalse(Group.objects.filter(pk=spare.pk).exists())

    def test_a_role_moves_to_another_group_in_the_list(self):
        spare = Group.objects.create(name='Spare')
        rows = list(GroupRole.objects.all())
        data = {'form-TOTAL_FORMS': len(rows), 'form-INITIAL_FORMS': len(rows), '_save': 'Save'}
        for number, row in enumerate(rows):
            data.update({'form-%d-id' % number: row.pk,
                         'form-%d-group' % number: spare.pk if row == self.role else row.group_id})
        page = self.client.get(self.list)
        self.assertContains(page, 'form-0-group')
        self.assertContains(page, reverse('admin:accounts_grouprole_change', args=[self.role.pk]))  # its history
        self.assertRedirects(self.client.post(self.list, data), self.list)
        self.people[Role.AWAY].groups.add(spare)
        self.assertTrue(has_role(self.people[Role.AWAY], Role.ACTIVE))
        self.assertFalse(has_role(self.people[Role.ACTIVE], Role.ACTIVE))

    def test_a_role_that_needs_a_group_has_one_and_keeps_it(self):
        self.assertRaises(ValidationError, GroupRole(role=Role.ACTIVE, group=self.groups[Role.AWAY]).full_clean)
        GroupRole(role=Role.AUTHORIZED_CALLER, group=self.groups[Role.AWAY]).full_clean()
        shared = GroupRole.objects.get(role=Role.AUTHORIZED_CALLER)
        for row, code in ((self.role, 403), (shared, 302)):
            url = reverse('admin:accounts_grouprole_delete', args=[row.pk])
            self.assertOk(self.client.post(url, {'post': 'yes'}), code)

    def test_only_a_superuser_changes_them(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertOk(self.client.get(self.list), 403)
        self.user.user_permissions.add(Permission.objects.get(codename='change_group'))
        self.assertNotContains(self.client.get(self.list), 'form-0-group')
        self.assertOk(self.client.post(reverse('admin:accounts_grouprole_delete', args=[self.role.pk])), 403)


class WhereRolesComeFromTests(TestCase):
    def test_a_group_made_with_the_name_takes_a_free_role(self):
        first = Group.objects.create(name='Officer')
        self.assertEqual([role.role for role in first.roles.all()], ['officer'])
        first.name = 'Exec'
        first.save()
        second = Group.objects.create(name='Officer')
        self.assertFalse(second.roles.exists())
        other = Group.objects.create(name='Example')
        other.name = 'Active'
        other.save()
        self.assertFalse(other.roles.exists())

    def test_the_fixture_brings_them_on_a_new_install(self):
        """Its Officer group lands on the number the migrations gave Repeater Manager. Loaded twice, it changes nothing."""
        for _ in range(2):
            call_command('loaddata', 'fixtures/groups.json', verbosity=0)
            self.assertEqual(dict(GroupRole.objects.values_list('role', 'group__name')),
                             {role.value: role.label for role in Role})
            self.assertEqual((GroupRole.objects.count(), missing_roles()), (len(Role), []))

    def test_the_migration_reads_todays_names_and_leaves_out_what_is_not_there(self):
        GroupRole.objects.all().delete()
        Group.objects.all().delete()
        with mock.patch.object(GroupRole, 'take_up'):
            Group.objects.bulk_create(Group(name=name) for name in (
                'Officer', 'Active', 'Example', 'Projection Facilities Liaison', 'Facilities Liaison'))
        import_module('accounts.migrations.0039_group_roles').by_name(apps, None)
        self.assertCountEqual(GroupRole.objects.values_list('role', 'group__name'), [
            ('officer', 'Officer'), ('active', 'Active'), ('facilities-liaison', 'Projection Facilities Liaison'),
            ('facilities-liaison', 'Facilities Liaison')])


class QueryTests(RoleCase):
    def test_asking_costs_no_query_once_the_groups_are_read(self):
        missing_roles()
        person = User.objects.prefetch_related('groups').get(pk=self.people[Role.OFFICER].pk)
        with self.assertNumQueries(0):
            self.assertEqual((person.group_str, person.is_lnl, has_role(person, Role.AWAY)), ('Officer', True, False))
        person = User.objects.get(pk=person.pk)
        with self.assertNumQueries(1):  # as reading their names was
            self.assertEqual(person.group_str, 'Officer')

    def test_a_change_is_seen_at_once_here_and_within_a_minute_elsewhere(self):
        person = self.people[Role.ACTIVE]
        self.assertTrue(has_role(person, Role.ACTIVE))
        GroupRole.objects.filter(role=Role.ACTIVE).update(group=self.groups[Role.AWAY])  # no signal: another worker's
        self.assertTrue(has_role(person, Role.ACTIVE))
        with mock.patch('helpers.challenges.time.monotonic', return_value=challenges._kept[0] + challenges.ROLE_SECONDS):
            self.assertFalse(has_role(person, Role.ACTIVE))


class NoNamesInCodeTests(SimpleTestCase):
    def test_no_code_finds_a_group_by_its_name(self):
        """Ask ``has_role`` or ``with_role``. Migrations and tests may name groups."""
        root = Path(__file__).parents[1]
        apart = re.compile(r'groups__name|(?<!Event)Group\.objects\.get\(|groups\.filter\(name|\bg(roup)?\.name (==|in) \w*(GROUP|[\'"])')
        found = [str(path.relative_to(root)) for app in root.iterdir() if (app / '__init__.py').is_file()
                 for path in app.rglob('*.py') if 'migrations' not in path.parts and 'tests' not in path.parts
                 and not path.name.startswith('test') and apart.search(path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])
