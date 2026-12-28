"""Card access: end date suggestions, the pages and who may use them, adding several levels at once, bulk requests,
temp IDs and cards, and the lockbox. Every name, ID and ring here is invented."""
import datetime
import io

import openpyxl
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events.models import BaseEvent
from events.states import State
from events.tests.generators import Event2019Factory, LeadFactory, UserFactory

from . import bulk, lockbox, reminders, removal, tempids
from .forms import MoveForm
from .models import (Access, AccessLevel, AccessReason, AccessRequest, BoxEvent, KeyRing, RequestLine,
                     TempCard, TempIDRequest, TempIDSettings, suggest_end)

TODAY = datetime.date(2030, 3, 10)


def reason(name, ends, **kwargs):
    return AccessReason.objects.create(name=name, ends=ends, **kwargs)


class SuggestedEndTests(TestCase):
    def setUp(self):
        self.student = UserFactory.create(is_superuser=False, class_year=2032)
        self.graduation = reason('Former Exec', AccessReason.GRADUATION, month=5, day=31)
        self.february = reason('Current Exec', AccessReason.NEXT_YEAR, month=2, day=31)
        self.never = reason('Advisor', AccessReason.NEVER)
        self.typed = reason('Interim', AccessReason.TYPED)

    def test_each_rule(self):
        self.assertEqual(self.graduation.suggest_end(self.student, TODAY), datetime.date(2032, 5, 31))
        self.assertEqual(self.february.suggest_end(self.student, TODAY), datetime.date(2031, 2, 28))
        self.assertIsNone(self.never.suggest_end(self.student, TODAY))
        self.assertIsNone(self.typed.suggest_end(self.student, TODAY))
        self.assertIsNone(self.graduation.suggest_end(UserFactory.create(is_superuser=False), TODAY))

    def test_a_graduation_already_past_suggests_nothing(self):
        alum = UserFactory.create(is_superuser=False, class_year=2024)
        self.assertIsNone(self.graduation.suggest_end(alum, TODAY))
        self.assertEqual(suggest_end([self.february, self.graduation], alum, TODAY), datetime.date(2031, 2, 28))

    def test_a_set_day_must_be_a_real_month_and_day(self):
        for wrong in ({'month': 13}, {'month': 0}, {'day': 32}):
            with self.subTest(wrong), self.assertRaises(ValidationError):
                AccessReason(name='Wrong', ends=AccessReason.NEXT_YEAR, **{'month': 2, 'day': 1, **wrong}).full_clean()

    def test_the_reasons_there_were_kept_may_31(self):
        from importlib import import_module
        from django.apps import apps
        # What they held was never read, so it is written over; the other kinds keep theirs
        AccessReason.objects.update(month=2, day=3)
        import_module('access.migrations.0023_graduation_month_and_day').may_31(apps, None)
        self.graduation.refresh_from_db()
        self.february.refresh_from_db()
        self.assertEqual([(r.month, r.day) for r in (self.graduation, self.february)], [(5, 31), (2, 3)])

    def test_a_graduation_reason_uses_its_own_month_and_day(self):
        december = reason('Winter graduate', AccessReason.GRADUATION, month=12, day=15)
        self.assertEqual(december.suggest_end(self.student, TODAY), datetime.date(2032, 12, 15))
        alum = UserFactory.create(is_superuser=False, class_year=TODAY.year)
        self.assertEqual(december.suggest_end(alum, TODAY), datetime.date(2030, 12, 15))

    def test_a_set_day_needs_its_month(self):
        for ends in (AccessReason.GRADUATION, AccessReason.NEXT_YEAR):
            with self.subTest(ends), self.assertRaises(ValidationError):
                AccessReason(name='No month', ends=ends).full_clean()
        AccessReason(name='No month', ends=AccessReason.NEVER).full_clean()

    def test_several_reasons_take_the_latest_and_never_wins(self):
        self.assertEqual(suggest_end([self.february, self.graduation], self.student, TODAY), datetime.date(2032, 5, 31))
        self.assertIsNone(suggest_end([self.graduation, self.never], self.student, TODAY))
        self.assertIsNone(suggest_end([self.typed], self.student, TODAY))


class AccessPageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.office = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')
        self.board = AccessLevel.objects.create(name='Student Org - Example - Board', short_name='Current Exec Board')
        self.former = reason('Former Exec', AccessReason.GRADUATION, month=5, day=31)
        self.current = reason('Current Exec', AccessReason.NEXT_YEAR, month=2, day=31)
        self.typed = reason('Interim', AccessReason.TYPED)
        self.never = reason('Advisor', AccessReason.NEVER)
        self.person = UserFactory.create(is_superuser=False, first_name='Pat', last_name='Example', class_year=2032,
                                         student_id=123456789)

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='access',
                                                                  codename__in=codenames))

    def add(self, level=None, reasons=None, ends='', **values):
        level = (level or self.board).pk
        data = {'person': self.person.pk, 'take_%d' % level: 'on', 'ends_%d' % level: ends,
                'reasons_%d' % level: [r.pk for r in reasons] if reasons else [self.current.pk],
                'status': Access.TO_REQUEST, 'note': ''}
        data.update(values)
        return self.client.post(reverse('access:new'), data)

    def test_the_list_needs_view_access_and_the_wpi_id_change_access(self):
        Access.objects.create(person=self.person, level=self.office, ends=TODAY)
        self.assertOk(self.client.get(reverse('access:list')), 403)
        self.grant('view_access')
        page = self.client.get(reverse('access:list'))
        self.assertContains(page, 'Pat Example')
        self.assertNotContains(page, '123456789')
        self.grant('change_access')
        self.assertContains(self.client.get(reverse('access:list')), '123456789')

    def test_adding_needs_add_access(self):
        self.grant('view_access')
        self.assertOk(self.add(), 403)
        self.assertFalse(Access.objects.exists())

    def test_a_blank_end_date_is_suggested(self):
        self.grant('view_access', 'add_access')
        self.assertEqual(self.add(reasons=[self.former]).status_code, 302)
        self.assertEqual(Access.objects.get().ends, datetime.date(2032, 5, 31))

    def test_a_reason_that_cant_suggest_needs_a_typed_date(self):
        self.grant('view_access', 'add_access')
        page = self.add(reasons=[self.typed])
        self.assertContains(page, 'Type an end date')
        self.assertFalse(Access.objects.exists())
        self.assertEqual(self.add(reasons=[self.typed], ends='2030-06-01').status_code, 302)

    def test_only_a_reason_that_never_ends_leaves_it_blank(self):
        self.grant('view_access', 'add_access')
        self.assertEqual(self.add(reasons=[self.never]).status_code, 302)
        self.assertIsNone(Access.objects.get().ends)

    def test_one_row_per_person_and_level(self):
        self.grant('view_access', 'add_access')
        self.add(reasons=[self.former])
        self.assertEqual(self.add(reasons=[self.former]).status_code, 200)
        self.assertEqual(Access.objects.count(), 1)

    def test_first_whose_then_several_levels_at_once(self):
        self.grant('view_access', 'add_access')
        self.assertContains(self.client.get(reverse('access:new')), 'value="Next"')
        for odd in ('abc', '²', ''):  # no one's number: asked again
            self.assertContains(self.client.get(reverse('access:new'), {'person': odd}), 'value="Next"')
        page = self.client.get(reverse('access:new'), {'person': self.person.pk, 'level': self.office.pk})
        self.assertContains(page, 'Former Exec: May 31, 2032')
        self.assertTrue(page.context['form']['take_%d' % self.office.pk].value())
        self.add(**{'take_%d' % self.office.pk: 'on', 'reasons_%d' % self.office.pk: [self.former.pk],
                    'ends_%d' % self.office.pk: ''})
        self.assertEqual({(a.level, a.ends) for a in Access.objects.all()},
                         {(self.board, suggest_end([self.current], self.person, timezone.localdate())),
                          (self.office, datetime.date(2032, 5, 31))})
        page = self.client.get(reverse('access:new'), {'person': self.person.pk})
        self.assertEqual(page.context['form'].rows, [])
        self.assertContains(page, 'Already on')
        self.assertContains(page, 'already listed on every level')
        Access.objects.filter(level=self.office).update(status=Access.ACTIVE, ends=datetime.date(2020, 5, 31))
        self.assertContains(self.client.get(reverse('access:new'), {'person': self.person.pk}), 'ended May 31, 2020')

    def test_with_no_levels_set_up_it_says_so(self):
        self.grant('view_access', 'add_access')
        AccessLevel.objects.all().delete()
        url, link = '%s?person=%d' % (reverse('access:new'), self.person.pk), reverse('admin:access_accesslevel_add')
        page = self.client.get(url)
        self.assertContains(page, 'There are no access levels')
        self.assertNotContains(page, 'every level')
        self.assertNotContains(page, link)
        self.grant('add_accesslevel')
        type(self.user).objects.filter(pk=self.user.pk).update(is_staff=True)
        self.assertContains(self.client.get(url), link)

    def test_more_levels_ask_the_database_no_more(self):
        self.grant('view_access', 'add_access')

        def add(n):
            for _ in range(n):
                number = AccessLevel.objects.count()
                AccessLevel.objects.create(name='Student Org - Example - Room %d' % number, short_name='Room %d' % number)
        self.assertQueriesHold('%s?person=%d' % (reverse('access:new'), self.person.pk), add)
        page = self.client.get(reverse('access:new'), {'person': self.person.pk})
        self.assertEqual(len(page.context['form'].rows), 7)
        for row in page.context['form'].rows:  # every level still offers every reason
            self.assertEqual([choice.choice_label for choice in row['reasons']],
                             ['Advisor', 'Current Exec', 'Former Exec', 'Interim'])

    def test_longer_lists_ask_the_database_no_more(self):
        self.grant('view_access', 'change_access')

        def more(n):
            for _ in range(n):
                person = UserFactory.create(is_superuser=False, class_year=2032)
                access = Access.objects.create(person=person, level=self.office, ends=TODAY, status=Access.ACTIVE)
                access.reasons.add(self.former)
                waiting = Access.objects.create(person=person, level=self.board, ends=TODAY)
                sent = AccessRequest.objects.create(made_by=self.user, file='access/example.xlsx')
                RequestLine.objects.create(request=sent, access=waiting, ends=TODAY)
        for name in ('list', 'requests'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse('access:' + name), more)

    def test_the_temp_id_level_is_only_given_through_temp_ids(self):
        self.grant('view_access', 'add_access')
        TempIDSettings.objects.update_or_create(pk=1, defaults={'level': self.office})
        page = self.client.get(reverse('access:new'), {'person': self.person.pk})
        self.assertEqual([row['level'] for row in page.context['form'].rows], [self.board])
        self.add(level=self.office, reasons=[self.former])
        self.assertFalse(Access.objects.filter(level=self.office).exists())

    def test_an_unticked_level_with_a_reason_or_date_is_not_dropped_quietly(self):
        self.grant('view_access', 'add_access')
        page = self.add(**{'ends_%d' % self.office.pk: '2031-01-01'})
        self.assertContains(page, 'Tick Office Group to add it')
        self.assertFalse(Access.objects.exists())
        self.assertContains(self.add(**{'take_%d' % self.board.pk: '', 'reasons_%d' % self.board.pk: []}),
                            'Tick a level to add.')
        self.assertContains(self.add(**{'reasons_%d' % self.board.pk: []}), 'Tick at least one reason.')
        page = self.add(status='')
        self.assertContains(page, 'id="id_status_error"')
        self.assertContains(page, 'mb-3 lnl-has-error')

    def test_every_status_add_access_offers_can_reach_active_from_the_pages(self):
        """Requested isn't offered: a row added that way is on no request, so nothing could mark it done or refused."""
        from .forms import AddAccessForm
        self.assertEqual([status for status, _ in AddAccessForm.LEVEL_STATUSES], [Access.TO_REQUEST, Access.ACTIVE])
        self.grant('view_access', 'add_access')
        page = self.add(status=Access.REQUESTED)  # refused: the page comes back and says so
        self.assertContains(page, 'Select a valid choice.')
        self.assertFalse(Access.objects.exists())
        self.add(status=Access.TO_REQUEST)
        access = Access.objects.get()
        self.assertIn(access, bulk.waiting())  # so the next request takes it, and marking that done makes it active
        self.assertTrue(removal.removable(access))

    def test_changing_keeps_the_person_level_and_status(self):
        access = Access.objects.create(person=self.person, level=self.office, ends=TODAY, status=Access.TO_REQUEST)
        access.reasons.add(self.former)
        self.grant('view_access', 'change_access')
        other = UserFactory.create(is_superuser=False)
        self.client.post(reverse('access:edit', args=[access.pk]), {
            'person': other.pk, 'level': self.board.pk, 'reasons': [self.former.pk], 'ends': '2031-01-01',
            'status': Access.ACTIVE, 'note': 'In'})
        access.refresh_from_db()
        self.assertEqual((access.person, access.level, access.ends, access.status, access.note),
                         (self.person, self.office, datetime.date(2031, 1, 1), Access.TO_REQUEST, 'In'))

    def _active(self, **fields):
        access = Access.objects.create(person=self.person, level=self.office, status=Access.ACTIVE,
                                       ends=datetime.date(2030, 5, 31), **fields)
        access.reasons.add(self.former)
        self.grant('view_access', 'change_access')
        return access

    def _change(self, access, **data):
        self.client.post(reverse('access:edit', args=[access.pk]),
                         dict({'reasons': [self.former.pk], 'ends': '2030-05-31', 'note': ''}, **data))
        access.refresh_from_db()
        return access

    def test_a_new_end_date_goes_to_wpi_unless_it_is_already_there(self):
        access = self._active()
        self.assertEqual(self._change(access, wpi='send', note='Same date').status, Access.ACTIVE)
        self.assertEqual(self._change(access, wpi='record', ends='2031-05-31').status, Access.ACTIVE)
        self.assertEqual(self._change(access, wpi='send', ends='2032-05-31').status, Access.TO_REQUEST)
        self.assertNotIn('wpi', self.client.get(reverse('access:edit', args=[access.pk])).context['form'].fields)

    def test_the_end_date_cannot_change_while_a_request_waits_for_wpi(self):
        access = Access.objects.create(person=self.person, level=self.office, ends=datetime.date(2030, 5, 31),
                                       status=Access.REQUESTED)
        access.reasons.add(self.former)
        self.grant('view_access', 'change_access')
        self.assertContains(self.client.post(reverse('access:edit', args=[access.pk]), {
            'reasons': [self.former.pk], 'ends': '2033-01-01', 'note': ''}), 'Mark that request first')
        self.assertEqual(self._change(access, ends='2033-01-01').ends, datetime.date(2030, 5, 31))
        self.assertEqual(self._change(access, note='Only a note').note, 'Only a note')

    def test_wpi_keeps_its_own_end_date_until_it_agrees(self):
        access = self._active()
        self.assertEqual((access.in_wpi, access.wpi_ends), (True, datetime.date(2030, 5, 31)))
        self._change(access, wpi='record', ends='2030-06-30')
        self.assertEqual(access.wpi_ends, datetime.date(2030, 6, 30))
        self._change(access, wpi='send', ends='2031-05-31')
        self.assertEqual((access.status, access.ends, access.wpi_ends, access.new_date_waiting),
                         (Access.TO_REQUEST, datetime.date(2031, 5, 31), datetime.date(2030, 6, 30), True))
        self.assertContains(self.client.get(reverse('access:list')), 'In WPI&rsquo;s system until')
        line = bulk.make([access], self.user).lines.get()
        bulk.settle(line, RequestLine.REFUSED, 'Needs the advisor', again=False)
        access.refresh_from_db()
        self.assertEqual((access.status, access.ends, access.wpi_ends), (Access.ACTIVE, datetime.date(2030, 6, 30),
                                                                          datetime.date(2030, 6, 30)))
        self.assertIn('WPI refused a new end date of 2031-05-31: Needs the advisor', access.note)
        self._change(access, wpi='send', ends='2031-05-31')
        bulk.settle(bulk.make([access], self.user).lines.get(), RequestLine.DONE)
        access.refresh_from_db()
        self.assertEqual((access.status, access.wpi_ends), (Access.ACTIVE, datetime.date(2031, 5, 31)))

    def test_removing_while_a_new_date_waits_asks_wpi_and_keep_goes_back_to_its_date(self):
        access = self._active()
        self._change(access, wpi='send', ends='2031-05-31')
        self.client.post(reverse('access:remove', args=[access.pk]), {'why': 'Left the board'})
        access.refresh_from_db()
        self.assertEqual(access.status, Access.TO_REMOVE)
        self.client.post(reverse('access:keep', args=[access.pk]))
        access.refresh_from_db()
        self.assertEqual((access.status, access.ends), (Access.ACTIVE, datetime.date(2030, 5, 31)))

    def test_removing_queues_it_for_wpi_until_kept(self):
        access = self._active(note='Exec')
        self.assertContains(self.client.post(reverse('access:remove', args=[access.pk]), {'why': ''}), 'required')
        self.client.post(reverse('access:remove', args=[access.pk]), {'why': 'Left the board'})
        access.refresh_from_db()
        self.assertEqual((access.status, access.note), (Access.TO_REMOVE, 'Exec\nRemoved early: Left the board'))
        self.client.post(reverse('access:keep', args=[access.pk]))
        access.refresh_from_db()
        self.assertEqual(access.status, Access.ACTIVE)

    def test_removing_access_never_sent_drops_it_and_ended_access_cannot_be(self):
        waiting = self._active()
        Access.objects.filter(pk=waiting.pk).update(status=Access.TO_REQUEST, in_wpi=False, wpi_ends=None)
        self.client.post(reverse('access:remove', args=[waiting.pk]), {'why': 'Asked by mistake'})
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, Access.REMOVED)
        Access.objects.filter(pk=waiting.pk).update(status=Access.ACTIVE, ends=datetime.date(2020, 1, 1), in_wpi=True,
                                                    wpi_ends=datetime.date(2020, 1, 1))
        self.client.post(reverse('access:remove', args=[waiting.pk]), {'why': 'Too late'})
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, Access.ACTIVE)

    def test_ending_soon_and_ended(self):
        soon = timezone.localdate() + datetime.timedelta(days=10)
        past = timezone.localdate() - datetime.timedelta(days=1)
        Access.objects.create(person=self.person, level=self.office, ends=soon, status=Access.ACTIVE)
        Access.objects.create(person=UserFactory.create(is_superuser=False, first_name='Lee', last_name='Later'),
                              level=self.office, ends=soon + datetime.timedelta(days=200), status=Access.ACTIVE)
        ended = Access.objects.create(person=UserFactory.create(is_superuser=False), level=self.board, ends=past,
                                      status=Access.ACTIVE)
        ended.person.first_name, ended.person.last_name = 'Ed', 'Ended'
        ended.person.save()
        self.assertTrue(ended.ended)
        self.grant('view_access')
        page = self.client.get(reverse('access:list') + '?show=soon')
        self.assertContains(page, 'Pat Example')
        self.assertNotContains(page, 'Lee Later')
        self.assertNotContains(page, 'Ed Ended')
        self.assertNotContains(self.client.get(reverse('access:list')), 'Ed Ended')
        self.assertContains(self.client.get(reverse('access:list') + '?show=ended'), 'Ed Ended')

    def test_removed_early_is_ended_too(self):
        Access.objects.create(person=self.person, level=self.office, ends=timezone.localdate() + datetime.timedelta(
            days=300), status=Access.REMOVED)
        self.grant('view_access')
        self.assertNotContains(self.client.get(reverse('access:list')), 'Pat Example')
        page = self.client.get(reverse('access:list') + '?show=ended')
        self.assertContains(page, 'Pat Example')
        self.assertContains(page, '>Removed<')
        Access.objects.update(status=Access.ACTIVE, ends=None)  # an advisor's, which never ends
        self.assertNotContains(self.client.get(reverse('access:list') + '?show=ended'), 'Pat Example')
        self.assertContains(self.client.get(reverse('access:list')), 'Pat Example')

    def test_the_menu_marks_the_view_shown(self):
        self.grant('view_access', 'change_access')  # one view alone is not drawn
        for show, label in (('', 'Current'), ('soon', 'Ending soon'), ('ended', 'Ended')):
            page = self.client.get(reverse('access:list') + '?show=' + show).content.decode()
            menu = [line for line in page.splitlines() if 'aria-current="page"' in line and 'nav-link' in line]
            self.assertTrue(any('Card access' in line for line in menu), show)
            switch = [line for line in page.splitlines() if 'aria-current="true"' in line and 'btn-outline' in line]
            self.assertTrue(any('>%s<' % label in line for line in switch), show)

    def test_officers_get_the_permissions(self):
        """Migration 0002 lets officers manage access, not levels or reasons. It names the removed reader permissions
        too, which open nothing."""
        officer, _ = Group.objects.get_or_create(name='Officer')
        from importlib import import_module
        from django.apps import apps
        import_module('access.migrations.0002_officers_access_permissions').grant_to_officers(apps, None)
        held = set(officer.permissions.filter(content_type__app_label='access').values_list('codename', flat=True))
        self.assertEqual(held, {'view_access', 'add_access', 'change_access', 'view_reader', 'change_reader'})


