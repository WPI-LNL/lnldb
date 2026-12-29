"""``collectstatic`` with the server's storage (``data.storage.HashedStaticStorage``), as a release runs it."""
import os
import tempfile

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings


class CollectStaticTests(SimpleTestCase):
    def test_every_stylesheet_has_its_content_and_loses_its_comments(self):
        """Working out a file's hashed name reads it to its end; a stylesheet saved from there came out empty."""
        storages = {**settings.STORAGES, 'staticfiles': {'BACKEND': 'data.storage.HashedStaticStorage'}}
        with tempfile.TemporaryDirectory() as root, override_settings(STATIC_ROOT=root, DEBUG=False, STORAGES=storages):
            call_command('collectstatic', interactive=False, verbosity=0)
            sheets = [os.path.join(folder, name) for folder, _, names in os.walk(root)
                      for name in names if name.endswith('.css')]
            self.assertTrue(sheets)
            self.assertEqual([path for path in sheets if os.path.getsize(path) == 0], [])
            hashed = [path for path in sheets if os.path.basename(path).count('.') == 2]
            theme = next(path for path in hashed if os.path.basename(path).startswith('lnl-theme.'))
            with open(theme, encoding='utf-8') as handle:
                css = handle.read()
            self.assertIn('--lnl-', css)
            self.assertNotIn('/* ', css)
