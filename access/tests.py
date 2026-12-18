"""Card access: end date suggestions, the pages and who may use them, adding a level that adds another, and loading
the card access report. Every name, ID and reader here is invented."""
import datetime
import io

import openpyxl
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.tests.generators import UserFactory

from . import bulk, readers
from .models import Access, AccessLevel, AccessReason, AccessRequest, Reader, RequestLine, suggest_end

TODAY = datetime.date(2030, 3, 10)


def reason(name, ends, **kwargs):
    return AccessReason.objects.create(name=name, ends=ends, **kwargs)


class SuggestedEndTests(TestCase):
    def setUp(self):
        self.student = UserFactory.create(is_superuser=False, class_year=2032)
        self.graduation = reason('Former Exec', AccessReason.GRADUATION)
        self.february = reason('Current Exec', AccessReason.NEXT_YEAR, month=2, day=31)
        self.never = reason('Advisor', AccessReason.NEVER)
        self.typed = reason('Interim', AccessReason.TYPED)

    def test_each_rule(self):
        self.assertEqual(self.graduation.suggest_end(self.student, TODAY), datetime.date(2032, 5, 31))
        self.assertEqual(self.february.suggest_end(self.student, TODAY), datetime.date(2031, 2, 28))
        self.assertIsNone(self.never.suggest_end(self.student, TODAY))
        self.assertIsNone(self.typed.suggest_end(self.student, TODAY))
        self.assertIsNone(self.graduation.suggest_end(UserFactory.create(is_superuser=False), TODAY))

    def test_several_reasons_take_the_latest_and_never_wins(self):
        self.assertEqual(suggest_end([self.february, self.graduation], self.student, TODAY), datetime.date(2032, 5, 31))
        self.assertIsNone(suggest_end([self.graduation, self.never], self.student, TODAY))
        self.assertIsNone(suggest_end([self.typed], self.student, TODAY))


class AccessPageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.office = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')
        self.board = AccessLevel.objects.create(name='Student Org - Example - Board', short_name='Current Exec Board')
        self.former = reason('Former Exec', AccessReason.GRADUATION)
        self.current = reason('Current Exec', AccessReason.NEXT_YEAR, month=2, day=31)
        self.typed = reason('Interim', AccessReason.TYPED)
        self.never = reason('Advisor', AccessReason.NEVER)
        self.person = UserFactory.create(is_superuser=False, first_name='Pat', last_name='Example', class_year=2032,
                                         student_id=123456789)

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='access',
                                                                  codename__in=codenames))

    def add(self, **values):
        data = {'person': self.person.pk, 'level': self.board.pk, 'reasons': [self.current.pk], 'ends': '',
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
        self.assertEqual(self.add(reasons=[self.former.pk]).status_code, 302)
        self.assertEqual(Access.objects.get().ends, datetime.date(2032, 5, 31))

    def test_a_reason_that_cant_suggest_needs_a_typed_date(self):
        self.grant('view_access', 'add_access')
        page = self.add(reasons=[self.typed.pk])
        self.assertContains(page, 'Type an end date')
        self.assertFalse(Access.objects.exists())
        self.assertEqual(self.add(reasons=[self.typed.pk], ends='2030-06-01').status_code, 302)

    def test_only_a_reason_that_never_ends_leaves_it_blank(self):
        self.grant('view_access', 'add_access')
        self.assertEqual(self.add(reasons=[self.never.pk]).status_code, 302)
        self.assertIsNone(Access.objects.get().ends)

    def test_one_row_per_person_and_level(self):
        self.grant('view_access', 'add_access')
        self.add(reasons=[self.former.pk])
        self.assertEqual(self.add(reasons=[self.former.pk]).status_code, 200)
        self.assertEqual(Access.objects.count(), 1)

    def test_a_level_that_also_adds_another_adds_both(self):
        self.board.also_adds, self.board.also_reason = self.office, self.former
        self.board.save()
        self.grant('view_access', 'add_access')
        self.add()
        office = Access.objects.get(level=self.office)
        self.assertEqual((office.ends, list(office.reasons.all()), office.status),
                         (datetime.date(2032, 5, 31), [self.former], Access.TO_REQUEST))
        self.assertIsNotNone(Access.objects.get(level=self.board).ends)

    def test_already_on_the_other_level_is_left_alone(self):
        self.board.also_adds, self.board.also_reason = self.office, self.former
        self.board.save()
        kept = Access.objects.create(person=self.person, level=self.office, ends=TODAY, status=Access.ACTIVE)
        self.grant('view_access', 'add_access')
        self.add()
        kept.refresh_from_db()
        self.assertEqual((kept.ends, kept.status), (TODAY, Access.ACTIVE))

    def test_changing_keeps_the_person_and_level(self):
        access = Access.objects.create(person=self.person, level=self.office, ends=TODAY)
        access.reasons.add(self.former)
        self.grant('view_access', 'change_access')
        other = UserFactory.create(is_superuser=False)
        self.client.post(reverse('access:edit', args=[access.pk]), {
            'person': other.pk, 'level': self.board.pk, 'reasons': [self.former.pk], 'ends': '2031-01-01',
            'status': Access.ACTIVE, 'note': 'In'})
        access.refresh_from_db()
        self.assertEqual((access.person, access.level, access.ends, access.status),
                         (self.person, self.office, datetime.date(2031, 1, 1), Access.ACTIVE))

    def test_ending_soon_and_ended(self):
        soon = datetime.date.today() + datetime.timedelta(days=10)
        past = datetime.date.today() - datetime.timedelta(days=1)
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
        Access.objects.create(person=self.person, level=self.office, ends=datetime.date.today() + datetime.timedelta(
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
        self.grant('view_access')
        for show, label in (('', 'Current'), ('soon', 'Ending soon'), ('ended', 'Ended')):
            page = self.client.get(reverse('access:list') + '?show=' + show).content.decode()
            menu = [line for line in page.splitlines() if 'aria-current="page"' in line and 'nav-link' in line]
            self.assertTrue(any('Card access' in line for line in menu), show)
            switch = [line for line in page.splitlines() if 'aria-current="true"' in line and 'btn-outline' in line]
            self.assertTrue(any('>%s<' % label in line for line in switch), show)

    def test_officers_get_the_permissions(self):
        """migration 0002 and the groups fixture: officers manage access and readers, not levels or reasons."""
        officer, _ = Group.objects.get_or_create(name='Officer')
        from importlib import import_module
        from django.apps import apps
        import_module('access.migrations.0002_officers_access_permissions').grant_to_officers(apps, None)
        held = set(officer.permissions.filter(content_type__app_label='access').values_list('codename', flat=True))
        self.assertEqual(held, {'view_access', 'add_access', 'change_access', 'view_reader', 'change_reader'})


def report(*rows, header=('Category', 'Building', 'Card Reader', 'Access Level')):
    book = openpyxl.Workbook()
    book.active.append(header)
    for row in rows:
        book.active.append(row)
    data = io.BytesIO()
    book.save(data)
    return SimpleUploadedFile('report.xlsx', data.getvalue())


class ReaderTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.office = AccessLevel.objects.create(name='Student Org - Example - Office', short_name='Office Group')
        self.board = AccessLevel.objects.create(name='Student Org - Example - Board', short_name='Exec')

    def test_load_sets_each_named_level_to_the_files_readers(self):
        gone = Reader.objects.create(code='XX-9', building='Old Hall')
        self.board.readers.add(gone)
        saved, levels, skipped = readers.load(report(
            ('Student Org - Example - Board', 'Example Hall', 'EH-1-2-01-R-1 Stage Door', 'Mostly Always'),
            ('Student Org - Example - Office', 'Example Hall', 'EH-1-2-01-R-1 Stage Door', 'Mostly Always'),
            ('Student Org - Example - Special', 'Example Hall', 'EH-1-2-09-R-1 Office', 'Mostly Always')))
        self.assertEqual((saved, levels, skipped), (1, 2, {'Student Org - Example - Special': 1}))
        reader = Reader.objects.get(code='EH-1-2-01-R-1')
        self.assertEqual((reader.name, reader.building, reader.schedule), ('Stage Door', 'Example Hall', 'Mostly Always'))
        self.assertEqual(set(self.board.readers.all()), {reader})
        self.assertEqual(set(reader.levels.all()), {self.board, self.office})

    def test_a_file_without_the_columns_is_refused(self):
        with self.assertRaises(readers.ReportError):
            readers.load(report(('a', 'b'), header=('Name', 'Thing')))
        with self.assertRaises(readers.ReportError):
            readers.load(SimpleUploadedFile('report.xlsx', b'not a spreadsheet'))

    def test_the_pages(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_reader',)))
        self.assertOk(self.client.get(reverse('access:readers')))
        self.assertOk(self.client.get(reverse('access:reader-upload')), 403)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('change_reader',)))
        response = self.client.post(reverse('access:reader-upload'), {'report': report(
            ('Student Org - Example - Board', 'Example Hall', 'EH-1-2-01-R-1 Stage Door', 'Mostly Always'))})
        self.assertRedirects(response, reverse('access:readers'))
        self.assertContains(self.client.get(reverse('access:readers')), 'Stage Door')
        page = self.client.post(reverse('access:reader-upload'), {'report': SimpleUploadedFile('x.xlsx', b'nope')})
        self.assertContains(page, "isn&#x27;t a spreadsheet")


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
                         ('012345678', 'Example', datetime.date(2031, 2, 28), None, self.board.name, None, None))
        sam_row = next(n for n, row in enumerate(rows, 1) if row[1] == 'Sam')
        self.assertEqual(sheet.cell(row=sam_row, column=14).value, bulk.REMOVE)
        self.assertEqual(sheet.cell(row=sam_row, column=14).font.color.rgb, 'FFFF0000')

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
        self.assertEqual((self.add.status, self.add.note), (Access.TO_REQUEST, 'No student record'))
        self.remove.refresh_from_db()
        self.assertEqual(self.remove.status, Access.REMOVAL_REQUESTED)  # still waiting

    def test_access_changed_by_hand_since_is_left_alone(self):
        self.send(self.add)
        Access.objects.filter(pk=self.add.pk).update(status=Access.ACTIVE)
        page = self.client.get(self.settle(AccessRequest.objects.get(), Pat=('refused', 'Duplicate'))['Location'])
        self.assertContains(page, 'changed by hand')
        self.add.refresh_from_db()
        self.assertEqual(self.add.status, Access.ACTIVE)