class BulkRequestTests(ViewTestCase):
    """Making the SAO's request file from what is waiting, and settling it line by line."""

    def setUp(self):
        super().setUp()
        self.office = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')
        self.board = AccessLevel.objects.create(name='Student Org - Example - Board', short_name='Exec')
        self.pat = UserFactory.create(is_superuser=False, first_name='Pat', last_name='Example', student_id=12345678)
        self.sam = UserFactory.create(is_superuser=False, first_name='Sam', last_name='Sample', student_id=987654321)
        self.add = Access.objects.create(person=self.pat, level=self.board, ends=datetime.date(2031, 2, 28))
        self.remove = Access.objects.create(person=self.sam, level=self.office, ends=datetime.date(2032, 5, 31),
                                            status=Access.TO_REMOVE)
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='access',
                                                                  codename__in=('view_access', 'change_access')))

    def send(self, *rows):
        return self.client.post(reverse('access:requests'), {'rows': [row.pk for row in rows]})

    def test_the_pages_need_change_access(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='change_access',
                                                                 content_type__app_label='access'))
        self.assertOk(self.client.get(reverse('access:requests')), 403)
        self.assertOk(self.send(self.add), 403)
        self.assertEqual(AccessRequest.objects.count(), 0)

    def test_a_request_is_named_for_the_day_here(self):
        # 8:30 PM on Dec 3 is already Dec 4 in UTC, which is what is stored
        made = AccessRequest(made_on=datetime.datetime(2026, 12, 4, 1, 30, tzinfo=datetime.timezone.utc))
        self.assertEqual((str(made), made.download_name),
                         ('Request of 2026-12-03', 'LNL card access request 2026-12-03.xlsx'))

    def test_making_a_request_writes_the_saos_form(self):
        response = self.send(self.add, self.remove)
        made = AccessRequest.objects.get()
        self.assertRedirects(response, made.get_absolute_url())
        self.add.refresh_from_db()
        self.remove.refresh_from_db()
        self.assertEqual((self.add.status, self.remove.status), (Access.REQUESTED, Access.REMOVAL_REQUESTED))
        download = self.client.get(reverse('access:request-file', args=[made.pk]))
        self.assertIn('LNL card access request', download['Content-Disposition'])
        sheet = openpyxl.load_workbook(io.BytesIO(b''.join(download.streaming_content))).active
        rows = list(sheet.iter_rows(values_only=True))
        self.assertEqual(rows[1], bulk.HEADERS)
        pat = next(row for row in rows if row[1] == 'Pat')
        self.assertEqual((pat[0], pat[2], pat[3].date(), pat[4], pat[5], pat[7], pat[13]),
                         (12345678, 'Example', datetime.date(2031, 2, 28), None, self.board.name, None, None))
        pat_row = rows.index(pat) + 1
        self.assertEqual([sheet.cell(row=pat_row, column=n).number_format for n in (1, 4)], ['000000000', 'mm-dd-yy'])
        self.assertTrue(sheet['A2'].font.b and sheet['G2'].font.i and sheet['A2'].fill.fill_type == 'solid')
        self.assertEqual((sheet.column_dimensions['G'].width, sheet.row_dimensions[2].height), (3.86, 45))
        self.assertEqual([str(part) for part in bulk.red_stars('Building *')], ['Building ', '*'])
        self.assertEqual(bulk.red_stars('Building *')[1].font.color.rgb, 'FFFF0000')
        sam_row = next(n for n, row in enumerate(rows, 1) if row[1] == 'Sam')
        self.assertEqual(sheet.cell(row=sam_row, column=14).value, bulk.REMOVE)
        self.assertEqual(sheet.cell(row=sam_row, column=4).value.date(), timezone.localdate())  # ends the day it's made
        self.assertEqual(sheet.cell(row=sam_row, column=14).font.color.rgb, 'FFFF0000')

    def test_a_new_requests_history_holds_its_lines(self):
        self.send(self.add, self.remove)
        first = Version.objects.get_for_object(AccessRequest.objects.get()).get().revision
        lines = first.version_set.filter(content_type__model='requestline')
        self.assertEqual({int(version.object_id) for version in lines},
                         set(RequestLine.objects.values_list('pk', flat=True)))
        self.assertEqual(len(lines), 2)

    def test_a_name_is_written_as_text_never_a_formula(self):
        self.pat.first_name = '=1+1'
        self.pat.save()
        self.send(self.add)
        sheet = openpyxl.load_workbook(io.BytesIO(AccessRequest.objects.get().file.read())).active
        self.assertEqual((sheet['B3'].value, sheet['B3'].data_type), ('=1+1', 's'))

    def test_only_ticked_rows_with_a_wpi_id_still_waiting_go(self):
        nobody = Access.objects.create(person=UserFactory.create(is_superuser=False), level=self.office,
                                       ends=TODAY)
        self.send(self.add, nobody)
        made = AccessRequest.objects.get()
        self.assertEqual([line.access for line in made.lines.all()], [self.add])
        nobody.refresh_from_db()
        self.remove.refresh_from_db()
        self.assertEqual((nobody.status, self.remove.status), (Access.TO_REQUEST, Access.TO_REMOVE))
        self.assertIsNone(bulk.make([self.add], self.user))  # already sent
        self.assertContains(self.send(nobody), 'Tick at least one', status_code=200)

    def settle(self, made, **outcomes):
        data = {}
        for line in made.lines.all():
            outcome, note = outcomes.get(line.access.person.first_name, ('waiting', ''))
            data.update({'outcome-%d' % line.pk: outcome, 'note-%d' % line.pk: note})
        return self.client.post(made.get_absolute_url(), data)

    def test_done_makes_it_active_or_removed(self):
        self.send(self.add, self.remove)
        made = AccessRequest.objects.get()
        self.settle(made, Pat=('done', ''), Sam=('done', ''))
        self.add.refresh_from_db()
        self.remove.refresh_from_db()
        self.assertEqual((self.add.status, self.remove.status), (Access.ACTIVE, Access.REMOVED))
        self.assertFalse(made.lines.filter(outcome=RequestLine.WAITING).exists())

    def test_refused_goes_back_with_why_and_needs_it(self):
        self.send(self.add, self.remove)
        made = AccessRequest.objects.get()
        page = self.client.get(self.settle(made, Pat=('refused', ''))['Location'])
        self.assertContains(page, 'Say why WPI refused it')
        self.add.refresh_from_db()
        self.assertEqual(self.add.status, Access.REQUESTED)
        self.settle(made, Pat=('refused', 'No student record'))
        self.add.refresh_from_db()
        self.assertEqual((self.add.status, self.add.note), (Access.TO_REQUEST, 'WPI refused it: No student record'))
        self.remove.refresh_from_db()
        self.assertEqual(self.remove.status, Access.REMOVAL_REQUESTED)  # still waiting

    def test_refused_and_dropped_goes_back_to_what_wpi_has(self):
        Access.objects.filter(pk=self.remove.pk).update(in_wpi=True, wpi_ends=self.remove.ends)
        self.send(self.add, self.remove)
        self.settle(AccessRequest.objects.get(), Pat=('drop', 'Duplicate'), Sam=('drop', 'Still on the board'))
        self.add.refresh_from_db()
        self.remove.refresh_from_db()
        self.assertEqual((self.add.status, self.add.note), (Access.REMOVED, 'WPI refused it: Duplicate; dropped'))
        self.assertEqual((self.remove.status, self.remove.ends, self.remove.note),
                         (Access.ACTIVE, datetime.date(2032, 5, 31),
                          'WPI refused to remove it: Still on the board; dropped'))
        self.assertTrue(AccessRequest.objects.get().lines.filter(outcome=RequestLine.REFUSED).count() == 2)

    def test_access_changed_by_hand_since_is_left_alone(self):
        self.send(self.add)
        Access.objects.filter(pk=self.add.pk).update(status=Access.ACTIVE)
        page = self.client.get(self.settle(AccessRequest.objects.get(), Pat=('refused', 'Duplicate'))['Location'])
        self.assertContains(page, 'changed by hand')
        self.add.refresh_from_db()
        self.assertEqual(self.add.status, Access.ACTIVE)


