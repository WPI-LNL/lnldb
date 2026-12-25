"""What the settings print when a command starts (``lnldb/settings.py``)."""
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


class NoticeTests(SimpleTestCase):
    def printed(self, debug):
        """What starting ``manage.py`` writes beside its answer, with these settings and none that send anything."""
        env = dict(os.environ, DEBUG=debug, SECRET_KEY='only for this test', DATABASE_URL='sqlite://:memory:', SENTRY_DSN='',
                   EMAIL_URL='', WPI_SMTP_USERNAME='', SENDGRID_USERNAME='', MAILGUN_SMTP_LOGIN='', AWS_ACCESS_KEY_ID='')
        ran = subprocess.run([sys.executable, 'manage.py', 'version'], cwd=Path(__file__).parents[2], env=env,
                             capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stderr

    def test_a_server_prints_nothing(self):
        """Cron mails whatever a scheduled run prints, so every line here would be a mail every 15 minutes."""
        self.assertEqual(self.printed('False'), '')

    def test_a_developer_is_told(self):
        printed = self.printed('True')
        self.assertIn('using local storage for a file store', printed)
        self.assertIn('using console as an email server', printed)
