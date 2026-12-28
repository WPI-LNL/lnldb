"""Django settings for the LNLDB.

Most values come from the environment or a ``.env`` file at the repository root (django-environ). A
``local_settings.py`` beside this file, if there is one, runs last and can change anything. ``manage.py`` always uses
this module; to point a command elsewhere, pass ``--settings=<module>``.
"""

import atexit
import hashlib
import importlib.util
import logging
import os
import re
import shutil
import sys
import tempfile

import environ
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse, NoReverseMatch

from lnldb.release import git_sha


def here(*x):
    """A path inside ``lnldb/``."""
    return os.path.abspath(os.path.join(os.path.abspath(os.path.dirname(__file__)), *x))


def from_root(*x):
    """A path inside the repository root."""
    return here('..', *x)


def from_runtime(*x):
    """A path inside ``runtime/`` (uploads, collected static files)."""
    return here(from_root('runtime'), *x)


env = environ.Env()
env.read_env(from_root(".env"))
# What a developer should know about these settings, printed at the end of this file with DEBUG on. On a server nothing
# is printed, because cron mails whatever a scheduled run prints.
notices = []

GIT_RELEASE = env.str("SOURCE_VERSION", None)
if GIT_RELEASE is None:
    GIT_RELEASE = git_sha(from_root('.')) or "unknown build"

# Error reports go to Sentry when SENTRY_DSN is set. The Django integration turns itself on
# and reports unhandled errors with the signed-in user, what the form sent and the values the code
# held (docs/develop/deploy.rst says what that means for who may open the Sentry project); the
# logging integration also reports anything logged at ERROR or above.
SENTRY_DSN = env.str("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        release=GIT_RELEASE,
        integrations=[LoggingIntegration(event_level=logging.ERROR)],
    )

SNIPE_URL = env.str('SNIPE_URL', '')
SNIPE_API_KEY = env.str('SNIPE_API_KEY', '')

TESTING = sys.argv[1:2] == ['test']
if TESTING:
    # The real hasher takes over a second a password, and the test factories set one for every user they make.
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
    # Pages refused or not found on purpose log a warning each, thousands a run. Switched off here, once, so every test
    # runs alike whatever ran before it; a test that checks a warning turns them on again for itself
    # (data/tests/test_form_sections.py).
    logging.disable(logging.WARNING)

DEBUG = env.bool("DEBUG", default=True)

SAML2_ENABLED = env.bool('SAML2_ENABLED', default=False)

# Where error emails go, and the API's contact. It stays here because both have to work without the database. Pages say to
# write to the address in Club details ({% webmaster_email %}), which started as this one. 500.html, which is drawn without
# tags or context, writes it out.
WEBMASTER_EMAIL = 'lnl-w@wpi.edu'

ADMINS = (
    ('LNL Webmaster', WEBMASTER_EMAIL),
)

MANAGERS = ADMINS

# The first host is used to build full links (calendar feeds, some emails), so keep lnl.wpi.edu first in production.
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[]) + ['lnl.wpi.edu', '127.0.0.1', 'localhost', 'users.wpi.edu',
                                                         'userweb.wpi.edu']
INTERNAL_IPS = ['127.0.0.1']

# Seconds to wait for a mail server that stops answering, so it can't hold up a page or the scheduled jobs.
EMAIL_TIMEOUT = env.int('EMAIL_TIMEOUT', 20)
if env.str('EMAIL_URL', ""):
    vars().update(env.email_url("EMAIL_URL"))
elif env.str("WPI_SMTP_USERNAME", ""):
    EMAIL_HOST = 'smtp.office365.com'
    EMAIL_HOST_USER = env.str("WPI_SMTP_USERNAME")
    EMAIL_HOST_PASSWORD = env.str("WPI_SMTP_PASSWORD")
    EMAIL_PORT = 587
    EMAIL_USE_TLS = True
elif env.str("SENDGRID_USERNAME", ""):
    EMAIL_HOST = 'smtp.sendgrid.net'
    EMAIL_HOST_USER = env.str("SENDGRID_USERNAME")
    EMAIL_HOST_PASSWORD = env.str("SENDGRID_PASSWORD")
    EMAIL_PORT = 587
    EMAIL_USE_TLS = True
