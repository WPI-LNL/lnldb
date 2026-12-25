"""What the WPI ID import says, line for line, which people a directory search makes accounts for, and who the
Members picker finds. Every person here is invented. ``tests.DirectoryTests`` and ``tests.WpiIdTests`` hold the rules;
these hold the whole answer."""
from io import StringIO
from unittest import mock

from django import test
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone

from . import graph, lookups
from .models import User


def directory_person(login, surname, employee_id, mail=None, nickname=None):
    return {'onPremisesSamAccountName': login, 'mailNickname': nickname or login, 'mail': mail or login + '@wpi.edu',
            'givenName': 'Pat', 'surname': surname, 'employeeId': employee_id}


class ImportOutputTests(test.TestCase):
    """``import_wpi_ids`` on one made-up directory: every line it prints, and every ID it leaves behind."""

    def setUp(self):
        make = User.objects.create
        make(username='plain', email='plain@wpi.edu', last_name='Example')
        make(username='oddname', email='pat.example@wpi.edu', last_name='Example')
        make(username='own', email='own@wpi.edu', student_id=111111111)
        make(username='holder', email='holder@wpi.edu', student_id=222222222)
        make(username='clash', email='clash@wpi.edu')
        make(username='reused', email='reused@wpi.edu', last_name='Older')
        make(username='crossed', email='someone@wpi.edu')
        make(username='nick', email='nick-old@example.com')
        make(username='twin', email='twin@wpi.edu')
        make(username='shared1', email='shared@wpi.edu')
        make(username='shared2', email='shared@wpi.edu')
        make(username='reach', email='old@example.com')
        make(username='reach2', email='reach@wpi.edu')
        make(username='blank', email='blank@wpi.edu')
        make(username='settled', email='settled@wpi.edu', student_id=123123123)
        self.people = [
            directory_person('plain', 'example', '333333333'),
            directory_person('pexample', 'Example', '444444444', mail='pat.example@wpi.edu'),
            directory_person('own', 'Own', '555555555'),
            directory_person('clash', 'Clash', '222222222'),
            directory_person('reused', 'Newer', '666666666'),
            directory_person('crossed', 'Crossed', '777777777'),
            directory_person('someone', 'Someone', '888888888'),
            directory_person('nlogin', 'Nick', '999999999', nickname='nick'),
            directory_person('twin', 'One', '101010101'),
            directory_person('twin', 'Two', '202020202', mail='twin2@wpi.edu'),
            directory_person('sharer', 'Shared', '303030303', mail='shared@wpi.edu'),
            directory_person('reach', 'Reach', '404040404'),
            directory_person('blank', 'Blank', 'n/a'),
            directory_person('settled', 'Settled', '123123123'),
        ]

    def run_import(self, *flags):
        out = StringIO()
        with mock.patch('accounts.graph.everyone', return_value=self.people):
            call_command('import_wpi_ids', *flags, stdout=out)
        return out.getvalue().splitlines()

    def ids(self):
        return dict(User.objects.exclude(student_id=None).values_list('username', 'student_id'))

    NOTES = [
        "Left alone, its ID is already on holder: clash",
        "Doubtful, the username is crossed@wpi.edu's, but the email is someone@wpi.edu's: crossed",
        "Doubtful, last name differs from reused@wpi.edu: reused",
        "Doubtful, another account has the same email: shared1",
        "Doubtful, another account has the same email: shared2",
        "Doubtful, finds more than one person in the directory: twin",
        "Doubtful, reach@wpi.edu is reached by more than one account: reach",
        "Doubtful, reach@wpi.edu is reached by more than one account: reach2",
        "Not matched, the username is a directory nickname, not a login name: nick",
    ]
    KEPT = "Kept, differs from own@wpi.edu (--replace to change): own"
    BEFORE = {'own': 111111111, 'holder': 222222222, 'settled': 123123123}

    def test_a_first_look_lists_what_it_would_do_and_saves_nothing(self):
        self.assertEqual(self.run_import(), [
            "Would fill: oddname -> pat.example@wpi.edu",
            "Would fill: plain -> plain@wpi.edu",
            self.KEPT, *self.NOTES,
            "Directory: 14 people. Accounts: 15. Filled 2, replaced 0, same 1, kept 1, no ID in the directory 1, "
            "ID on another account 1, doubtful 7, not in the directory 2.",
            "Nothing saved. Run again with --save to save."])
        self.assertEqual(self.ids(), self.BEFORE)

    def test_a_first_look_with_replace_lists_the_ids_it_would_change(self):
        self.assertEqual(self.run_import('--replace'), [
            "Would fill: oddname -> pat.example@wpi.edu",
            "Would fill: plain -> plain@wpi.edu",
            "Would replace: own -> own@wpi.edu",
            *self.NOTES,
            "Directory: 14 people. Accounts: 15. Filled 2, replaced 1, same 1, kept 0, no ID in the directory 1, "
            "ID on another account 1, doubtful 7, not in the directory 2.",
            "Nothing saved. Run again with --save to save."])
        self.assertEqual(self.ids(), self.BEFORE)

    def test_saving_fills_the_plain_matches_and_a_second_run_finds_them_the_same(self):
        self.assertEqual(self.run_import('--save'), [
            self.KEPT, *self.NOTES,
            "Directory: 14 people. Accounts: 15. Filled 2, replaced 0, same 1, kept 1, no ID in the directory 1, "
            "ID on another account 1, doubtful 7, not in the directory 2.",
            "Saved."])
        filled = {**self.BEFORE, 'plain': 333333333, 'oddname': 444444444}
        self.assertEqual(self.ids(), filled)
        self.assertEqual(self.run_import('--save', '--replace'), [
            *self.NOTES,
            "Directory: 14 people. Accounts: 15. Filled 0, replaced 1, same 3, kept 0, no ID in the directory 1, "
            "ID on another account 1, doubtful 7, not in the directory 2.",
            "Saved."])
        self.assertEqual(self.ids(), {**filled, 'own': 555555555})

    def test_an_id_given_up_in_the_same_run_can_go_to_the_account_after_it(self):
        """Accounts are taken by username, so with --replace an ID one gives up is free for a later one."""
        User.objects.create(username='zlast', email='zlast@wpi.edu')
        self.people.append(directory_person('zlast', 'Last', '111111111'))
        self.assertIn("Left alone, its ID is already on own: zlast", self.run_import('--save'))
        self.assertNotIn('zlast', self.ids())
        said = self.run_import('--save', '--replace')
        self.assertEqual(said[-2].split('. ')[2], "Filled 1, replaced 1, same 3, kept 0, no ID in the directory 1, "
                                                   "ID on another account 1, doubtful 7, not in the directory 2.")
        self.assertEqual((self.ids()['own'], self.ids()['zlast']), (555555555, 111111111))