def local(*parts):
    from django.utils import timezone
    return timezone.make_aware(datetime.datetime(*parts))


class TempIDTests(ViewTestCase):
    """Asking for a temp ID, approving or declining it, and putting it in, which makes or extends access."""

    def setUp(self):
        super().setUp()
        from accounts.models import Officer
        from events.models import EventOccurrence
        self.loaner = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        self.temp = reason('Temp ID', AccessReason.TYPED)
        self.president = UserFactory.create(is_superuser=False, first_name='Pres', email='pres@example.com')
        self.advisor = UserFactory.create(is_superuser=False, first_name='Adv', email='adv@example.com')
        settings = TempIDSettings.load()
        settings.level, settings.reason = self.loaner, self.temp
        settings.save()
        settings.told_of_requests.add(Officer.objects.create(title='President', user=self.president))
        settings.told_to_put_in.add(Officer.objects.create(title='Advisor', user=self.advisor))
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.show = Event2019Factory.create(event_name='Spring Show', datetime_start=local(2030, 4, 10, 19),
                                            datetime_end=local(2030, 4, 10, 22))
        EventOccurrence.objects.create(event=self.show, name='Second night', start=local(2030, 4, 12, 19),
                                       end=local(2030, 4, 12, 22))
        LeadFactory.create(event=self.show, crew_chief=self.user)

    def ask(self, **values):
        data = {'events': [self.show.pk], 'starts': '', 'ends': '', 'why': ''}
        data.update(values)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('access:temp-id-new'), data)

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='access',
                                                                  codename__in=codenames))

    def test_dates_are_suggested_from_the_occurrences(self):
        self.ask()
        made = TempIDRequest.objects.get()
        self.assertEqual((made.person, made.starts, made.ends),
                         (self.user, datetime.date(2030, 4, 3), datetime.date(2030, 4, 14)))
        self.assertEqual([event.pk for event in made.events.all()], [self.show.pk])

    def test_the_days_around_the_events_are_set_and_fill_the_form(self):
        TempIDSettings.objects.update(days_before=3, days_after=1)
        page = self.client.get(reverse('access:temp-id-new'), {'event': self.show.pk})
        form = page.context['form']
        self.assertEqual((form.initial['starts'], form.initial['ends']),
                         (datetime.date(2030, 4, 7), datetime.date(2030, 4, 13)))
        self.assertContains(page, 'data-temp-id-starts="2030-04-07"')
        self.assertContains(page, 'data-temp-id-ends="2030-04-13"')
        self.assertContains(page, 'js/temp-id-dates.js')
        self.assertNotIn('starts', self.client.get(reverse('access:temp-id-new')).context['form'].initial)
        self.user.user_permissions.add(Permission.objects.get(codename='approve_tempidrequest'))
        self.assertOk(self.client.get(reverse('access:temp-id-new'), {'event': '²', 'person': '²'}))

    def test_a_called_off_event_is_not_offered(self):
        self.assertContains(self.client.get(reverse('access:temp-id-new')), 'Spring Show')
        BaseEvent.objects.update(state=State.CANCELLED)
        page = self.client.get(reverse('access:temp-id-new'))
        self.assertNotContains(page, 'Spring Show')
        self.assertContains(page, 'No events coming up as crew chief.')
        self.assertContains(page, 'js/temp-id-dates.js')  # it still opens the form for whoever is picked

    def test_any_dates_may_be_given(self):
        self.ask(events=[], starts='2030-01-01', ends='2030-12-31')
        self.assertEqual(TempIDRequest.objects.get().ends, datetime.date(2030, 12, 31))
        self.assertContains(self.ask(events=[]), 'Give the dates')
        self.assertContains(self.ask(starts='2030-05-01', ends='2030-04-01'), 'before the start')

    def test_only_active_members_and_officers_ask(self):
        self.user.groups.clear()
        self.assertOk(self.ask(), 403)
        self.assertOk(self.client.get(reverse('access:temp-ids')), 403)

    def test_the_approvers_positions_are_told(self):
        self.ask(why='Load in')
        self.assertEqual([m.to for m in mail.outbox], [['pres@example.com']])
        self.assertIn('Load in', mail.outbox[0].body)

    def test_someone_who_wants_no_crew_notices_is_still_emailed(self):
        UserPreferences.objects.update_or_create(user=self.president, defaults={'cc_add_subscriptions': []})
        self.ask()
        self.assertEqual([m.to for m in mail.outbox], [['pres@example.com']])

    def test_approve_tells_whoever_puts_it_in_and_the_person(self):
        self.ask()
        made = TempIDRequest.objects.get()
        self.assertOk(self.client.post(reverse('access:temp-id-step', args=[made.pk, 'approve'])), 403)
        self.grant('approve_tempidrequest')
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('access:temp-id-step', args=[made.pk, 'approve']))
        made.refresh_from_db()
        self.assertEqual((made.status, made.decided_by), (TempIDRequest.APPROVED, self.user))
        self.assertEqual(sorted(address for m in mail.outbox for address in m.to), ['abc@foo.com', 'adv@example.com'])

    def test_decline_needs_why_and_tells_the_person(self):
        self.ask()
        made = TempIDRequest.objects.get()
        self.grant('approve_tempidrequest')
        mail.outbox.clear()
        self.client.post(reverse('access:temp-id-decline', args=[made.pk]), {'because': ''})
        made.refresh_from_db()
        self.assertEqual(made.status, TempIDRequest.ASKED)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('access:temp-id-decline', args=[made.pk]), {'because': 'Office Group is enough'})
        made.refresh_from_db()
        self.assertEqual((made.status, made.declined_because), (TempIDRequest.DECLINED, 'Office Group is enough'))
        self.assertIn('Office Group is enough', mail.outbox[0].body)

    def approved(self, **values):
        made = TempIDRequest.objects.create(person=self.user, asked_by=self.user, starts=datetime.date(2030, 4, 3),
                                            ends=datetime.date(2030, 4, 14), status=TempIDRequest.APPROVED, **values)
        self.grant('put_in_tempidrequest')
        return made

    def put_in(self, made):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('access:temp-id-step', args=[made.pk, 'put-in']))
        made.refresh_from_db()
        return made

    def test_put_in_new_makes_the_access(self):
        made = self.approved()
        self.assertEqual(tempids.what_it_does(made, self.loaner), ('new', None))
        made = self.put_in(made)
        access = Access.objects.get(person=self.user, level=self.loaner)
        self.assertEqual((made.status, made.access, access.status, access.ends, list(access.reasons.all())),
                         (TempIDRequest.DONE, access, Access.ACTIVE, datetime.date(2030, 4, 14), [self.temp]))

    def test_put_in_extends_held_access_and_never_shortens_it(self):
        held = Access.objects.create(person=self.user, level=self.loaner, status=Access.ACTIVE,
                                     ends=timezone.localdate() + datetime.timedelta(days=3))
        made = self.approved()
        made.ends = timezone.localdate() + datetime.timedelta(days=30)
        made.save()
        self.assertEqual(tempids.what_it_does(made, self.loaner), ('extend', held.ends))
        self.put_in(made)
        held.refresh_from_db()
        self.assertEqual(held.ends, made.ends)
        shorter = self.approved()
        shorter.ends = timezone.localdate() + datetime.timedelta(days=5)
        shorter.save()
        self.assertEqual(tempids.what_it_does(shorter, self.loaner)[0], 'covered')
        self.put_in(shorter)
        held.refresh_from_db()
        self.assertEqual(held.ends, made.ends)

    def test_the_message_after_put_in_says_until_when(self):
        self.put_in(self.approved())
        self.assertContains(self.client.get(reverse('access:temp-ids')), 'until Sun, Apr 14, 2030.')
        Access.objects.update(ends=None)
        self.put_in(self.approved())
        self.assertContains(self.client.get(reverse('access:temp-ids')), '%s for good.' % self.loaner)

    def test_put_in_after_it_ended_starts_again(self):
        ended = Access.objects.create(person=self.user, level=self.loaner, status=Access.REMOVED,
                                      ends=datetime.date(2020, 1, 1))
        self.put_in(self.approved())
        ended.refresh_from_db()
        self.assertEqual((ended.status, ended.ends), (Access.ACTIVE, datetime.date(2030, 4, 14)))

    def test_steps_only_from_the_status_they_follow(self):
        made = self.approved()
        self.grant('approve_tempidrequest')
        self.assertRedirects(self.client.post(reverse('access:temp-id-step', args=[made.pk, 'approve'])),
                             made.get_absolute_url())
        made.refresh_from_db()
        self.assertEqual((made.status, made.decided_by), (TempIDRequest.APPROVED, None))
        made.status = TempIDRequest.ASKED
        made.save()
        self.assertRedirects(self.client.post(reverse('access:temp-id-step', args=[made.pk, 'put-in'])),
                             made.get_absolute_url())
        made.refresh_from_db()
        self.assertEqual(made.status, TempIDRequest.ASKED)
        self.client.post(reverse('access:temp-id-step', args=[made.pk, 'withdraw']))
        made.refresh_from_db()
        self.assertEqual(made.status, TempIDRequest.WITHDRAWN)

    def test_someone_elses_request_is_private(self):
        other = UserFactory.create(is_superuser=False)
        made = TempIDRequest.objects.create(person=other, asked_by=other, starts=TODAY, ends=TODAY)
        self.assertOk(self.client.get(made.get_absolute_url()), 403)
        self.assertNotContains(self.client.get(reverse('access:temp-ids')), str(other))
        self.grant('approve_tempidrequest')
        self.assertOk(self.client.get(made.get_absolute_url()))
        self.assertContains(self.client.get(reverse('access:temp-ids')), 'Waiting for approval')

    def test_approvers_may_ask_for_someone_else(self):
        other = UserFactory.create(is_superuser=False)
        self.ask(person=other.pk)
        self.assertEqual(TempIDRequest.objects.get().person, self.user)  # the field isn't theirs
        TempIDRequest.objects.all().delete()
        self.grant('approve_tempidrequest')
        self.ask(person=other.pk, events=[], starts='2030-01-01', ends='2030-01-02')
        self.assertFalse(TempIDRequest.objects.exists())  # someone in no group can't have one
        Group.objects.get_or_create(name='Active')[0].user_set.add(other)
        self.ask(person=other.pk, events=[], starts='2030-01-01', ends='2030-01-02')
        made = TempIDRequest.objects.get()
        self.assertEqual((made.person, made.asked_by), (other, self.user))

    def test_officers_get_the_temp_id_permissions(self):
        officer, _ = Group.objects.get_or_create(name='Officer')
        from importlib import import_module
        from django.apps import apps
        import_module('access.migrations.0005_officers_temp_id_permissions').grant_to_officers(apps, None)
        self.assertEqual(set(officer.permissions.filter(content_type__model='tempidrequest').values_list(
            'codename', flat=True)), {'approve_tempidrequest', 'put_in_tempidrequest'})