elif env.str("MAILGUN_SMTP_LOGIN", ""):
    EMAIL_HOST = env.str("MAILGUN_SMTP_SERVER")
    EMAIL_HOST_USER = env.str("MAILGUN_SMTP_LOGIN")
    EMAIL_HOST_PASSWORD = env.str("MAILGUN_SMTP_PASSWORD")
    EMAIL_PORT = env.int("MAILGUN_SMTP_PORT")
    EMAIL_USE_TLS = True
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
    notices.append("Warning: using console as an email server.")

DATABASES = {
    'default': env.db(default="sqlite:///" + from_runtime('lnldb.db'))
}
# SQLite's test database lives in memory, so --keepdb would have nothing to keep. With --keepdb it goes in a file
# instead, and later runs skip the minute of migrations. Without --keepdb, tests run in memory as before.
# The name has to be default.sqlite3 in the folder tests run from: on Windows each parallel worker loads its copy from
# default_<n>.sqlite3 there, whatever the database is called, and copies of default.sqlite3 get exactly those names.
if TESTING and '--keepdb' in sys.argv and DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3':
    DATABASES['default']['TEST'] = {'NAME': 'default.sqlite3'}
TEST_RUNNER = 'data.test_runner.TestRunner'
# The default is for development only: at the end of this file, a site with DEBUG off refuses to start with it.
SECRET_KEY = env.str("SECRET_KEY", "I am insecure.")
# Where the scheduled jobs keep their lock file (data/jobs.py). Only the site's own account should be able to write here.
JOBS_LOCK_DIR = env.str("JOBS_LOCK_DIR", from_runtime())

GRAPH_API_AUTHORITY = env.str('GRAPH_API_AUTHORITY', '')
GRAPH_API_CLIENT_ID = env.str('GRAPH_API_CLIENT_ID', '')
GRAPH_API_SCOPE = env.str('GRAPH_API_SCOPE', '')
GRAPH_API_SECRET = env.str('GRAPH_API_SECRET', '')
GRAPH_API_ENDPOINT = env.str('GRAPH_API_ENDPOINT', '')

SLACK_TOKEN = env.str('SLACK_BOT_TOKEN', None)

# Slack signs each request it sends to /slack/events/ with the app's signing secret. Requests that don't verify are
# refused, and so is every request while this is not set (slack.api.handle_event).
SLACK_SIGNING_SECRET = env.str('SLACK_SIGNING_SECRET', '')

# Whether the Slack bot joins each new channel as it is made.
SLACK_AUTO_JOIN = env.bool('SLACK_AUTO_JOIN', default=False)

# The exec channel, which officers join and leave with their position.
SLACK_TARGET_EXEC = env.str('SLACK_TARGET_EXEC', None)


SAML2_AUTH = {
    'METADATA_AUTO_CONF_URL': env.str('SAML2_IDP_METADATA_URL', 'https://example.com'),
    'DEFAULT_NEXT_URL': '/db/',
    'CREATE_USER': True,
    'NEW_USER_PROFILE': {
        'USER_GROUPS': [],
        'ACTIVE_STATUS': True,
        'STAFF_STATUS': False,
        'SUPERUSER_STATUS': False,
    },
    'ATTRIBUTES_MAP': {
        'email': 'emailAddress',
        'username': 'username',
        'first_name': 'givenName',
        'last_name': 'surname',
    },
    'ENTITY_ID': 'https://{}/saml2_auth/acs/'.format(ALLOWED_HOSTS[0]),
    'NAME_ID_FORMAT': 'urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified',
    'USE_JWT': False,
    'AUTHN_REQUESTS_SIGNED': False,
    'LOGOUT_REQUESTS_SIGNED': False,
    # Microsoft signs the assertion (who is signing in) and leaves the response around it unsigned. If WPI's setup ever
    # signs only the response, swap the two in .env. One of them is always on: see the end of this file.
    'WANT_ASSERTIONS_SIGNED': env.bool('SAML2_WANT_ASSERTIONS_SIGNED', True),
    'WANT_RESPONSE_SIGNED': env.bool('SAML2_WANT_RESPONSE_SIGNED', False),
    'TOKEN_REQUIRED': False,
    # Fills in a new account's WPI ID from the directory, once (accounts.graph.fill_wpi_id)
    'TRIGGER': {'CREATE_USER': 'accounts.graph.fill_wpi_id'},
}