class MemberPickerTests(test.TestCase):
    def test_nothing_typed_finds_nobody_and_each_word_must_match(self):
        """The Members picker never lists the whole club: with nothing typed it answers with nobody."""
        active = Group.objects.get_or_create(name='Active')[0]
        pat = User.objects.create(username='pexample', first_name='Pat', last_name='Example', nickname='Patch')
        lee = User.objects.create(username='lother', first_name='Lee', last_name='Other')
        User.objects.create(username='pguest', first_name='Pat', last_name='Guest')  # in no group
        active.user_set.add(pat, lee)
        find = lookups.MemberLookup().get_query
        self.assertEqual([list(find(typed, None)) for typed in ('', '   ')], [[], []])
        self.assertEqual([list(find(typed, None)) for typed in ('pat', 'patch', 'exam pat', 'pat other', 'lot')],
                         [[pat], [pat], [pat], [], [lee]])

    def test_active_members_come_before_the_alumni_who_would_fill_the_list(self):
        """A picker answers with 30 people. With a common name typed, the Active member is among them, not past
        the alumni whose last names sort earlier."""
        active, alumni = (Group.objects.get_or_create(name=name)[0] for name in ('Active', 'Alumni'))
        for number in range(lookups.LIMIT + 5):
            alumni.user_set.add(User.objects.create(username='alum%d' % number, first_name='Sam',
                                                    last_name='Alum %02d' % number))
        sam = User.objects.create(username='szed', first_name='Sam', last_name='Zed')
        active.user_set.add(sam)
        both = User.objects.create(username='syork', first_name='Sam', last_name='York')
        both.groups.add(active, alumni)  # in two of the picker's groups, listed once
        found = list(lookups.MemberLookup().get_query('sam', None))
        self.assertEqual((found[:2], len(found)), ([both, sam], lookups.LIMIT))
        self.assertEqual([person.last_name for person in found[2:4]], ['Alum 00', 'Alum 01'])


class DirectorySearchTests(test.TestCase):
    """``graph.search_or_create_users`` on one made-up answer: who gets an account, and what is on it."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def search(self, *people):
        answer = mock.Mock(**{'raise_for_status.side_effect': None, 'json.return_value': {'value': list(people)}})
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=answer):
            return graph.search_or_create_users('pat')

    def test_each_person_with_a_login_and_a_name_gets_an_account(self):
        soon = timezone.localdate().year + 6
        late = soon + 1
        User.objects.create(username='Known', email='known@example.com', first_name='Kept', class_year=2001)
        found = self.search(
            {'givenName': 'Pat', 'surname': 'Example', 'mail': 'pat@wpi.edu', 'onPremisesSamAccountName': 'pexample',
             'employeeId': '123456789', 'onPremisesExtensionAttributes': {'extensionAttribute2': '%02d' % (soon % 100)}},
            {'givenName': 'Lee', 'surname': 'Late', 'mail': None, 'onPremisesSamAccountName': 'llate',
             'onPremisesExtensionAttributes': {'extensionAttribute2': '%02d' % (late % 100)}},
            {'givenName': 'Guest', 'surname': 'Person', 'mail': 'guest@example.com'},
            {'givenName': None, 'surname': 'Nameless', 'onPremisesSamAccountName': 'nameless'},
            {'givenName': 'Onename', 'surname': None, 'onPremisesSamAccountName': 'onename'},
            {'surname': 'Staff', 'onPremisesSamAccountName': 'staff',
             'onPremisesExtensionAttributes': {'extensionAttribute2': 'n/a'}},
            {'givenName': 'Other', 'surname': 'Known', 'mail': 'other@wpi.edu', 'onPremisesSamAccountName': 'known',
             'employeeId': '987654321', 'onPremisesExtensionAttributes': {'extensionAttribute2': None}},
        )
        self.assertEqual(
            [(p.username, p.email, p.first_name, p.last_name, p.class_year, p.student_id) for p in found],
            [('pexample', 'pat@wpi.edu', 'Pat', 'Example', soon, 123456789),
             ('llate', 'llate@wpi.edu', 'Lee', 'Late', late - 100, None),
             ('staff', 'staff@wpi.edu', '', 'Staff', None, None),
             ('Known', 'known@example.com', 'Kept', '', 2001, None)])
        self.assertFalse(any(p.has_usable_password() for p in found[:3]))
        self.assertFalse(User.objects.filter(username__in=('nameless', 'onename')).exists())
