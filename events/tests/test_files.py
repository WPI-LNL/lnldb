"""Files on an event: kinds, links, photos and the pull list."""
import io

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from pypdf import PdfReader

from data.tests.util import ViewTestCase
from events import copying
from events.models import EventAttachment, FileType, Hours, PullItem
from events.states import State

from .generators import crew_row, Event2019Factory, LocationFactory, OrgFactory


def picture(name='gala.png'):
    out = io.BytesIO()
    Image.new('RGB', (4, 4)).save(out, 'PNG')
    return SimpleUploadedFile(name, out.getvalue(), content_type='image/png')


class FileTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create(event_name='Gala', state=State.CONFIRMED)
        self.page = reverse('events:detail', args=[self.event.pk])

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def post_files(self, name='events:files', **row):
        data = {'attachments-TOTAL_FORMS': 1, 'attachments-INITIAL_FORMS': 0}
        data.update({'attachments-0-' + key: value for key, value in row.items()})
        return self.client.post(reverse(name, args=[self.event.pk]), data)

    def test_a_link_instead_of_a_file(self):
        self.allow('event_attachments', 'view_events')
        rider = FileType.objects.get(name='Rider')
        self.assertEqual(self.post_files(type=rider.pk, link='https://wpi0.sharepoint.com/sites/gr-lnl/rider.pdf',
                                         note='Final').status_code, 302)
        saved = EventAttachment.objects.get()
        self.assertEqual((saved.file_name, saved.type, saved.uploaded_by), ('wpi0.sharepoint.com', rider, self.user))
        self.assertContains(self.client.get(self.page), saved.link)
        self.assertRedirects(self.client.get(reverse('events:attachment', args=[self.event.pk, saved.pk])), saved.link,
                             fetch_redirect_response=False)

    def test_one_or_the_other(self):
        self.allow('event_attachments', 'view_events')
        for row in ({'note': 'Nothing here'}, {'link': 'https://example.com/a', 'attachment': picture()}):
            self.assertContains(self.post_files(**row), 'one or the other')
        self.assertContains(self.post_files(link='javascript:alert(1)'), 'Enter a valid URL')
        self.assertFalse(EventAttachment.objects.exists())

    def test_a_client_adding_one(self):
        org = OrgFactory.create()
        org.associated_users.add(self.user)
        self.event.org.add(org)
        self.assertEqual(self.post_files(attachment=picture()).status_code,
                         302)
        self.assertEqual(EventAttachment.objects.get().uploaded_by, self.user)

    def test_photos_from_whoever_worked_it(self):
        url = reverse('events:photos', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        Hours.objects.create(event=self.event, user=self.user, hours=2)
        self.assertEqual(self.client.get(url).status_code, 200)
        bad = SimpleUploadedFile('page.png', b'<script>alert(1)</script>', content_type='image/png')
        self.assertContains(self.client.post(url, {'photos': [picture(), bad]}), 'valid image')
        self.assertFalse(EventAttachment.objects.exists())
        self.assertEqual(self.client.post(url, {'photos': [picture('a.png'), picture('b.png')], 'may_market': 'on',
                                                'note': 'Load-in'}).status_code, 302)
        saved = EventAttachment.objects.order_by('pk')
        self.assertEqual([(photo.file_name, photo.type.is_photo, photo.may_market, photo.uploaded_by) for photo in saved],
                         [('a.png', True, True, self.user), ('b.png', True, True, self.user)])

    def post_list(self, name, prefix, *rows):
        data = {prefix + '-TOTAL_FORMS': len(rows), prefix + '-INITIAL_FORMS': 0}
        for index, row in enumerate(rows):
            data.update({'%s-%d-%s' % (prefix, index, key): value for key, value in row.items()})
        return self.client.post(reverse(name, args=[self.event.pk]), data)

    def test_the_pull_list_is_the_crews(self):
        self.allow('view_events')
        url = reverse('events:pull-list', args=[self.event.pk])
        add = reverse('events:pull-list-add', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(add, {'pull-quantity': 1, 'pull-item': 'Lift'}).status_code, 403)
        self.assertNotContains(self.client.get(self.page), 'Pull list')
        crew_row(event=self.event, roles=['A1'], person=self.user)
        self.assertOk(self.client.get(url))
        self.post_list('events:pull-list', 'pull_list', {'quantity': 4, 'item': 'XLR, 25 ft', 'pulled': 'on'})
        self.assertEqual([(str(row), row.pulled) for row in self.event.pull_list.all()], [('4 x XLR, 25 ft', True)])
        self.assertContains(self.client.get(self.page), 'XLR, 25 ft')

    def test_split_by_where_it_is_pulled_from(self):
        crew_row(event=self.event, roles=['A1'], person=self.user)
        office = LocationFactory.create(name='Office', holds_equipment=True)
        booth = LocationFactory.create(name='Booth', holds_equipment=True)
        LocationFactory.create(name='Ballroom', holds_equipment=False)
        add = reverse('events:pull-list-add', args=[self.event.pk])
        self.assertRedirects(self.client.post(add, {'pull-quantity': 2, 'pull-item': 'Wedge', 'pull-source': office.pk}),
                             self.page + '#files', fetch_redirect_response=False)
        self.client.post(add, {'pull-quantity': 1, 'pull-item': 'Lift'})
        self.client.post(add, {'pull-quantity': 4, 'pull-item': 'XLR', 'pull-source': booth.pk})
        self.client.post(add, {'pull-quantity': 1, 'pull-item': ''})
        page = self.client.get(self.page)
        self.assertEqual([(group.place, [row.item for row in group.rows]) for group in page.context['pull_places']],
                         [(booth, ['XLR']), (office, ['Wedge']), (None, ['Lift'])])
        self.assertContains(page, 'From Booth')
        self.assertContains(page, 'From a place not said')
        # Only places that hold gear are offered, and the box starts at the last one used.
        form = page.context['pull_form']
        self.assertEqual(list(form.fields['source'].queryset), [booth, office])  # by name, not building
        self.assertEqual(form.initial['source'], booth.pk)

    def test_ticking_a_line_off(self):
        crew_row(event=self.event, roles=['A1'], person=self.user)
        row = PullItem.objects.create(event=self.event, quantity=4, item='XLR')
        url = reverse('events:pull-list-pulled', args=[self.event.pk, row.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        answer = self.client.post(url, {'pulled': '1'}, HTTP_ACCEPT='application/json')
        self.assertEqual(answer.json(), {'pulled': True})
        self.assertContains(self.client.get(self.page), '1 of 1 pulled')
        self.assertRedirects(self.client.post(url, {'pulled': '0'}), self.page + '#files', fetch_redirect_response=False)
        row.refresh_from_db()
        self.assertFalse(row.pulled)
        other = PullItem.objects.create(event=Event2019Factory.create(event_name='Other'), item='Lift')
        self.assertEqual(self.client.post(reverse('events:pull-list-pulled', args=[self.event.pk, other.pk]),
                                          {'pulled': '1'}).status_code, 404)

    def test_copying_another_events_pull_list(self):
        self.allow('view_events')
        crew_row(event=self.event, roles=['A1'], person=self.user)
        office = LocationFactory.create(name='Office', holds_equipment=True)
        last_year = Event2019Factory.create(event_name='Gala 2025', state=State.CONFIRMED, visibility='members')
        PullItem.objects.create(event=last_year, quantity=4, item='Wedge', source=office, pulled=True)
        PullItem.objects.create(event=last_year, item='Lift', note='Charge it first')
        hidden = Event2019Factory.create(event_name='Surprise party', visibility='officers')
        PullItem.objects.create(event=hidden, item='Confetti cannon')
        PullItem.objects.create(event=self.event, item='Gaff tape')
        url = reverse('events:pull-list-copy', args=[self.event.pk])
        page = self.client.get(url)
        self.assertEqual(list(page.context['sources']), [last_year])
        self.assertContains(page, '4 &times; Wedge')
        self.assertContains(page, 'The 1 line already here stays')
        self.assertEqual(self.client.post(url, {'source': hidden.pk}).status_code, 403)
        self.assertEqual(self.client.post(url, {'source': self.event.pk}).status_code, 403)
        self.assertRedirects(self.client.post(url, {'source': last_year.pk}), self.page + '#files',
                             fetch_redirect_response=False)
        self.assertEqual([(row.item, row.source, row.note, row.pulled) for row in self.event.pull_list.all()],
                         [('Gaff tape', None, '', False), ('Wedge', office, '', False), ('Lift', None, 'Charge it first', False)])
        self.assertEqual(last_year.pull_list.count(), 2)

    def test_copying_needs_the_crew(self):
        self.allow('view_events')
        self.assertEqual(self.client.get(reverse('events:pull-list-copy', args=[self.event.pk])).status_code, 403)

    def test_the_page_asks_for_the_list_again(self):
        url = reverse('events:pull-list-now', args=[self.event.pk])
        PullItem.objects.create(event=self.event, item='Lift', pulled=True)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow('view_events')
        answer = self.client.get(url)
        self.assertContains(answer, 'Lift')
        self.assertContains(answer, '1 of 1 pulled')
        self.assertNotContains(answer, 'lnl-pull-form')
        self.assertNotContains(answer, '<html')
        crew_row(event=self.event, roles=['A1'], person=self.user)
        self.assertContains(self.client.get(url), 'lnl-pull-form')

    def test_someone_off_the_crew_only_sees_it(self):
        self.allow('view_events')
        PullItem.objects.create(event=self.event, item='Lift')
        page = self.client.get(self.page)
        self.assertContains(page, 'Lift')
        self.assertNotContains(page, 'lnl-pull-form')
        row = PullItem.objects.get()
        self.assertEqual(self.client.post(reverse('events:pull-list-pulled', args=[self.event.pk, row.pk]),
                                          {'pulled': '1'}).status_code, 403)

    def test_the_workorder_ends_with_them(self):
        self.user.is_superuser = True
        self.user.save()
        workorder = reverse('events:pdf', args=[self.event.pk]) + '?raw=1'
        self.assertNotContains(self.client.get(workorder), 'Pull list')
        PullItem.objects.create(event=self.event, quantity=4, item='XLR, 25 ft')
        crew_row(event=self.event, roles=['A1'])
        self.event.occurrences.create(name='Strike', start=self.event.datetime_end, end=self.event.datetime_end)
        page = self.client.get(workorder)
        for words in ('XLR, 25 ft', 'A1', 'Wanted', 'Strike'):
            self.assertContains(page, words)
        drawn = PdfReader(io.BytesIO(self.client.get(reverse('events:pdf', args=[self.event.pk])).content))
        self.assertIn('XLR, 25 ft', drawn.pages[-1].extract_text())

    def test_a_workorder_for_an_event_with_no_times(self):
        self.user.is_superuser = True
        self.user.save()
        self.event.time_unknown = True
        self.event.save()
        page = self.client.get(reverse('events:pdf', args=[self.event.pk]) + '?raw=1')
        self.assertContains(page, 'time TBD')
        self.assertNotContains(page, 'midnight')
        self.assertNotContains(page, '11:59')

    def test_copied_with_the_files_but_not_the_photos(self):
        PullItem.objects.create(event=self.event, item='Lift', pulled=True)
        EventAttachment.objects.create(event=self.event, link='https://example.com/rider')
        EventAttachment.objects.create(event=self.event, attachment=picture(), type=FileType.objects.get(name='Photo'))
        copy = copying.copy_event(self.event, 7, copying.What(files=True), self.user)
        self.assertEqual((copy.pull_list.get().pulled, copy.attachments.get().link), (False, 'https://example.com/rider'))
        self.assertEqual(self.event.pull_list.count(), 1)
        self.assertFalse(copying.copy_event(self.event, 7, copying.What(), self.user).pull_list.exists())
