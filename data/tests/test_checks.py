"""Tests for the parts of tools/checks that keep it away from real databases, and that read migrations and paths."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

# The checks are scripts, not a package, and find each other the same way.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'checks'))

import check_migration  # noqa: E402
import check_page  # noqa: E402
import scratch  # noqa: E402

SQLITE = 'django.db.backends.sqlite3'
MYSQL = 'django.db.backends.mysql'


class ScratchDatabaseTests(SimpleTestCase):
    """Only a database the checks made may be opened."""

    def test_sqlite_file_must_be_in_a_marked_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'copy.db')
            self.assertFalse(scratch.is_scratch(SQLITE, path, folder))
            Path(folder, scratch.MARKER).touch()
            self.assertTrue(scratch.is_scratch(SQLITE, path, folder))
            self.assertFalse(scratch.is_scratch(SQLITE, scratch.ROOT / 'runtime' / 'lnldb.db', folder))
            self.assertFalse(scratch.is_scratch(SQLITE, path, ''))

    def test_mysql_database_must_have_our_prefix(self):
        self.assertTrue(scratch.is_scratch(MYSQL, 'lnldb_check_1a2b', ''))
        for name in ('lnldb', 'lnldb2012', 'lnldb_check_', 'x_lnldb_check_1a'):
            self.assertFalse(scratch.is_scratch(MYSQL, name, ''), name)

    def test_a_script_that_ran_django_itself_lets_go_of_its_copy(self):
        """ Windows deletes no open file, so the copy, which may hold real data, was left behind. """
        with tempfile.TemporaryDirectory() as folder, mock.patch('django.db.connections.close_all') as let_go:
            Path(folder, 'work').mkdir()
            Path(folder, 'work', 'copy.db').touch()
            scratch.remove_folder(Path(folder, 'work'))
            self.assertFalse(Path(folder, 'work').exists())
        let_go.assert_called_once_with()

    def test_nothing_outside_is_reachable(self):
        env = scratch.django_env('folder', 'sqlite:///x.db')
        self.assertEqual({env[name] for name in scratch.OUTSIDE_SERVICES}, {''})

    def test_a_check_keeps_its_files_and_pages_on_this_machine(self):
        """Whatever a developer's environment or .env names: no bucket, no outside script, picture or directory."""
        theirs = {'AWS_ACCESS_KEY_ID': 'a-key', 'AWS_SECRET_ACCESS_KEY': 'a-secret',
                  'AWS_STORAGE_BUCKET_NAME': 'a-bucket', 'AWS_S3_REGION_NAME': 'us-east-1', 'GA_ID': 'UA-0',
                  'LOGIN_BACKGROUND': 'https://example.com/a.jpg', 'STUDENT_AUTO_ID': 'True'}
        with mock.patch.dict(os.environ, theirs):
            env = scratch.django_env('folder', 'sqlite:///x.db')
        show = ('from lnldb import settings as s; '
                'print([[s.STORAGES[k]["BACKEND"] for k in ("default", "private")], '
                '[bool(s.GA_ID), bool(s.LOGIN_BACKGROUND), s.SYNC_STUDENT_ID]])')
        loaded = subprocess.run([sys.executable, '-c', show], env=env, cwd=scratch.ROOT, capture_output=True, text=True)
        self.assertEqual(loaded.stdout.strip(), str([
            ['django.core.files.storage.FileSystemStorage', 'data.storage.PrivateStorage'], [False, False, False]]),
            loaded.stderr)


class CheckMigrationTests(SimpleTestCase):
    """Telling a real edit to a migration from a reworded comment."""

    def test_comments_and_docstrings_are_not_edits(self):
        before = '"""Old."""\ndef f():\n    """Old."""\n    return 1\n'
        self.assertEqual(check_migration.code_only(before),
                         check_migration.code_only('"""New."""\ndef f():\n    # new\n    return 1\n'))
        self.assertNotEqual(check_migration.code_only(before),
                            check_migration.code_only(before.replace('return 1', 'return 2')))

    def test_migration_names_from_paths_and_short_names(self):
        self.assertEqual(check_migration.migration_name('finance/migrations/0001_initial.py'), 'finance.0001_initial')
        self.assertIsNone(check_migration.migration_name('finance/migrations/__init__.py'))
        self.assertEqual(check_migration.full_names(['a.0001'], ['a.0001_x', 'a.0002_y']), ['a.0001_x'])
        with self.assertRaises(scratch.CheckError):
            check_migration.full_names(['a.0003'], ['a.0001_x'])


class CheckPageTests(SimpleTestCase):
    """Reading a page's path however the shell passed it."""

    def test_a_page_path_is_read_however_the_shell_passed_it(self):
        for given in ('db/finance/?fy=26', '/db/finance/?fy=26', 'C:/Program Files/Git/db/finance/?fy=26',
                      'http://127.0.0.1:8000/db/finance/?fy=26'):
            self.assertEqual(check_page.clean_path(given), '/db/finance/?fy=26')

    def test_an_error_preview_and_a_page_that_adds_its_own_query_are_clean(self):
        clean = check_page.arrival_problems
        self.assertEqual(clean('/__errors__/404/', '/__errors__/404/', 404), [])
        self.assertEqual(clean('/list/', '/list/?date=2030-01-01&calview=month', 200), [])
        self.assertEqual(clean('/db/events/#crew', '/db/events/', 200), [])
        self.assertEqual(clean('/__errors__/404/', '/__errors__/404/', 500), ['Status 500'])
        self.assertEqual(clean('/db/nothing/', '/db/nothing/', 404), ['Status 404'])
        self.assertEqual(clean('/db/finance/', '/accounts/login/?next=/db/finance/', 200),
                         ['Redirected to /accounts/login/?next=/db/finance/'])
