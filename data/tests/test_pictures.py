"""Pictures put in Markdown: who may upload one, what is kept, and that Markdown shows it."""
import datetime
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from PIL import Image

from data.markdown import render
from data.models import Picture, pictures_in_use
from data.tests.util import ViewTestCase
from events.models import CrewCall


def a_picture():
    out = BytesIO()
    Image.new('RGB', (40, 30), 'red').save(out, 'PNG')
    return SimpleUploadedFile('red.png', out.getvalue(), content_type='image/png')


class PictureTests(ViewTestCase):
    def upload(self, file):
        return self.client.post(reverse('picture-upload'), {'image': file})

    def test_only_a_member_uploads(self):
        self.assertEqual(self.upload(a_picture()).status_code, 403)
        self.user.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.assertEqual(self.upload(SimpleUploadedFile('a.png', b'not a picture')).status_code, 400)
        with mock.patch('data.images.MOST_PIXELS', 100):
            self.assertIn('too many pixels', self.upload(a_picture()).json()['error'])
        address = self.upload(a_picture()).json()['data']['filePath']
        self.assertRegex(address, r'^/db/pictures/[A-Za-z0-9]{32}\.webp$')
        # Anyone with the address sees it, and Markdown shows it as a picture
        self.client.logout()
        response = self.client.get(address)
        self.assertEqual((response.status_code, response['Content-Type']), (200, 'image/webp'))
        self.assertEqual(Image.open(BytesIO(b''.join(response.streaming_content))).format, 'WEBP')
        self.assertIn('<img src="%s"' % address, render('![](%s)' % address))
        self.assertEqual(Picture.objects.get().uploaded_by, self.user)

    def test_an_unknown_picture_is_not_found(self):
        self.assertEqual(self.client.get('/db/pictures/%s.webp' % ('a' * 32)).status_code, 404)
        self.assertEqual(self.client.get('/db/pictures/short.webp').status_code, 404)


class PictureAdminTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def picture(self, days_old=40):
        picture = Picture.objects.create(file=ContentFile(b'x', name='%s.webp' % get_random_string(32)))
        Picture.objects.filter(pk=picture.pk).update(uploaded_on=timezone.now() - datetime.timedelta(days=days_old))
        return picture

    def test_only_old_pictures_no_text_uses_are_deleted(self):
        used, unused, new = self.picture(), self.picture(), self.picture(days_old=1)
        CrewCall.objects.create(title='Example call', intro='![](/db/pictures/%s)' % used.name)
        self.assertEqual(pictures_in_use([used.name, unused.name, new.name]), {used.name})
        page = reverse('admin:data_picture_changelist')
        self.assertOk(self.client.get(page))
        self.client.post(page, {'action': 'delete_unused', '_selected_action': [used.pk, unused.pk, new.pk]})
        self.assertEqual(set(Picture.objects.all()), {used, new})
        self.assertEqual(self.client.get('/db/pictures/%s' % unused.name).status_code, 404)
