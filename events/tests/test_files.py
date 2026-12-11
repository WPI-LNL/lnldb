"""Files on an event: kinds, links, photos, the patch and the pull list."""
import io

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from pypdf import PdfReader

from data.tests.util import ViewTestCase
from events import copying
from events.models import CrewRole, EventAttachment, FileType, Hours, PatchRow, Position, PullItem
from events.states import State

from .generators import Event2019Factory, OrgFactory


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

    def test_the_patch_and_the_pull_list_are_the_crews(self):
        self.allow('view_events')
        for name in ('events:patch', 'events:pull-list'):
            self.assertEqual(self.client.get(reverse(name, args=[self.event.pk])).status_code, 403)
        Position.objects.create(event=self.event, role=CrewRole.objects.get(name='A1'), person=self.user)
        for name in ('events:patch', 'events:pull-list'):
            self.assertOk(self.client.get(reverse(name, args=[self.event.pk])))
        self.post_list('events:patch', 'patch', {'channel': '1', 'source': 'Kick', 'input': 'D6'},
                       {'channel': '2', 'source': 'Snare'})
        self.post_list('events:pull-list', 'pull_list', {'quantity': 4, 'item': 'XLR, 25 ft', 'pulled': 'on'})
        self.assertEqual([str(row) for row in self.event.patch.all()], ['1: Kick', '2: Snare'])
        self.assertEqual([(str(row), row.pulled) for row in self.event.pull_list.all()], [('4 x XLR, 25 ft', True)])
        page = self.client.get(self.page)
        self.assertContains(page, 'Snare')
        self.assertContains(page, 'XLR, 25 ft')

    def test_the_workorder_ends_with_them(self):
        self.user.is_superuser = True
        self.user.save()
        workorder = reverse('events:pdf', args=[self.event.pk]) + '?raw=1'
        self.assertNotContains(self.client.get(workorder), 'Pull list')
        PatchRow.objects.create(event=self.event, channel='2', source='Snare')
        PullItem.objects.create(event=self.event, quantity=4, item='XLR, 25 ft')
        Position.objects.create(event=self.event, role=CrewRole.objects.get(name='A1'))
        self.event.occurrences.create(name='Strike', start=self.event.datetime_end, end=self.event.datetime_end)
        page = self.client.get(workorder)
        for words in ('Snare', 'XLR, 25 ft', 'A1', 'Open', 'Strike'):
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
        PatchRow.objects.create(event=self.event, channel='1', source='Kick')
        PullItem.objects.create(event=self.event, item='Lift', pulled=True)
        EventAttachment.objects.create(event=self.event, link='https://example.com/rider')
        EventAttachment.objects.create(event=self.event, attachment=picture(), type=FileType.objects.get(name='Photo'))
        copy = copying.copy_event(self.event, 7, copying.What(files=True), self.user)
        self.assertEqual((copy.patch.count(), copy.pull_list.get().pulled, copy.attachments.get().link),
                         (1, False, 'https://example.com/rider'))
        self.assertEqual(self.event.patch.count(), 1)
        self.assertFalse(copying.copy_event(self.event, 7, copying.What(), self.user).patch.exists())