LOGIN_BACKGROUND = env.str('LOGIN_BACKGROUND', None)
# Only the first value of the link in Club details (data.ClubDetails), copied there by migration data/0032. Change it there.
REPEATER_GUIDELINES_URL = env.str('REPEATER_GUIDELINES_URL', 'https://wiki.lnl.wpi.edu/policies/radios')

# Database options that are always the same, so they aren't environment variables.
for key in DATABASES:
    db = DATABASES[key]
    # Keep connections open for 30 seconds between requests.
    db['CONN_MAX_AGE'] = 30

    # MySQL: strict mode, and full Unicode (utf8mb4) so names with any character save.
    if db['ENGINE'] == 'django.db.backends.mysql':
        db.setdefault('OPTIONS', {}).update({
            'sql_mode': 'TRADITIONAL',
            'charset': 'utf8mb4',
            'init_command': 'SET NAMES utf8mb4'
        })

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

# In the database only, so signing out ends a session in every process: the cache below is one per process.
SESSION_ENGINE = 'django.contrib.sessions.backends.db'

# Times are shown and typed in this zone; the database keeps them in UTC.
TIME_ZONE = 'America/New_York'

LANGUAGE_CODE = 'en-us'

SITE_ID = 1

# The site is in English only, so nothing is translated.
USE_I18N = False

# How dates and times are written, and what a typed one may look like (lnldb/formats/en/formats.py).
FORMAT_MODULE_PATH = ['lnldb.formats']

USE_TZ = True

# Where uploaded files go, and how static files are named (data/storage.py).
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    # Tests use the plain names, whatever collectstatic has left in this machine's runtime folder.
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage' if TESTING else
                    'data.storage.HashedStaticStorage'},
}
if env.str("AWS_ACCESS_KEY_ID", ""):
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'}
    # django-storages reads these four by name.
    AWS_ACCESS_KEY_ID = env.str('AWS_ACCESS_KEY_ID')
    AWS_SECRET_ACCESS_KEY = env.str('AWS_SECRET_ACCESS_KEY')
    AWS_STORAGE_BUCKET_NAME = env.str('AWS_STORAGE_BUCKET_NAME')
    AWS_S3_REGION_NAME = env.str("AWS_S3_REGION_NAME")
    # Links into the bucket are signed and expire, and private files are never linked at all (data/storage.py).
    STORAGES['private'] = STORAGES['default']
    PRIVATE_MEDIA_ROOT = ''
else:
    # The public uploads: film posters and officers' photos.
    notices.append("Warning: using local storage for a file store")
    MEDIA_ROOT = env.str("MEDIA_ROOT", from_runtime('media/'))
    MEDIA_URL = '/media/'
    # Files only some people may open: attachments, receipts, uploaded exports (data/storage.py). On a server this must
    # be a folder the web server doesn't serve. Left empty, they go in MEDIA_ROOT; `check --deploy` warns about that.
    PRIVATE_MEDIA_ROOT = env.str("PRIVATE_MEDIA_ROOT", "")
    STORAGES['private'] = {'BACKEND': 'data.storage.PrivateStorage'}

if TESTING:
    # Tests upload files, and some delete them: never in the folders a developer's own are in.
    MEDIA_ROOT, PRIVATE_MEDIA_ROOT = tempfile.mkdtemp(prefix='lnldb-test-media-'), ''
    atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)
    # The jobs' lock too: every test run names its lock file alike, so two runs at once would stop each other's jobs.
    JOBS_LOCK_DIR = os.path.join(MEDIA_ROOT, 'locks')

