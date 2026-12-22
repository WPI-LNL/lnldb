"""Photograph pages of the site in light and dark mode, at desktop and phone width, and report what is wrong with them.

Works on a copy of your database, so nothing it does reaches the real one. Run it from the top of the repository:

    uv run --no-project --python <your virtualenv's python> --with playwright tools/checks/check_page.py db/finance/

or, with Playwright installed in your virtualenv (``pip install playwright``):

    python tools/checks/check_page.py db/finance/ db/events/

Playwright drives the Chrome or Edge already on this machine. Leave out the slash at the start of each path: Git Bash
rewrites an argument that begins with one.

For each page it reports the status code, a redirect, JavaScript errors, files that failed to load, requests to other
sites (which it blocks) and anything that makes a phone scroll sideways. It ends with exit code 1 if it found any.

The pictures go in ``runtime/checks/``. They show whatever is in your database, so never post them when that is real
data. ``--clean`` deletes them.
"""
import argparse
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from scratch import (CHECKS_DIR, HERE, ROOT, CheckError, copy_sqlite, default_database, django_env, last_lines,
                     remove_folder, run_django, scratch_folder, sqlite_url)

SIZES = {'desktop': (1400, 1000), 'phone': (390, 844)}
THEMES = ('light', 'dark')
# Asked for by the site's own analytics tag. Blocked like any other site, but not a problem.
EXPECTED_HOSTS = {'www.google-analytics.com'}
# Longer pages are cut off here. Past this a picture is too tall to read.
MAX_HEIGHT = 4000

# Elements that stick out past the right edge of the screen, leaving out those inside a box that scrolls by itself.
FIND_OVERFLOW = r"""() => {
    const width = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth <= width + 1) return [];
    const scrolls = el => {
        for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
            if (['auto', 'scroll', 'hidden', 'clip'].includes(getComputedStyle(p).overflowX)) return true;
        }
        return false;
    };
    const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '')
        + [...el.classList].slice(0, 3).map(c => '.' + c).join('');
    const found = [...document.body.querySelectorAll('*')]
        .filter(el => el.getBoundingClientRect().right > width + 1 && !scrolls(el)).map(name);
    return [...new Set(found)].slice(0, 5).concat(found.length ? [] : ['(element not found)']);
}"""


def clean_path(path):
    """A page's path with one slash at the start, undoing what Git Bash does to an argument that begins with one."""
    mangled = re.match(r'^[A-Za-z]:[\\/].*?[\\/]Git[\\/](.*)$', path)
    if mangled:
        path = mangled.group(1)
    if '://' in path:
        parts = urlsplit(path)
        path = parts.path + ('?' + parts.query if parts.query else '')
    return '/' + path.lstrip('/')


def arrival_problems(path, landed, status):
    """What is wrong with where a page landed and the status it gave.

    An error preview (/__errors__/404/) is meant to give its own status, and a page that only adds a query to its own
    address (the public calendar adds its date and view) has not sent anyone away."""
    problems = []
    if urlsplit(landed).path != urlsplit(path).path:
        problems.append('Redirected to %s' % landed.split('#')[0])
    preview = re.match(r'^/__errors__/(\d{3})/$', urlsplit(path).path)
    if status >= 400 and not (preview and int(preview.group(1)) == status):
        problems.append('Status %s' % status)
    return problems


def picture_name(path, size, theme):
    """A file name for one picture of one page."""
    return '%s.%s.%s.png' % (re.sub(r'[^A-Za-z0-9]+', '-', path).strip('-') or 'home', size, theme)


def free_port():
    """A port nothing is using, so the check never talks to the developer's own server."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for_server(server, address, log):
    """Wait until the server answers, or stop with the end of its log."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if server.poll() is not None:
            break
        try:
            urllib.request.urlopen(address + '/static/css/lnl-theme.css', timeout=5)
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(0.3)
    raise CheckError('The server did not start:\n' + last_lines(log.read_text(encoding='utf8', errors='replace')))


def stop(server):
    """Stop the server. A virtualenv's Python on Windows is a launcher, so the process it started has to go too."""
    if sys.platform == 'win32':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(server.pid)], capture_output=True)
    else:
        server.terminate()
    server.wait()


def open_browser(playwright):
    """The installed Chrome, or Edge where there is no Chrome, or Playwright's own Chromium."""
    from playwright.sync_api import Error
    for channel in ('chrome', 'msedge', None):
        try:
            return playwright.chromium.launch(channel=channel, headless=True)
        except Error:
            continue
    raise CheckError('No Chrome or Edge found. Install one, or run "playwright install chromium".')


def check_one(context, address, path, picture):
    """Open a page, save its picture and return the problems found on it."""
    from playwright.sync_api import Error
    problems, outside = [], set()
    page = context.new_page()

    def route(request_route):
        url = request_route.request.url
        if url.startswith((address, 'data:', 'blob:')):
            request_route.continue_()
        else:
            outside.add(urlsplit(url).netloc)
            request_route.abort()

    def failed_response(response):
        if response.status >= 400 and response.request.resource_type != 'document':
            problems.append('%s: %s' % (response.status, response.url.replace(address, '')))

    def console(message):
        # The browser also logs each file that failed to load, which failed_response reports by name.
        if message.type == 'error' and not message.text.startswith('Failed to load resource'):
            problems.append('JavaScript: ' + message.text.splitlines()[0])

    page.route('**/*', route)
    page.on('response', failed_response)
    page.on('console', console)
    page.on('pageerror', lambda error: problems.append('JavaScript: ' + str(error).splitlines()[0]))
    try:
        response = page.goto(address + path, wait_until='load', timeout=60000)
        page.wait_for_timeout(1200)  # charts draw themselves in over about a second
        problems[:0] = arrival_problems(path, page.url.replace(address, ''), response.status if response else 200)
        sticking_out = page.evaluate(FIND_OVERFLOW)
        if sticking_out:
            problems.append('Scrolls sideways: ' + ', '.join(sticking_out))
        height = page.evaluate('document.documentElement.scrollHeight')
        width = page.viewport_size['width']
        page.screenshot(path=picture, full_page=True,
                        clip={'x': 0, 'y': 0, 'width': width, 'height': min(height, MAX_HEIGHT)})
    except Error as error:
        problems.append('Could not be opened: ' + str(error).splitlines()[0])
    finally:
        page.close()
    outside -= EXPECTED_HOSTS
    if outside:
        problems.append('Asks other sites for files: ' + ', '.join(sorted(outside)))
    return list(dict.fromkeys(problems))


