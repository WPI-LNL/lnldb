"""What keeps the site light on slow wifi: compressed pages, and styles and scripts a browser may keep."""
import tempfile

from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from data.middleware import CompressTextMiddleware
from data.storage import HashedStaticStorage


class CompressTextTests(SimpleTestCase):
    def answer(self, response):
        request = RequestFactory().get('/', HTTP_ACCEPT_ENCODING='gzip')
        return CompressTextMiddleware(lambda request: response)(request)

    def test_pages_feeds_and_json_are_compressed(self):
        for kind in ('text/html; charset=utf-8', 'application/json', 'text/calendar', 'application/rss+xml'):
            answer = self.answer(HttpResponse('event ' * 500, content_type=kind))
            self.assertEqual(answer.get('Content-Encoding'), 'gzip', kind)
            self.assertLess(len(answer.content), 1000, kind)

    def test_a_file_goes_as_it_is(self):
        answer = self.answer(FileResponse(ContentFile(b'%PDF' * 500), content_type='application/pdf'))
        self.assertNotIn('Content-Encoding', answer)
        self.assertEqual(b''.join(answer.streaming_content), b'%PDF' * 500)


@override_settings(DEBUG=False)
class HashedStaticTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.storage = HashedStaticStorage(location=folder.name, base_url='/static/')

    def collect(self, **files):
        for name, text in files.items():
            name = name.replace('_', '.')
            self.storage.delete(name)
            self.storage.save(name, ContentFile(text.encode()))
        paths = {name.replace('_', '.'): (self.storage, name.replace('_', '.')) for name in files}
        self.assertFalse([error for *_, error in self.storage.post_process(paths) if isinstance(error, Exception)])

    def test_the_name_changes_with_the_file(self):
        self.collect(lnl_js='one')
        first = self.storage.url('lnl.js')
        self.assertRegex(first, r'^/static/lnl\.[0-9a-f]{12}\.js$')
        self.collect(lnl_js='two')
        self.assertNotEqual(self.storage.url('lnl.js'), first)

    def test_a_file_that_was_never_collected_keeps_its_plain_name(self):
        """ Even when it is on the disk: a made-up hashed name would be a link to nothing. """
        self.storage.save('lnl.js', ContentFile(b'one'))
        self.assertEqual(self.storage.url('lnl.js'), '/static/lnl.js')
        self.assertEqual(self.storage.url('gone.js'), '/static/gone.js')

    def test_stylesheets_lose_their_comments_but_not_a_license(self):
        self.collect(a_css='/*! MIT */ /* why\nthis */ .a { color: red; }')
        with self.storage.open('a.css') as f:
            self.assertEqual(f.read().split(), b'/*! MIT */ .a { color: red; }'.split())