# The folder collectstatic fills and the web server serves. Edit the files in static/ instead, never here.
STATIC_ROOT = env.str("STATIC_ROOT", from_runtime('static'))

STATIC_URL = '/static/'

# Our own styles, scripts and pictures.
STATICFILES_DIRS = (
    from_root("static"),
)
FILE_UPLOAD_PERMISSIONS = 0o644
# Django refuses a form of more than 1000 fields with a bare 400, and everything
# typed on the page is lost. A budget's form sends about eleven fields a line and
# a budget can run past a hundred lines, so the limit has to clear that comfortably.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000

# The folder above, and each installed app's own static/ (the admin's, the form widgets').
STATICFILES_FINDERS = (
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
)

# A template is read and parsed once, then kept, with DEBUG on as well: a page includes dozens of them, and parsing them
# again for every request was a third of an event page's time on a dev server. runserver lets go of them when a
# template is saved, so an edit still shows at the next reload (with --noreload it needs a restart).
_tmpl_loaders = [('django.template.loaders.cached.Loader', [
    'django.template.loaders.filesystem.Loader',
    'django.template.loaders.app_directories.Loader',
])]

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [from_root("site_tmpl"), ],
    'OPTIONS': {
        'loaders': _tmpl_loaders,
        'context_processors': [
            'django.template.context_processors.debug',
            'django.template.context_processors.request',
            'django.contrib.auth.context_processors.auth',
            'django.contrib.messages.context_processors.messages',
            'django.template.context_processors.static',
            'django.template.context_processors.media',
            'data.context_processors.flags',
            'data.context_processors.revision',
            'data.context_processors.analytics',
            'data.navigation.shell',
        ],
        # The |markdown filter is ours, which cleans the HTML (data/markdown.py), under the name templates load.
        'libraries': {'markdown_deux_tags': 'data.markdown'},
        'debug': DEBUG
    },
}]

FORM_RENDERER = 'django.forms.renderers.TemplatesSetting'

# The debug toolbar is a development tool: it loads only where it is installed
# (requirements.txt, not requirements_server.txt), DEBUG is on and DEBUG_TOOLBAR=1 asks for it.
# It is off unless asked for because it makes every page take two to three times as long.
USE_DEBUG_TOOLBAR = (DEBUG and env.bool('DEBUG_TOOLBAR', default=False)
                     and importlib.util.find_spec('debug_toolbar') is not None)
DEBUG_TOOLBAR_CONFIG = {
    'SHOW_TOOLBAR_CALLBACK': lambda x: DEBUG and x.META['SERVER_NAME'] != "testserver",
    'IS_RUNNING_TESTS': False
}
DEBUG_TOOLBAR_MIDDLEWARE = ('debug_toolbar.middleware.DebugToolbarMiddleware',) if USE_DEBUG_TOOLBAR else tuple()

USE_WHITENOISE = env.bool("USE_WHITENOISE", default=False)
WN_MIDDLEWARE = ('whitenoise.middleware.WhiteNoiseMiddleware',) if USE_WHITENOISE else tuple()
MIDDLEWARE = (
                 'data.middleware.CompressTextMiddleware',  # first, so it packs what every other one has done
                 'data.middleware.DropFetchedAheadMiddleware',
                 'django.middleware.security.SecurityMiddleware',
                 'django.middleware.common.CommonMiddleware',
             ) + WN_MIDDLEWARE + (
                 'django.contrib.sessions.middleware.SessionMiddleware',
                 'django.middleware.csrf.CsrfViewMiddleware',
                 'watson.middleware.SearchContextMiddleware',
                 'data.middleware.UndoFailedRevisionMiddleware',
                 'django.contrib.auth.middleware.AuthenticationMiddleware',
                 'django.contrib.messages.middleware.MessageMiddleware',
                 'django.middleware.clickjacking.XFrameOptionsMiddleware',
             ) + DEBUG_TOOLBAR_MIDDLEWARE + (
                 'data.middleware.SwappableRedirectMiddleware',
                 'data.middleware.HttpResponseNotAllowedMiddleware',
                 'hijack.middleware.HijackUserMiddleware',
             )