def check_pages(address, cookie, options, out):
    """Check every page at every size and theme. Returns whether all of them were clean."""
    from playwright.sync_api import sync_playwright
    clean = True
    with sync_playwright() as playwright:
        browser = open_browser(playwright)
        for size in options.size:
            width, height = SIZES[size]
            for theme in options.theme:
                # Theme "auto", the site's default, follows the browser's color scheme.
                context = browser.new_context(viewport={'width': width, 'height': height}, color_scheme=theme,
                                              has_touch=size == 'phone', is_mobile=size == 'phone')
                if cookie:
                    context.add_cookies([{**cookie, 'url': address}])
                for path in options.paths:
                    picture = out / picture_name(path, size, theme)
                    problems = check_one(context, address, path, picture)
                    clean = clean and not problems
                    print('%-7s %s  %s, %s' % ('PROBLEM' if problems else 'ok', path, size, theme))
                    for problem in problems:
                        print('          ' + problem)
                    sys.stdout.flush()
                context.close()
        browser.close()
    return clean


def copy_public_pictures(folder):
    """Copy the posters and officer photos into the scratch folder's media, so pages that show them can be checked.
    Only those two folders: the rest of the media folder can hold private files."""
    import shutil
    # shortcut: assumes the default MEDIA_ROOT (runtime/media); read the setting if someone moves it.
    media = ROOT / 'runtime' / 'media'
    for name in ('films', 'officers'):
        if (media / name).is_dir():
            shutil.copytree(media / name, folder / 'media' / name)


def run(options):
    """Copy the database, serve the copy and check the pages. Returns the exit code."""
    source = options.db or default_database()
    if not source:
        raise CheckError('There is no runtime/lnldb.db to copy. Make one (see docs/develop/dev-data.rst) or pass --db.')
    out = CHECKS_DIR / datetime.now().strftime('pages-%Y%m%d-%H%M%S')
    with scratch_folder() as folder:
        database = folder / 'copy.db'
        copy_sqlite(source, database)
        copy_public_pictures(folder)
        env = django_env(folder, sqlite_url(database))
        ready = run_django([HERE / 'page_session.py', options.user], env)
        if ready.returncode:
            raise CheckError('The copy of the database could not be made ready:\n' + last_lines(ready.stderr))
        session = json.loads(ready.stdout.strip().splitlines()[-1])
        print('Checking a copy of %s, signed in as %s.' % (source, session['user']))

        address = 'http://127.0.0.1:%d' % free_port()
        log = folder / 'server.log'
        with open(log, 'w', encoding='utf8') as log_file:
            server = subprocess.Popen(
                [sys.executable, 'manage.py', 'runserver', '--noreload', '--settings=scratch_settings',
                 address.split('//')[1]], cwd=ROOT, env=env, stdout=log_file, stderr=subprocess.STDOUT)
            try:
                wait_for_server(server, address, log)
                out.mkdir(parents=True)
                clean = check_pages(address, session['cookie'], options, out)
            finally:
                stop(server)
        tracebacks = log.read_text(encoding='utf8', errors='replace').split('Traceback (most recent call last):')[1:]
        if tracebacks:
            print('\nThe last error in the server log:\nTraceback (most recent call last):'
                  + '\n'.join(tracebacks[-1].splitlines()[:40]))
    print('\nPictures: %s' % out)
    print('They show what is in your database. Delete them with --clean when you are done.')
    return 0 if clean else 1


def main():
    """Read the command line and run."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('paths', nargs='*', help='pages to check, such as db/finance/')
    parser.add_argument('--as', dest='user', default='', metavar='USERNAME',
                        help='who to sign in as, or "anonymous". The first superuser unless given')
    parser.add_argument('--size', action='append', choices=list(SIZES), help='only this size')
    parser.add_argument('--theme', action='append', choices=THEMES, help='only this theme')
    parser.add_argument('--db', type=Path, help='the SQLite file to copy, in place of runtime/lnldb.db')
    parser.add_argument('--clean', action='store_true', help='delete everything earlier checks left, and stop')
    options = parser.parse_args()
    if options.clean:
        remove_folder(CHECKS_DIR)
        return 0
    if not options.paths:
        parser.error('name at least one page')
    options.paths = list(dict.fromkeys(map(clean_path, options.paths)))
    options.size = options.size or list(SIZES)
    options.theme = options.theme or list(THEMES)
    try:
        import playwright  # noqa: F401
    except ImportError:
        raise CheckError('Playwright is not installed. See the top of this file for the command that brings it along.') from None
    return run(options)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except CheckError as error:
        sys.exit(str(error))