class ReminderTests(ViewTestCase):
    """A new crew chief of a coming event who isn't covered is told to ask for a temp ID; exec see the rest."""

    def setUp(self):
        super().setUp()
        self.loaner = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        self.board = AccessLevel.objects.create(name='Student Org - Example - Board', short_name='Exec Board')
        self.office = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')
        settings = TempIDSettings.load()
        settings.level, settings.office = self.loaner, self.office
        settings.save()
        settings.covering.add(self.board)
        self.chief = UserFactory.create(is_superuser=False, first_name='Cam', last_name='Chief',
                                        email='cam@example.com')
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.chief)
        day = timezone.localdate() + datetime.timedelta(days=10)
        start = timezone.make_aware(datetime.datetime(day.year, day.month, day.day, 12))  # one day, whenever it runs
        self.show = Event2019Factory.create(event_name='Spring Show', datetime_start=start,
                                            datetime_end=start + datetime.timedelta(hours=3))
        self.day = timezone.localtime(start).date()

    def make_chief(self, who=None):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            LeadFactory.create(event=self.show, crew_chief=who or self.chief)
        return [m for m in mail.outbox if m.subject.startswith('Ask for a temp ID')]

    def test_an_uncovered_chief_is_reminded_with_the_form_filled_in(self):
        sent = self.make_chief()
        self.assertEqual([m.to for m in sent], [['cam@example.com']])
        self.assertIn(reminders.ask_url(self.show), sent[0].body)
        self.assertNotIn('Office Group', sent[0].body)

    def test_the_office_level_is_mentioned(self):
        Access.objects.create(person=self.chief, level=self.office, status=Access.ACTIVE)
        self.assertIn('Office Group', self.make_chief()[0].body)

    def test_an_extension_is_said(self):
        Access.objects.create(person=self.chief, level=self.loaner, status=Access.ACTIVE,
                              ends=timezone.localdate() + datetime.timedelta(days=2))
        self.assertIn('extend', self.make_chief()[0].body)

    def test_a_temp_id_whose_access_was_taken_away_early_covers_nothing(self):
        access = Access.objects.create(person=self.chief, level=self.loaner, status=Access.ACTIVE,
                                       ends=self.day + datetime.timedelta(1))
        TempIDRequest.objects.create(person=self.chief, asked_by=self.chief, starts=self.day - datetime.timedelta(1),
                                     ends=self.day + datetime.timedelta(1), status=TempIDRequest.DONE, access=access)
        settings, days = TempIDSettings.load(), (self.day, self.day)
        self.assertTrue(reminders.covered(self.chief, days, settings))
        removal.remove(access, 'Left the crew')
        self.assertFalse(reminders.covered(self.chief, days, settings))
        self.assertEqual([m.to for m in self.make_chief()], [['cam@example.com']])
        self.assertEqual([position.person for position, _ in reminders.uncovered()], [self.chief])
        # A physical temp ID has no access row, so handing one over still covers
        TempIDRequest.objects.create(person=self.chief, asked_by=self.chief, starts=self.day, ends=self.day,
                                     status=TempIDRequest.DONE, physical=True)
        self.assertTrue(reminders.covered(self.chief, days, settings))

    def test_covered_chiefs_are_not_reminded(self):
        board = Access.objects.create(person=self.chief, level=self.board, status=Access.REQUESTED, ends=None)
        self.assertEqual(self.make_chief(), [])
        board.delete()
        self.show.positions.all().delete()
        TempIDRequest.objects.create(person=self.chief, asked_by=self.chief, starts=self.day - datetime.timedelta(1),
                                     ends=self.day + datetime.timedelta(1))
        self.assertEqual(self.make_chief(), [])

    def test_access_ending_before_the_event_doesnt_cover(self):
        Access.objects.create(person=self.chief, level=self.board, status=Access.ACTIVE,
                              ends=self.day - datetime.timedelta(days=1))
        self.assertEqual(len(self.make_chief()), 1)

    def test_not_until_temp_ids_are_set_up_nor_for_who_cant_ask(self):
        TempIDSettings.objects.update(level=None)
        self.assertEqual(self.make_chief(), [])
        self.show.positions.all().delete()
        TempIDSettings.objects.update(level=self.loaner)
        self.assertEqual(self.make_chief(UserFactory.create(is_superuser=False)), [])  # not Active

    def test_exec_see_uncovered_chiefs_with_the_office_level(self):
        self.make_chief()
        Access.objects.create(person=self.chief, level=self.office, status=Access.ACTIVE)
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        page = self.client.get(reverse('access:temp-ids'))
        self.assertNotContains(page, 'Crew chiefs with no temp ID')
        self.user.user_permissions.add(Permission.objects.get(codename='approve_tempidrequest'))
        page = self.client.get(reverse('access:temp-ids'))
        self.assertContains(page, 'Cam Chief')
        self.assertContains(page, 'Has it')
        self.assertContains(page, reminders.ask_url(self.show, self.chief).replace('&', '&amp;'))
        TempIDRequest.objects.create(person=self.chief, asked_by=self.user, starts=self.day, ends=self.day)
        self.assertEqual(self.client.get(reverse('access:temp-ids')).context['no_cover'], [])

    def test_the_settings_come_with_their_levels_and_reason(self):
        temp = reason('Temp ID', AccessReason.TYPED)
        TempIDSettings.objects.update(reason=temp)
        with self.assertNumQueries(1):
            settings = TempIDSettings.load()
            self.assertEqual((settings.level, settings.reason, settings.office), (self.loaner, temp, self.office))

    def test_more_chiefs_and_requests_ask_the_database_no_more(self):
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('approve_tempidrequest', 'put_in_tempidrequest')))

        def add(n):
            for number in range(n):
                chief = UserFactory.create(is_superuser=False)
                show = Event2019Factory.create(datetime_start=self.show.datetime_start,
                                               datetime_end=self.show.datetime_end)
                LeadFactory.create(event=show, crew_chief=chief)
                if number % 2:  # some hold the office level, some have a temp ID waiting to be put in for other days
                    Access.objects.create(person=chief, level=self.office, status=Access.ACTIVE)
                TempIDRequest.objects.create(person=chief, asked_by=chief, status=TempIDRequest.APPROVED,
                                             starts=self.day + datetime.timedelta(20),
                                             ends=self.day + datetime.timedelta(21))
        self.assertQueriesHold(reverse('access:temp-ids'), add)
        page = self.client.get(reverse('access:temp-ids'))
        self.assertEqual([office for _, office, _ in page.context['no_cover']], [False, True, False, True, False])
        self.assertEqual(len(page.context['to_put_in']), 5)

    def test_asking_for_them_offers_their_event(self):
        self.make_chief()
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='approve_tempidrequest'))
        page = self.client.get(reminders.ask_url(self.show, self.chief))
        self.assertContains(page, 'Spring Show')
        self.assertTrue(page.context['form'].initial['events'] == [str(self.show.pk)])