# The email previews show LNLDB's own pages in a frame. No other site may.
X_FRAME_OPTIONS = 'SAMEORIGIN'

ROOT_URLCONF = 'lnldb.urls'

# What runserver runs. The server loads passenger_wsgi.py instead.
WSGI_APPLICATION = 'lnldb.wsgi.application'

INSTALLED_APPS = (
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.sites',
    'django.contrib.redirects',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'lnldb.apps.LNLAdminConfig',
    'django.forms',
    'django_extensions',

    'accounts',
    'events',
    'inventory',
    'data',
    'projection',
    'finance',
    'analytics',
    'pages',
    'meetings',
    'emails',
    'members',
    'access',
    'mptt',
    'devices',
    'api',
    'slack',
    'spotify',
    'pdfs',

    'crispy_forms',
    'crispy_bootstrap5',
    'formtools',
    'multiselectfield',
    'ajax_select',
    'watson',
    'permission',
    'reversion',
    'hijack',
    'easymde',
    'polymorphic',
    'jchart',
    'rest_framework',
    'rest_framework.authtoken',
    'drf_spectacular',
    'django.contrib.humanize'
)
if SAML2_ENABLED:
    INSTALLED_APPS += ('django_saml2_auth',)
# Only the API reference page needs it, so the site still starts where requirements.txt hasn't been installed since.
if importlib.util.find_spec('drf_spectacular_sidecar') is not None:
    INSTALLED_APPS += ('drf_spectacular_sidecar',)
if USE_DEBUG_TOOLBAR:
    INSTALLED_APPS += ('debug_toolbar',)

MIGRATION_MODULES = {'redirects': 'data.redirects_migrations'}


GA_ID = env.str("GA_ID", "")

# Logging goes to the console. Django's own and the object permission checks (events.perms, verbose under DEBUG)
# are logged; errors are reported to Sentry (above).
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'console': {
            'format': '%(asctime)s %(name)s [%(levelname)s] %(message)s'
        }
    },
    'handlers': {
        'console': {
            'level': 'DEBUG' if DEBUG else 'INFO',
            'formatter': 'console',
            'class': 'logging.StreamHandler',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
        },
        'events.perms': {
            'level': 'DEBUG' if DEBUG else 'INFO',
            'handlers': ['console']
        },
    }
}

AUTH_USER_MODEL = 'accounts.User'

# ajax_select doesn't load jQuery and jQuery UI itself: the base templates load them once for every page.
AJAX_SELECT_BOOTSTRAP = False

AJAX_LOOKUP_CHANNELS = {
    'Users': ('accounts.lookups', 'UserLookup'),
    'Attendees': ('accounts.lookups', 'AttendeeLookup'),
    'Orgs': ('events.lookups', 'OrgLookup'),
    'Officers': ('accounts.lookups', 'OfficerLookup'),
    'Members': ('accounts.lookups', 'MemberLookup'),
    'AssocMembers': ('accounts.lookups', 'AssocMemberLookup'),
    'Events': ('finance.lookups', 'EventLookup'),
}

# For a local password (people without a WPI login); most sign in through Microsoft. docs/help/accounts/local-login.rst
# tells people these rules.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.' + name} for name in (
        'UserAttributeSimilarityValidator', 'MinimumLengthValidator', 'CommonPasswordValidator',
        'NumericPasswordValidator')
]

AUTHENTICATION_BACKENDS = (
    'data.backends.SignInLimitBackend',  # first, so it is asked before a password is
    'django.contrib.auth.backends.ModelBackend',  # default
    'data.backends.PermissionShimBackend',
    'permission.backends.PermissionBackend',
)

