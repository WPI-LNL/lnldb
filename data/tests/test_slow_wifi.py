"""What keeps the site light on slow wifi: compressed pages, styles and scripts a browser may keep, and pages fetched
ahead that are dropped once something is saved."""
import tempfile
from unittest import mock

from django.conf import settings
from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from data.middleware import CompressTextMiddleware, DropFetchedAheadMiddleware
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


class FetchedAheadTests(SimpleTestCase):
    """ Chrome keeps a page it fetched ahead for minutes. It was checked in Chrome that this header makes it ask again. """

    def answer(self, method):
        request = getattr(RequestFactory(), method)('/')
        return DropFetchedAheadMiddleware(lambda request: HttpResponse('done'))(request)

    def test_a_save_drops_the_pages_fetched_ahead(self):
        self.assertEqual(self.answer('post')['Clear-Site-Data'], '"prefetchCache"')

    def test_opening_a_page_drops_nothing(self):
        self.assertNotIn('Clear-Site-Data', self.answer('get'))

    def test_every_answer_goes_through_it(self):
        self.assertIn('data.middleware.DropFetchedAheadMiddleware', settings.MIDDLEWARE)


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

    def test_an_address_is_worked_out_once(self):
        """ A page names about thirty files. With DEBUG on the plain name still comes, whatever was kept. """
        self.collect(lnl_js='one')
        first = self.storage.url('lnl.js')
        with mock.patch.object(HashedStaticStorage, 'stored_name', side_effect=AssertionError('asked again')):
            self.assertEqual(self.storage.url('lnl.js'), first)
        with override_settings(DEBUG=True):
            self.assertEqual(self.storage.url('lnl.js'), '/static/lnl.js')

    def test_a_file_that_was_never_collected_keeps_its_plain_name(self):
        """ Even when it is on the disk: a made-up hashed name would be a link to nothing. """
        self.storage.save('lnl.js', ContentFile(b'one'))
        self.assertEqual(self.storage.url('lnl.js'), '/static/lnl.js')
        self.assertEqual(self.storage.url('gone.js'), '/static/gone.js')

    def test_stylesheets_lose_their_comments_but_not_a_license(self):
        self.collect(a_css='/*! MIT */ /* why\nthis */ .a { color: red; }')
        with self.storage.open('a.css') as f:
            self.assertEqual(f.read().split(), b'/*! MIT */ .a { color: red; }'.split())