class TempCardTests(ViewTestCase):
    """Physical temp IDs: asked for (always, for alumni), handed over by the approver, marked returned, lost or found,
    and their holders reminded."""

    def setUp(self):
        super().setUp()
        self.loaner = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        TempIDSettings.objects.update_or_create(pk=1, defaults={'level': self.loaner, 'card_reminder_days': 3})
        self.card = TempCard.objects.create(label='Card 1')
        self.alum = UserFactory.create(is_superuser=False, email='alum@example.com')
        Group.objects.get_or_create(name='Alumni')[0].user_set.add(self.alum)
        self.user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='access', codename__in=('approve_tempidrequest', 'put_in_tempidrequest',
                                                             'view_tempcard', 'add_tempcard', 'change_tempcard')))

    def approved(self, **values):
        values = {'person': self.alum, 'asked_by': self.alum, 'starts': datetime.date(2030, 4, 3),
                  'ends': datetime.date(2030, 4, 14), 'status': TempIDRequest.APPROVED, 'physical': True, **values}
        return TempIDRequest.objects.create(**values)

    def test_alumni_may_ask_and_always_get_a_card(self):
        self.client.force_login(self.alum)
        self.client.post(reverse('access:temp-id-new'), {'starts': '2030-01-01', 'ends': '2030-01-02', 'why': ''})
        self.assertTrue(TempIDRequest.objects.get().physical)

    def test_approving_a_card_goes_to_the_approver_not_whoever_puts_in(self):
        made = self.approved(status=TempIDRequest.ASKED)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('access:temp-id-step', args=[made.pk, 'approve']))
        self.assertEqual([m.to for m in mail.outbox], [['alum@example.com']])
        page = self.client.get(reverse('access:temp-ids'))
        self.assertEqual(list(page.context['to_hand_over']), [made])
        self.assertEqual(page.context['to_put_in'], [])
        self.assertOk(self.client.post(reverse('access:temp-id-step', args=[made.pk, 'put-in'])), 403)

    def test_handing_over_finishes_it_and_logs_the_card(self):
        made = self.approved()
        self.assertContains(self.client.get(made.get_absolute_url()), 'Hand over a physical temp ID')
        self.client.post(reverse('access:temp-id-hand-over', args=[made.pk]), {'card': self.card.pk})
        made.refresh_from_db()
        self.card.refresh_from_db()
        self.assertEqual((made.status, made.card, made.stage), (TempIDRequest.DONE, self.card, 'Card handed over'))
        self.assertEqual((self.card.state, self.card.holder, self.card.loan), (TempCard.OUT, self.alum, made))
        self.assertEqual(self.card.log.get().holder, self.alum)
        self.assertFalse(Access.objects.exists())
        other = self.approved()
        self.assertContains(self.client.post(reverse('access:temp-id-hand-over', args=[other.pk]),
                                              {'card': self.card.pk}), 'Select a valid choice')

    def test_returned_lost_and_found(self):
        tempids.hand_over(self.approved(), self.card, self.user)

        def change(what):
            return self.client.post(reverse('access:physical-temp-id-change', args=[self.card.pk, what]), follow=True)
        self.assertContains(change('found'), "can&#x27;t be marked found")
        self.assertContains(change('lost'), 'deactivated')
        self.card.refresh_from_db()
        self.assertEqual((self.card.state, self.card.holder), (TempCard.LOST, None))
        self.assertContains(change('found'), 'turned back on')
        self.card.refresh_from_db()
        self.assertEqual(self.card.state, TempCard.STORED)
        self.assertEqual([entry.state for entry in self.card.log.all()], ['stored', 'lost', 'out'])
        self.assertContains(self.client.get(reverse('access:physical-temp-ids')), 'Card 1')

    def test_more_cards_out_ask_the_database_no_more(self):
        loans = []

        def add(n):
            for _ in range(n):
                card = TempCard.objects.create(label='Card %d' % (TempCard.objects.count() + 1))
                self.approved(status=TempIDRequest.DONE, card=card, put_in_on=local(2020, 4, 1, 12))  # an older loan
                loans.append(self.approved())
                tempids.hand_over(loans[-1], card, self.user)
        self.assertQueriesHold(reverse('access:physical-temp-ids'), add)
        page = self.client.get(reverse('access:physical-temp-ids'))
        self.assertEqual([loan for _, loan in page.context['cards']], [None] + loans)  # Card 1 is stored

    def test_what_is_hard_to_take_back_asks_first(self):
        made = self.approved(asked_by=self.user)
        self.assertContains(self.client.get(made.get_absolute_url()), 'data-confirm="Withdraw this request?"')
        self.assertContains(self.client.get(reverse('access:physical-temp-ids')), 'data-confirm="Mark Card 1 lost?"')

    def test_a_lost_card_with_no_date_says_only_that(self):
        TempCard.objects.filter(pk=self.card.pk).update(state=TempCard.LOST, since=None)
        self.assertNotContains(self.client.get(reverse('access:physical-temp-ids')), 'since')

    def test_only_those_who_act_are_told_temp_ids_are_not_set_up(self):
        TempIDSettings.objects.update(level=None)
        self.assertContains(self.client.get(reverse('access:temp-ids')), 'set up yet')
        self.client.force_login(self.alum)
        self.assertNotContains(self.client.get(reverse('access:temp-ids')), 'set up yet')

    def test_cards_need_the_permission(self):
        self.user.user_permissions.clear()
        self.assertOk(self.client.get(reverse('access:physical-temp-ids')), 403)
        self.assertOk(self.client.post(reverse('access:physical-temp-id-change', args=[self.card.pk, 'lost'])), 403)

    def test_the_card_number_and_wpi_id_are_checked_and_shown_only_to_officers(self):
        with self.assertRaises(ValidationError):
            TempCard(label='Card 2', number='1234').full_clean()
        with self.assertRaises(ValidationError):
            TempCard(label='Card 2', wpi_id='12345678').full_clean()
        self.card.number, self.card.wpi_id = '01234', '098765432'
        self.card.full_clean()
        self.card.save()
        self.assertContains(self.client.get(reverse('access:physical-temp-ids')), 'WPI ID 098765432')
        made = self.approved()
        tempids.hand_over(made, self.card, self.user)
        self.client.force_login(self.alum)
        page = self.client.get(made.get_absolute_url())
        self.assertContains(page, 'Card 1')
        self.assertNotContains(page, '01234')
        self.assertNotContains(page, '098765432')
        self.client.force_login(self.user)
        response = self.client.post(reverse('access:physical-temp-id-change', args=[self.card.pk, 'lost']), follow=True)
        self.assertContains(response, 'card number 01234, WPI ID 098765432')

    def test_holders_are_reminded_after_the_end_and_again(self):
        from unittest import mock
        from access.jobs import remind_physical_temp_ids
        tempids.hand_over(self.approved(), self.card, self.user)
        mail.outbox.clear()

        def run(day):
            with mock.patch('access.jobs.timezone.localdate', return_value=day), \
                    self.captureOnCommitCallbacks(execute=True):
                return remind_physical_temp_ids()
        self.assertEqual(run(datetime.date(2030, 4, 16)), '')
        self.assertEqual(run(datetime.date(2030, 4, 17)), '1 reminder sent.')
        self.assertEqual(run(datetime.date(2030, 4, 18)), '')
        self.assertEqual(run(datetime.date(2030, 4, 20)), '1 reminder sent.')
        self.assertEqual([m.to for m in mail.outbox], [['alum@example.com']] * 2)
        TempIDSettings.objects.update(card_reminder_days=None)
        self.assertEqual(run(datetime.date(2030, 5, 20)), '')

    def test_a_reminder_that_cant_be_sent_goes_the_next_day(self):
        from unittest import mock
        from access.jobs import remind_physical_temp_ids
        from data.jobs import SomeFailed
        tempids.hand_over(self.approved(), self.card, self.user)
        mail.outbox.clear()
        with mock.patch('access.jobs.timezone.localdate', return_value=datetime.date(2030, 4, 17)), \
                mock.patch('events.tell._email', side_effect=OSError), self.assertRaises(SomeFailed):
            remind_physical_temp_ids()
        with mock.patch('access.jobs.timezone.localdate', return_value=datetime.date(2030, 4, 18)):
            self.assertEqual(remind_physical_temp_ids(), '1 reminder sent.')
        self.assertEqual(len(mail.outbox), 1)

    def test_officers_get_the_card_permissions(self):
        officer, _ = Group.objects.get_or_create(name='Officer')
        from importlib import import_module
        from django.apps import apps
        import_module('access.migrations.0008_officers_temp_card_permissions').grant_to_officers(apps, None)
        self.assertEqual(set(officer.permissions.filter(content_type__model='tempcard').values_list(
            'codename', flat=True)), {'view_tempcard', 'add_tempcard', 'change_tempcard'})