REST_FRAMEWORK = {
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.TokenAuthentication',
        'rest_framework.authentication.SessionAuthentication'
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema'
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'WPI Lens and Lights API',
    'DESCRIPTION': 'The LNL API is a simple, read-only REST API which apps and services can use to read from the LNL '
                   'Database (LNLDB). This guide provides some basic documentation for each of our endpoints.',
    'VERSION': '1.0.0',
    'CONTACT': {
        'name': 'LNL Webmaster',
        'email': WEBMASTER_EMAIL
    },
    'SERVE_PUBLIC': False,
    'SERVE_PERMISSIONS': ['rest_framework.permissions.IsAuthenticated'],
    'SERVE_INCLUDE_SCHEMA': False,
    # The reference page's scripts come with drf-spectacular-sidecar and are served from here, never a CDN.
    'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
}

# Home's "coming up" section runs from today to the end of the day this many hours from now.
LANDING_TIMEDELTA = 72

# The addresses the site sends from. They stay here because the mail server only takes the ones it knows. Where it sends to
# is Club details in the admin (data.ClubDetails).
DEFAULT_FROM_ADDR = DEFAULT_FROM_EMAIL = 'WPI Lens and Lights <lnl@wpi.edu>'
EMAIL_FROM_NOREPLY = "WPI Lens and Lights <lnl-no-reply@wpi.edu>"

SEND_EMAIL_ORG_TRANSFER = True

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/db/"

# crispy_forms
CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = 'bootstrap5'

SYNC_STUDENT_ID = env.bool("STUDENT_AUTO_ID", False)

# django-permission must not replace the {% if %} template tag.
PERMISSION_REPLACE_BUILTIN_IF = False


def reverse_noexcept(url, args=None, kwargs=None):
    """``reverse``, or ``#`` for a link that doesn't resolve, so a bad @mention in Markdown doesn't break a page."""
    try:
        url_out = reverse(url, args=args, kwargs=kwargs)
    except NoReverseMatch:
        url_out = "#"
    return url_out


# Markdown: @username and @<event id> become links.
MARKDOWN_DEUX_STYLES = {
    "default": {
        "link_patterns": [
            (re.compile(r"\B@([A-Za-z][A-Za-z0-9]*)"),
             lambda m: reverse_noexcept("accounts:by-name:detail",
                                        kwargs={'username': m.group(1)}
                                        )
             ),
            (re.compile(r"\B@([0-9]+)"),
             lambda m: reverse_noexcept("events:detail",
                                        args=[m.group(1)]
                                        )
             ),
        ],
        "extras": {
            "strike": None,
            "smarty-pants": None,
            "tables": None,
            "link-patterns": None,
            "cuddled-lists": None,
            "task_list": None,  # "- [ ]" and "- [x]" draw as check boxes nobody can tick
            "fenced-code-blocks": None,  # ``` blocks
            "highlightjs-lang": None,  # a language after ``` leaves the block plain instead of Pygments' tags
            "demote-headers": 3,  # a page has one h1 and its sections h2 and h3, so what people type starts at h4
        },
        "safe_mode": "escape",
    },
}
# Notes people type in a plain box (a booked service's notes): a new line shows as one, and a bare link is clickable, as
# well as everything the default style does. Use it with ``|markdown:"notes"``.
_BARE_LINK = re.compile(r"\b(?:https?://|www\.)[^\s<>\"']*[^\s<>\"'.,;:!?)\]]")
MARKDOWN_DEUX_STYLES["notes"] = dict(
    MARKDOWN_DEUX_STYLES["default"],
    link_patterns=MARKDOWN_DEUX_STYLES["default"]["link_patterns"] + [
        (_BARE_LINK, lambda m: m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0))],
    extras=dict(MARKDOWN_DEUX_STYLES["default"]["extras"], breaks={"on_newline": True}),
)
# A letter's body in an email (emails/letters.py), and the message typed for a meeting notice or a crew list: no @
# links, which point into the site, but bare links and email addresses become links, and a new line shows as one.
_BARE_ADDRESS = re.compile(r"\b[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+\b")
MARKDOWN_DEUX_STYLES["email"] = dict(
    MARKDOWN_DEUX_STYLES["default"],
    link_patterns=[(_BARE_LINK, lambda m: m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)),
                   (_BARE_ADDRESS, lambda m: "mailto:" + m.group(0))],
    extras={key: value for key, value in MARKDOWN_DEUX_STYLES["notes"]["extras"].items() if key != "demote-headers"},
)

