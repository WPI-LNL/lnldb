"""Importing WPI's terms in the admin (``events/term_import.py`` and ``TermAdmin.import_view``)."""
import datetime
import json

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import Term
from events.term_import import CannotRead, Row, as_json, read

#: Laid out as a browser copies WPI's page: a day alone when more than one thing is on it, and tabs between.
PAGE = """2026 - 2027
FALL
Fall 2026

August
20\t
First day of A-Term

First day of Fall Semester

26\tLast day of Add/Drop for A-Term (no registration fee to add)
September
24\tLast day to withdraw from A-Term courses (graduate students only)
October
9\t
Last Day of A-Term

19\tFirst day of [B-Term]
December
11\t
Last Day of B-Term

Spring 2027

January
13\t
First Day of C-Term

March
5\tLast day of C-Term
15\tFirst day of D-Term
May
5\tLast day of D-Term
Summer 2027

May
20\tSummer Session I and Full Summer courses begin (online and on-campus)
26\tLast day of Add/Drop for Summer Session I
June
25\tLast day of Summer Session I
July
6\tSummer Session II begins
August
9\t
Last day of Summer Session II and Full Summer
"""


def day(text):
    return datetime.date.fromisoformat(text)


def ical(*events):
    return 'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n%sEND:VCALENDAR\r\n' % ''.join(
        'BEGIN:VEVENT\r\nUID:%d\r\nDTSTAMP:20260101T000000Z\r\n%s\r\nEND:VEVENT\r\n' % (number, '\r\n'.join(lines))
        for number, lines in enumerate(events))


class ReadTermsTests(SimpleTestCase):
    def test_wpis_page_gives_the_six_terms(self):
        self.assertEqual(read(PAGE), [
            Row('A', 2026, day('2026-08-20'), day('2026-10-09')), Row('B', 2026, day('2026-10-19'), day('2026-12-11')),
            Row('C', 2027, day('2027-01-13'), day('2027-03-05')), Row('D', 2027, day('2027-03-15'), day('2027-05-05')),
            Row('E1', 2027, day('2027-05-20'), day('2027-06-25')), Row('E2', 2027, day('2027-07-06'), day('2027-08-09'))])

    def test_ical_with_two_events_or_one_for_a_term(self):
        a, b = Row('A', 2027, day('2027-08-19'), day('2027-10-08')), Row('B', 2027, day('2027-10-18'), day('2027-12-10'))
        self.assertEqual(read(ical(
            ['SUMMARY:First day of A-Term', 'DTSTART;VALUE=DATE:20270819'],
            ['SUMMARY:Last day of A-Term', 'DTSTART;VALUE=DATE:20271008'],
            ['SUMMARY:Labor Day', 'DTSTART;VALUE=DATE:20270906'],
            ['SUMMARY:B-Term', 'DTSTART;VALUE=DATE:20271018', 'DTEND;VALUE=DATE:20271211'])), [a, b])

    def test_a_timed_ical_event_is_on_its_day_in_worcester(self):
        self.assertEqual(read(ical(
            ['SUMMARY:A-Term begins', 'DTSTART:20270819T120000Z'], ['SUMMARY:A-Term ends', 'DTSTART:20271009T020000Z'])),
            [Row('A', 2027, day('2027-08-19'), day('2027-10-08'))])

    def test_json_and_csv(self):
        rows = [Row('E1', 2028, day('2028-05-22'), day('2028-06-20'))]
        self.assertEqual(read(as_json(rows)), rows)
        self.assertEqual(read('\ufeffterm,year,classes_start,classes_end,note\r\ne1,2028,2028-05-22,2028-06-20,Check\r\n'), rows)

    def test_what_cannot_be_read_says_why(self):
        for text, why in (
                ('', 'No terms'), ('Fall 2026', 'No terms'), ('[{"term": "A"}]', 'Row 1 needs'), ('[', "JSON can't"),
                ('[3]', 'Row 1 needs'), ('BEGIN:VCALENDAR\nnonsense', "iCal file can't"),
                (json.dumps([dict(term='F', year=2027, classes_start='x', classes_end='y')]), 'the term is one of'),
                (json.dumps([dict(term='A', year=2027, classes_start='Aug 3', classes_end='y')]), '2027-01-13'),
                (json.dumps([dict(term='A', year=[2027], classes_start='2027-08-24', classes_end='2027-10-09')]), 'year as 2027'),
                (PAGE.replace('Last Day of B-Term', ''), "last day isn't there"),
                (PAGE.replace('13\t', '32\t'), "isn't a date")):
            with self.subTest(text[:40]), self.assertRaisesMessage(CannotRead, why):
                read(text)


class ImportTermsTests(ViewTestCase):
    url = '/admin/events/term/import/'

    def setUp(self):
        super().setUp()
        self.user.is_staff = True
        self.user.save()
        self.allow('add_term', 'change_term', 'view_term')
        Term.objects.all().delete()
        self.typed_in = Term.objects.create(term='A', year=2026, classes_start='2026-08-24', classes_end='2026-10-09')
        Term.objects.create(term='B', year=2026, classes_start='2026-10-19', classes_end='2026-12-11')

    def allow(self, *names):
        self.user.user_permissions.set(Permission.objects.filter(content_type__app_label='events', codename__in=names))

    def test_what_was_read_is_shown_and_nothing_saved(self):
        page = self.client.post(self.url, {'text': PAGE})
        self.assertEqual({row['code']: (row['state'], row['ticked']) for row in page.context['rows']}, {
            'A26': ('changed', False), 'B26': ('same', False), 'C27': ('new', True), 'D27': ('new', True),
            'E1-27': ('new', True), 'E2-27': ('new', True)})
        self.assertEqual(Term.objects.count(), 2)

    def test_only_the_ticked_ones_are_saved(self):
        text = self.client.post(self.url, {'text': PAGE}).context['text']
        self.assertRedirects(self.client.post(self.url, {'text': text, 'save': 'Import', 'take': ['C27', 'D27']}),
                             reverse('admin:events_term_changelist'))
        self.assertEqual([term.code for term in Term.objects.all()], ['A26', 'B26', 'C27', 'D27'])
        self.typed_in.refresh_from_db()
        self.assertEqual(self.typed_in.classes_start, day('2026-08-24'))
        self.client.post(self.url, {'text': text, 'save': 'Import', 'take': ['A26']})
        self.typed_in.refresh_from_db()
        self.assertEqual(self.typed_in.classes_start, day('2026-08-20'))

    def test_a_file_is_read_and_a_wrong_date_is_not_saved(self):
        row = dict(term='C', year=2027, classes_start='2027-03-05', classes_end='2027-01-13')
        page = self.client.post(self.url, {'file': SimpleUploadedFile('terms.json', json.dumps([row]).encode())})
        self.assertContains(page, "can&#x27;t be before the first")
        page = self.client.post(self.url, {'text': page.context['text'], 'save': 'Import', 'take': ['C27']})
        self.assertContains(page, "can&#x27;t be before the first")
        self.assertFalse(Term.objects.filter(term='C').exists())
        self.assertContains(self.client.post(self.url, {'file': SimpleUploadedFile('x.ics', b'\xff\xfe\x00')}), "isn&#x27;t text")

    def test_it_takes_both_permissions(self):
        self.assertContains(self.client.get(reverse('admin:events_term_changelist')), 'Import terms')
        self.assertOk(self.client.get(self.url))
        self.allow('change_term', 'view_term')
        self.assertNotContains(self.client.get(reverse('admin:events_term_changelist')), 'Import terms')
        self.assertEqual(self.client.get(self.url).status_code, 403)