class LockboxTests(ViewTestCase):
    """The lockbox: checking rings out, in and handing them off, the box check, who is told, the reminder and who may
    do what."""

    def setUp(self):
        super().setUp()
        self.officer = UserFactory.create(is_superuser=False, email='officer@example.com')
        self.ring = KeyRing.objects.create(label='Ring A', owner=self.officer)
        self.other = KeyRing.objects.create(label='Ring B')
        self.third = KeyRing.objects.create(label='Ring C')
        self.use = Permission.objects.get(codename='use_keyring')
        self.user.user_permissions.add(self.use)

    def move(self, kind, ring=None, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('access:key-move', args=[(ring or self.ring).pk, kind]), data)

    def test_checking_out_logs_the_box_and_tells_the_owner_and_the_president(self):
        self.assertContains(self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out'])),
                            'The President is told of any that')
        self.move('out', in_box=[self.other.pk])
        self.ring.refresh_from_db()
        self.assertEqual((self.ring.holder, self.ring.since), (self.user, timezone.localdate()))
        event = BoxEvent.objects.get()
        self.assertEqual((list(event.in_box.all()), list(event.missing.all())), ([self.other], [self.third]))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['lnl-p@wpi.edu', 'officer@example.com'])
        self.assertOk(self.client.get(reverse('access:keys'), {'ring': '²', 'person': '²'}))
        page = self.client.get(reverse('access:keys'))
        # Out first, then missing, then the rest.
        self.assertEqual([(ring, missing) for ring, missing, _ in page.context['rings']],
                         [(self.ring, False), (self.third, True), (self.other, False)])
        self.assertContains(page, 'Missing')

    def test_more_rings_and_a_longer_log_ask_the_database_no_more(self):
        def more(n):
            for _ in range(n):
                ring = KeyRing.objects.create(label='Ring %d' % KeyRing.objects.count(), owner=self.officer)
                lockbox.move(ring, BoxEvent.OUT, self.user, KeyRing.objects.filter(holder=None).exclude(pk=ring.pk))
        self.assertQueriesHold(reverse('access:keys'), more)

    def test_a_ring_put_back_after_the_page_was_opened_is_not_missing(self):
        KeyRing.objects.filter(pk=self.other.pk).update(holder=self.officer)
        page = self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out']))
        shown = page.context['form']['shown'].value()
        self.assertContains(page, 'name="shown"')
        KeyRing.objects.update(holder=None)
        self.move('out', shown=shown, in_box=[self.third.pk])
        self.assertFalse(BoxEvent.objects.get().missing.exists())
        self.move('in', shown='%s %s' % (self.other.pk, self.third.pk), in_box=[self.third.pk])
        self.assertEqual(list(BoxEvent.objects.first().missing.all()), [self.other])

    def test_with_every_other_ring_out_there_is_nothing_to_tick(self):
        KeyRing.objects.exclude(pk=self.ring.pk).update(holder=self.officer)
        page = self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out']))
        self.assertNotIn('in_box', page.context['form'].fields)
        self.move('out')
        self.assertEqual(KeyRing.objects.get(pk=self.ring.pk).holder, self.user)

    def test_the_form_links_back_to_keys_from_the_row_of_views(self):
        # Someone who sees Card access too, so the Access tab opens Card access, not Keys.
        self.user.user_permissions.add(Permission.objects.get(codename='view_access'))
        page = self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out']))
        self.assertContains(page, '<a class="lnl-page-back" href="%s">&larr; Keys</a>' % reverse('access:keys'),
                            html=True)

    def test_the_owner_is_not_told_when_they_take_it_and_a_full_box_tells_no_one(self):
        self.officer.user_permissions.add(self.use)
        self.client.force_login(self.officer)
        self.move('out', in_box=[self.other.pk, self.third.pk])
        self.assertEqual(mail.outbox, [])

    def test_handing_off_checks_no_box_and_checking_in(self):
        self.move('out', in_box=[self.other.pk])
        outsider = UserFactory.create(is_superuser=False)
        page = self.move('hand-off', to=outsider.pk)
        self.assertContains(page, 'may not take key rings.')
        with self.assertRaises(ValueError):
            lockbox.move(self.ring, BoxEvent.HAND_OFF, self.user, [], to=outsider)
        someone = UserFactory.create(is_superuser=False)
        someone.user_permissions.add(self.use)
        mail.outbox.clear()
        self.assertNotContains(self.client.get(reverse('access:key-move', args=[self.ring.pk, 'hand-off'])),
                               'Rings in the box')
        self.move('hand-off', to=someone.pk)
        self.ring.refresh_from_db()
        self.assertEqual(self.ring.holder, someone)
        self.assertEqual([m.to for m in mail.outbox], [['officer@example.com']])
        self.assertFalse(BoxEvent.objects.first().missing.exists())
        self.assertEqual(lockbox.flagged(), {self.third})
        mail.outbox.clear()
        self.move('in', in_box=[self.other.pk, self.third.pk])
        self.ring.refresh_from_db()
        self.assertIsNone(self.ring.holder)
        self.assertEqual(mail.outbox, [])

    def test_a_ring_must_be_where_the_move_needs_it(self):
        self.move('in')
        self.move('hand-off', to=self.officer.pk)
        self.assertFalse(BoxEvent.objects.exists())
        self.move('out')
        with self.assertRaises(ValueError):
            lockbox.move(self.ring, BoxEvent.OUT, self.officer, [])
        with self.assertRaises(ValueError):
            lockbox.move(self.ring, BoxEvent.HAND_OFF, self.officer, [], to=self.user)

    def test_the_log_narrows_to_a_ring_or_a_person(self):
        self.move('out', in_box=[self.other.pk, self.third.pk])
        self.move('out', ring=self.other, in_box=[self.third.pk])
        page = self.client.get(reverse('access:keys'), {'ring': self.other.pk})
        self.assertEqual([e.ring for e in page.context['log']], [self.other])
        page = self.client.get(reverse('access:keys'), {'person': self.officer.pk})
        self.assertEqual(list(page.context['log']), [])

    def test_who_may_use_it_and_set_reminders(self):
        remind = reverse('access:key-remind', args=[self.ring.pk])
        self.assertOk(self.client.get(remind), 403)
        self.client.force_login(self.officer)
        self.client.post(remind, {'remind_days': '5'})
        self.ring.refresh_from_db()
        self.assertEqual(self.ring.remind_days, 5)
        self.assertOk(self.client.get(reverse('access:keys')), 403)
        self.assertOk(self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out'])), 403)

    def test_whoever_may_set_a_reminder_sees_change_on_a_phone_too(self):
        self.officer.user_permissions.add(self.use)
        self.client.force_login(self.officer)
        page = self.client.get(reverse('access:keys')).content.decode()
        self.assertIn(reverse('access:key-remind', args=[self.ring.pk]), page)
        self.assertIn('<td data-label="Reminder">', page)  # the owner's unset ring: not hidden below desktop

    def test_the_owner_is_reminded_who_has_it_but_not_when_they_do(self):
        from unittest import mock
        from access.jobs import remind_key_rings
        KeyRing.objects.filter(pk=self.ring.pk).update(holder=self.user, since=datetime.date(2030, 4, 1),
                                                       remind_days=3)

        def run(day):
            with mock.patch('access.jobs.timezone.localdate', return_value=day), \
                    self.captureOnCommitCallbacks(execute=True):
                return remind_key_rings()
        self.assertEqual(run(datetime.date(2030, 4, 3)), '')
        self.assertEqual(run(datetime.date(2030, 4, 4)), '1 reminder sent.')
        self.assertEqual(run(datetime.date(2030, 4, 5)), '')
        self.assertEqual(run(datetime.date(2030, 4, 7)), '1 reminder sent.')
        self.assertEqual([m.to for m in mail.outbox], [['officer@example.com']] * 2)
        self.assertIn(str(self.user), mail.outbox[0].body)
        KeyRing.objects.filter(pk=self.ring.pk).update(holder=self.officer)
        self.assertEqual(run(datetime.date(2030, 5, 1)), '')
        KeyRing.objects.filter(pk=self.ring.pk).update(holder=self.user, owner=None)
        self.assertEqual(run(datetime.date(2030, 5, 1)), '')
        KeyRing.objects.filter(pk=self.ring.pk).update(owner=self.officer, remind_days=None)
        self.assertEqual(run(datetime.date(2030, 5, 1)), '')

    def test_active_officers_and_alumni_get_the_lockbox_permissions(self):
        active, _ = Group.objects.get_or_create(name='Active')
        officer, _ = Group.objects.get_or_create(name='Officer')
        from importlib import import_module
        from django.apps import apps
        import_module('access.migrations.0010_key_ring_permissions').grant(apps, None)
        self.assertEqual(list(active.permissions.values_list('codename', flat=True)), ['use_keyring'])
        alumni, _ = Group.objects.get_or_create(name='Alumni')
        import_module('access.migrations.0015_alumni_use_key_rings').grant_to_alumni(apps, None)
        self.assertEqual(list(alumni.permissions.values_list('codename', flat=True)), ['use_keyring'])
        self.assertTrue({'use_keyring', 'change_keyring'} <= set(
            officer.permissions.values_list('codename', flat=True)))

    def test_the_log_names_each_move_and_what_the_check_found(self):
        self.move('out', in_box=[self.other.pk])
        url = reverse('access:keys')
        page = self.client.get(url)
        self.assertContains(page, '<h2 class="lnl-section-title" id="log">Lockbox log</h2>', html=True)
        self.assertContains(page, '<th scope="col">Box check</th>', html=True)
        self.assertContains(page, '<td data-label="Ring"><a href="?ring=%d#log">Ring A</a></td>' % self.ring.pk,
                            html=True)
        self.assertContains(page, '<a href="?person=%d#log">%s</a>' % (self.user.pk, self.user), html=True)
        self.assertContains(page, 'Ring C missing')
        self.assertNotContains(page, 'Show all')
        page = self.client.get(url, {'ring': self.ring.pk})
        self.assertContains(page, '<a href="%s#log" class="lnl-section-more">Show all</a>' % url, html=True)
        for name in ('ring', 'person'):  # a number longer than any id is no id
            self.assertNotContains(self.client.get(url, {name: '9' * 30}), 'Show all')

    def test_the_form_asks_for_the_same_boxes_in_the_same_order(self):
        self.assertEqual(list(MoveForm(self.ring, 'out').fields), ['in_box', 'shown'])
        self.assertEqual(list(MoveForm(self.ring, 'hand-off').fields), ['to', 'shown'])

    def test_rings_are_listed_in_their_set_order(self):
        KeyRing.objects.filter(pk=self.third.pk).update(order=1)
        page = self.client.get(reverse('access:keys'))
        self.assertEqual([ring for ring, _, _ in page.context['rings']], [self.third, self.ring, self.other])
        form = self.client.get(reverse('access:key-move', args=[self.ring.pk, 'out'])).context['form']
        self.assertEqual(list(form.fields['in_box'].queryset), [self.third, self.other])


class SharedRuleTests(ViewTestCase):
    """Rules several pages ask: what is held today, taking access away and keeping it, and who may take each step on
    a temp ID."""

    def setUp(self):
        super().setUp()
        self.level = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')

    def test_held_says_the_same_for_a_list_and_for_one_row(self):
        today = timezone.localdate()
        for status, _ in Access.STATUSES:
            for ends in (None, today, today - datetime.timedelta(days=1)):
                Access.objects.create(person=UserFactory.create(), level=self.level, status=status, ends=ends)
        held = set(Access.objects.held())
        self.assertEqual(len(held), 2 * len(Access.HOLDING))
        self.assertEqual(held, {access for access in Access.objects.all() if access.held})
        self.assertEqual(set(Access.objects.not_held()), set(Access.objects.all()) - held)

    def test_removing_and_keeping_follow_what_wpi_has(self):
        never_sent = Access.objects.create(person=UserFactory.create(), level=self.level, note='Asked in March')
        self.assertTrue(removal.removable(never_sent))
        removal.remove(never_sent, 'Removed early: left')
        self.assertEqual((never_sent.status, never_sent.note), (Access.REMOVED, 'Asked in March\nRemoved early: left'))
        self.assertFalse(removal.keep(never_sent))
        end = timezone.localdate() + datetime.timedelta(days=30)
        active = Access.objects.create(person=UserFactory.create(), level=self.level, status=Access.ACTIVE, ends=end)
        removal.remove(active, 'Removed early: left')
        self.assertEqual((active.status, active.note), (Access.TO_REMOVE, 'Removed early: left'))
        self.assertFalse(removal.removable(active))
        active.ends = None
        self.assertTrue(removal.keep(active))
        active.refresh_from_db()
        self.assertEqual((active.status, active.ends), (Access.ACTIVE, end))

    def test_each_temp_id_step_follows_one_status_and_belongs_to_someone(self):
        def steps(user, made):
            user = type(user).objects.get(pk=user.pk)  # permissions are read once for each copy of a person
            return [step for step in ('approve', 'decline', 'put-in', 'hand-over', 'withdraw', 'other')
                    if tempids.may(user, made, step)]

        approver, puts_in = (UserFactory.create(is_superuser=False) for _ in range(2))
        approver.user_permissions.add(Permission.objects.get(codename='approve_tempidrequest'))
        puts_in.user_permissions.add(Permission.objects.get(codename='put_in_tempidrequest'))
        today = timezone.localdate()
        made = TempIDRequest.objects.create(person=self.user, asked_by=self.user, starts=today, ends=today)
        self.assertEqual([steps(who, made) for who in (self.user, approver, puts_in)],
                         [['withdraw'], ['approve', 'decline'], []])
        made.status = TempIDRequest.APPROVED
        self.assertEqual([steps(who, made) for who in (self.user, approver, puts_in)], [['withdraw'], [], ['put-in']])
        made.physical = True
        self.assertEqual([steps(who, made) for who in (self.user, approver, puts_in)],
                         [['withdraw'], ['hand-over'], []])
        tempids.withdraw(made)
        made.refresh_from_db()
        self.assertEqual(made.status, TempIDRequest.WITHDRAWN)
        self.assertEqual([steps(who, made) for who in (self.user, approver, puts_in)], [[], [], []])

    def test_put_in_has_no_button_until_the_level_is_set(self):
        self.user.user_permissions.add(Permission.objects.get(codename='put_in_tempidrequest'))
        today = timezone.localdate()
        made = TempIDRequest.objects.create(person=self.user, asked_by=self.user, starts=today, ends=today,
                                            status=TempIDRequest.APPROVED)
        self.assertFalse(self.client.get(made.get_absolute_url()).context['may_put_in'])
        settings = TempIDSettings.load()
        settings.level = self.level
        settings.save()
        self.assertTrue(self.client.get(made.get_absolute_url()).context['may_put_in'])