EASYMDE_OPTIONS = {
    'status': False,
    'forceSync': True,
    'parsingConfig': {'allowAtxHeaderWithoutSpace': True},
    'promptURLs': True,
    'spellChecker': False,
    'inputStyle': 'contenteditable',
    'nativeSpellcheck': True,
    'hideIcons': ["fullscreen"],
    'indentWithTabs': True,
    'tabSize': 4,
    'sideBySideFullscreen': False,
    'minHeight': '80px',
    'previewImagesInEditor': False,
    # Preview shows typed HTML as text and drops javascript: links, as the page itself does (data/markdown.py). EasyMDE
    # draws it with marked 4; marked dropped this option in version 8, so an EasyMDE upgrade needs another way.
    'renderingConfig': {'markedOptions': {'sanitize': True}},
    # Left to itself EasyMDE fetches Font Awesome from a CDN for its toolbar, and the site never loads anything from one.
    # lnl-theme.css draws the toolbar's fa-* icons with Bootstrap Icons instead.
    'autoDownloadFontAwesome': False,
}

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'lnldb-cache'
    },
    # Tries at a password or a reset email are counted in a cache of their own (data/backends.py), so a count lasts
    # its 15 minutes whatever else the site keeps. A test run counts in the shared one, so a test that empties the
    # cache starts its counts again too.
    'tries': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'lnldb-cache' if TESTING else 'lnldb-tries',
        'OPTIONS': {'MAX_ENTRIES': 50000},
    },
    # The GBM slides as drawn (events/slides.py), up to half a megabyte each, so only a few decks' worth.
    'slides': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'lnldb-slides',
        'OPTIONS': {'MAX_ENTRIES': 60},
    },
}

MPTT_ADMIN_LEVEL_INDENT = 20

# local_settings.py, if present, runs last and can override anything above.
try:
    with open(here('local_settings.py')) as local_settings:
        exec(local_settings.read())
    notices.append("Successfully loaded local settings file")
except OSError:
    pass
for notice in notices if DEBUG else ():
    print(notice, file=sys.stderr)

# SHA-256 of each SECRET_KEY this public repository has ever held: the default above and the one before it.
PUBLIC_SECRET_KEYS = {
    '96cac79f1a5960eb707b0879c7e715ea904bcd281c509c5ae889529a93e9b9ab',
    'd0320edda349b4a61cc98c1eb27ae76adfca567de26364a22018146ac871d798',
}
if not DEBUG and not TESTING and hashlib.sha256(SECRET_KEY.encode()).hexdigest() in PUBLIC_SECRET_KEYS:
    raise ImproperlyConfigured("DEBUG is off, so this site needs a SECRET_KEY of its own: a long random value, set in .env. "
                               "See docs/develop/deploy.rst.")
# Microsoft's answer is always signed, whatever .env or a SAML2_AUTH in local_settings.py says.
if not SAML2_AUTH.get('WANT_RESPONSE_SIGNED', True):
    SAML2_AUTH['WANT_ASSERTIONS_SIGNED'] = True
# Worked out here because local_settings.py may be what turns DEBUG off. A browser sends these cookies only over https, so
# a development server on http needs DEBUG on, or these two set to False in local_settings.py.
SESSION_COOKIE_SECURE = globals().get('SESSION_COOKIE_SECURE', not DEBUG)
CSRF_COOKIE_SECURE = globals().get('CSRF_COOKIE_SECURE', not DEBUG)

if "STATIC_ROOT" in locals() and not os.path.exists(STATIC_ROOT):
    os.makedirs(STATIC_ROOT)

if "MEDIA_ROOT" in locals() and not os.path.exists(MEDIA_ROOT):
    os.makedirs(MEDIA_ROOT)

if PRIVATE_MEDIA_ROOT and not os.path.exists(PRIVATE_MEDIA_ROOT):
    os.makedirs(PRIVATE_MEDIA_ROOT, mode=0o750)
