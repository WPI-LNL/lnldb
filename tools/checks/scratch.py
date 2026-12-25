"""Scratch databases for the checks in this folder.

A check never runs against a database anyone works in. It makes a folder under ``runtime/checks/``, copies the
database into it, and runs Django on the copy with ``scratch_settings``, which refuses any other database. The folder
is deleted when the check ends. ``runtime/`` is ignored by git, which matters because a copy may hold real data.

Standard library only, so a script can import this before Django is set up.
"""
import contextlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CHECKS_DIR = ROOT / 'runtime' / 'checks'

# A file with this name marks a folder these tools made. scratch_settings opens no SQLite file outside one.
MARKER = '.lnl-scratch'
# Every MySQL database these tools make starts with this, and scratch_settings opens no other.
MYSQL_PREFIX = 'lnldb_check_'

# Settings that let the site reach something outside this machine. A check runs with all of them empty. Variables
# that are set, even to nothing, win over the .env file.
OUTSIDE_SERVICES = (
    'SENTRY_DSN', 'SNIPE_URL', 'SNIPE_API_KEY', 'EMAIL_URL', 'WPI_SMTP_USERNAME', 'SENDGRID_USERNAME',
    'MAILGUN_SMTP_LOGIN', 'GRAPH_API_AUTHORITY', 'GRAPH_API_CLIENT_ID', 'GRAPH_API_SECRET', 'GRAPH_API_ENDPOINT',
    'SLACK_BOT_TOKEN', 'SLACK_SIGNING_SECRET',
    # Uploads would go to the bucket, a page's browser to Google or to the login picture's site, and the wizard to WPI
    'AWS_ACCESS_KEY_ID', 'GA_ID', 'LOGIN_BACKGROUND', 'STUDENT_AUTO_ID',
)


class CheckError(Exception):
    """Something the person running the check has to fix. Shown as a message, with no traceback."""


def git(*args, cwd=ROOT):
    """What a git command prints."""
    result = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf8')
    if result.returncode:
        raise CheckError('git %s failed: %s' % (' '.join(args), result.stderr.strip()))
    return result.stdout


def default_database():
    """The developer's own database: this checkout's, or the main checkout's when this is a worktree without one."""
    main = Path(git('rev-parse', '--path-format=absolute', '--git-common-dir').strip()).parent
    for root in (ROOT, main):
        path = root / 'runtime' / 'lnldb.db'
        if path.exists() and path.stat().st_size:
            return path
    return None


@contextlib.contextmanager
def scratch_folder():
    """A marked folder under runtime/checks/, deleted afterwards."""
    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='work-', dir=CHECKS_DIR))
    (folder / MARKER).touch()
    try:
        yield folder
    finally:
        remove_folder(folder)


def remove_folder(folder):
    """Delete a folder, waiting a little for Windows to let go of files a stopped process had open.

    Windows also keeps an empty folder while another program, such as an editor, is watching it. That is left alone.
    """
    # A script that ran Django itself, not in a process of its own, still has the copy open. Windows deletes no open
    # file, so the copy was left behind after ten seconds of trying.
    if 'django.db' in sys.modules:
        sys.modules['django.db'].connections.close_all()
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not any(path.is_file() for path in folder.rglob('*')):
            return
        time.sleep(0.5)
    print('Could not delete %s. It may hold real data, so delete it by hand.' % folder, file=sys.stderr)


def copy_sqlite(source, target):
    """Copy a SQLite database. The source is opened read-only and may be in use."""
    source = Path(source).resolve()
    if not source.is_file():
        raise CheckError('There is no database at %s.' % source)
    reader = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    writer = sqlite3.connect(target)
    try:
        reader.backup(writer)
    except sqlite3.DatabaseError as error:
        raise CheckError('%s could not be read as a SQLite database: %s' % (source, error)) from error
    finally:
        reader.close()
        writer.close()


def sqlite_url(path):
    """The DATABASE_URL for a SQLite file."""
    return 'sqlite:///' + Path(path).resolve().as_posix()


def django_env(folder, database_url, code_root=ROOT):
    """The environment for a process that runs Django on a scratch database."""
    env = dict(os.environ)
    env.update({name: '' for name in OUTSIDE_SERVICES})
    env.update({
        'DJANGO_SETTINGS_MODULE': 'scratch_settings',
        'LNL_SCRATCH_FOLDER': str(folder),
        # lnldb.settings reads this too, so even a command that ignores scratch_settings lands on the copy.
        'DATABASE_URL': database_url,
        'DEBUG': 'True',
        'SAML2_ENABLED': 'False',
        'PYTHONUTF8': '1',
        'PYTHONPATH': os.pathsep.join([str(code_root), str(HERE)]),
    })
    return env


def run_django(args, env, code_root=ROOT):
    """Run a Python script on a scratch database and return the finished process."""
    return subprocess.run([sys.executable, *map(str, args)], cwd=code_root, env=env, capture_output=True, text=True,
                          encoding='utf8', errors='replace')


def last_lines(text, count=15):
    """The end of a process's output, for an error message."""
    return '\n'.join(text.strip().splitlines()[-count:])


def is_scratch(engine, name, folder):
    """Whether a database is one these tools made. Anything else must not be opened."""
    if 'mysql' in engine:
        return re.match(MYSQL_PREFIX + r'\w+$', str(name)) is not None
    if 'sqlite' not in engine or not folder:
        return False
    folder, path = Path(folder).resolve(), Path(name).resolve()
    return (folder / MARKER).is_file() and path.parent == folder
