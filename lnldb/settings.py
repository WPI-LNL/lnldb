"""Django settings for the LNLDB.

Most values come from the environment or a ``.env`` file at the repository root (django-environ). A
``local_settings.py`` beside this file, if there is one, runs last and can change anything. ``manage.py`` always uses
this module; to point a command elsewhere, pass ``--settings=<module>``.
"""
from __future__ import print_function

import atexit
import importlib.util
import logging
import os
import re
import shutil
import sys
import tempfile
import environ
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

GIT_RELEASE = env.str("SOURCE_VERSION", None)
if GIT_RELEASE is None:
    GIT_RELEASE = git_sha(from_root('.')) or "unknown build"

# Error reports go to Sentry when SENTRY_DSN is set. The Django integration turns itself on
# and reports unhandled errors with the signed-in user; the logging integration also reports
# anything logged at ERROR or above.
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

DEBUG = env.bool("DEBUG", default=True)

SAML2_ENABLED = env.bool('SAML2_ENABLED', default=False)

ADMINS = (
    ('LNL Webmaster', 'lnl-w@wpi.edu'),
)

MANAGERS = ADMINS

# The first host is used to build full links (calendar feeds, some emails), so keep lnl.wpi.edu first in production.
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[]) + ['lnl.wpi.edu', '127.0.0.1', 'localhost', 'users.wpi.edu',
                                                         'userweb.wpi.edu']
INTERNAL_IPS = ['127.0.0.1']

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
    print("Warning: using console as an email server.", file=sys.stderr)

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
SECRET_KEY = env.str("SECRET_KEY", "I am insecure.")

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

SLACK_TARGET_GENERAL = env.str('SLACK_TARGET_GENERAL', None)
SLACK_TARGET_EXEC = env.str('SLACK_TARGET_EXEC', None)
SLACK_TARGET_ACTIVE = env.str('SLACK_TARGET_ACTIVE', None)
SLACK_TARGET_WEBDEV = env.str('SLACK_TARGET_WEBDEV', None)
SLACK_TARGET_TESTING = env.str('SLACK_TARGET_TESTING', None)
SLACK_TARGET_WEBMASTER = env.str('SLACK_TARGET_WEBMASTER', '')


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
    'WANT_ASSERTIONS_SIGNED': False,
    'WANT_RESPONSE_SIGNED': False,
    'TOKEN_REQUIRED': False,
    # Fills in a new account's WPI ID from the directory, once (accounts.graph.fill_wpi_id)
    'TRIGGER': {'CREATE_USER': 'accounts.graph.fill_wpi_id'},
}

LOGIN_BACKGROUND = env.str('LOGIN_BACKGROUND', None)
# The LNL Repeater Guidelines members agree to before using radios (docs/plans/radios.md, R10)
REPEATER_GUIDELINES_URL = env.str('REPEATER_GUIDELINES_URL', 'https://wiki.lnl.wpi.edu/policies/radios')

# Database options that are always the same, so they aren't environment variables.
for key in DATABASES:
    db = DATABASES[key]
    # Keep connections open for 30 seconds between requests.
    db['CONN_MAX_AGE'] = 30

    # MySQL: strict mode, and full Unicode (utf8mb4) so names with any character save.
    if db['ENGINE'] == 'django.db.backends.mysql':
        if not 'OPTIONS' in db:
            db['OPTIONS'] = {}
        db['OPTIONS'].update({
            'sql_mode': 'TRADITIONAL',
            'charset': 'utf8mb4',
            'init_command': 'SET NAMES utf8mb4'
        })

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db'

# Local time zone for this installation. Choices can be found here:
# http://en.wikipedia.org/wiki/List_of_tz_zones_by_name
# although not all choices may be available on all operating systems.
# In a Windows environment this must be set to your system time zone.
TIME_ZONE = 'America/New_York'

# Language code for this installation. All choices can be found here:
# http://www.i18nguy.com/unicode/language-identifiers.html
LANGUAGE_CODE = 'en-us'

SITE_ID = 1

# If you set this to False, Django will make some optimizations so as not
# to load the internationalization machinery.
USE_I18N = False

# Set the default formatting for localized input fields (i.e. time)
FORMAT_MODULE_PATH = ['lnldb.formats']

# If you set this to False, Django will not use timezone-aware datetimes.
USE_TZ = True

# Where uploaded files go. STORAGES replaced DEFAULT_FILE_STORAGE, which Django 5.1 ignores
# without a word: with the old setting, a server on S3 would quietly save uploads to its own disk.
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
    # Absolute filesystem path to the directory that will hold user-uploaded files.
    # Example: "/home/media/media.lawrence.com/media/"
    # noinspection PyUnresolvedReferences
    print("Warning: using local storage for a file store", file=sys.stderr)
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

# Absolute path to the directory static files should be collected to.
# Don't put anything in this directory yourself; store your static files
# in apps' "static/" subdirectories and in STATICFILES_DIRS.
# Example: "/home/media/media.lawrence.com/static/"
# noinspection PyUnresolvedReferences
STATIC_ROOT = env.str("STATIC_ROOT", from_runtime('static'))

# URL prefix for static files.
# Example: "http://media.lawrence.com/static/"
STATIC_URL = '/static/'

# Additional locations of static files
# noinspection PyUnresolvedReferences
STATICFILES_DIRS = (
    # Put strings here, like "/home/html/static" or "C:/www/django/static".
    # Always use forward slashes, even on Windows.
    # Don't forget to use absolute paths, not relative paths.
    from_root("static"),
)
FILE_UPLOAD_PERMISSIONS = 0o644
# Django refuses a form of more than 1000 fields with a bare 400, and everything
# typed on the page is lost. A budget's form sends about eleven fields a line and
# a budget can run past a hundred lines, so the limit has to clear that comfortably.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000

# List of finder classes that know how to find static files in
# various locations.
STATICFILES_FINDERS = (
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
    # 'django.contrib.staticfiles.finders.DefaultStorageFinder',
)

_tmpl_loaders = [
    'django.template.loaders.filesystem.Loader',
    'django.template.loaders.app_directories.Loader',
]
if not DEBUG:
    _tmpl_loaders = [('django.template.loaders.cached.Loader', _tmpl_loaders)]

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
        'debug': DEBUG
    },
}]

FORM_RENDERER = 'django.forms.renderers.TemplatesSetting'

# The debug toolbar is a development tool: it loads only where it is installed
# (requirements.txt, not requirements_server.txt) and DEBUG is on.
USE_DEBUG_TOOLBAR = DEBUG and importlib.util.find_spec('debug_toolbar') is not None
DEBUG_TOOLBAR_CONFIG = {
    'SHOW_TOOLBAR_CALLBACK': lambda x: DEBUG and x.META['SERVER_NAME'] != "testserver",
    'IS_RUNNING_TESTS': False
}
DEBUG_TOOLBAR_MIDDLEWARE = ('debug_toolbar.middleware.DebugToolbarMiddleware',) if USE_DEBUG_TOOLBAR else tuple()

USE_WHITENOISE = env.bool("USE_WHITENOISE", default=False)
WN_MIDDLEWARE = ('whitenoise.middleware.WhiteNoiseMiddleware',) if USE_WHITENOISE else tuple()
MIDDLEWARE = (
                 'data.middleware.CompressTextMiddleware',  # first, so it packs what every other one has done
                 'django.middleware.common.CommonMiddleware',
             ) + WN_MIDDLEWARE + (
                 'django.contrib.sessions.middleware.SessionMiddleware',
                 'django.middleware.csrf.CsrfViewMiddleware',
                 'watson.middleware.SearchContextMiddleware',
                 'reversion.middleware.RevisionMiddleware',
                 'django.contrib.auth.middleware.AuthenticationMiddleware',
                 'django.contrib.messages.middleware.MessageMiddleware',
             ) + DEBUG_TOOLBAR_MIDDLEWARE + (
                 'data.middleware.SwappableRedirectMiddleware',
                 'data.middleware.HttpResponseNotAllowedMiddleware',
                 'hijack.middleware.HijackUserMiddleware',
             )

ROOT_URLCONF = 'lnldb.urls'

# Python dotted path to the WSGI application used by Django's runserver.
WSGI_APPLICATION = 'lnldb.wsgi.application'

INSTALLED_APPS = (
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.sites',
    'django.contrib.redirects',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.admin',
    'django.contrib.admindocs',
    'django.forms',
    'markdown_deux',
    'django_extensions',

    'accounts',
    'events',
    'inventory',
    'data',
    'projection',
    'finance',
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
if USE_DEBUG_TOOLBAR:
    INSTALLED_APPS += ('debug_toolbar',)

MIGRATION_MODULES = {'redirects': 'data.redirects_migrations'}


GA_ID = env.str("GA_ID", "")

# Logging goes to the console. Django's own and the object permission checks (events.perms, verbose under DEBUG)
# are logged; errors are reported to Sentry (above). The mail_admins handler is defined but no logger uses it.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'require_debug_false': {
            '()': 'django.utils.log.RequireDebugFalse'
        }
    },
    'formatters': {
        'console': {
            'format': '%(asctime)s %(name)s [%(levelname)s] %(message)s'
        }
    },
    'handlers': {
        'mail_admins': {
            'level': 'ERROR',
            'filters': ['require_debug_false'],
            'class': 'django.utils.log.AdminEmailHandler'
        },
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
    'UserLimitedOrgs': ('events.lookups', 'UserLimitedOrgLookup'),
    'Officers': ('accounts.lookups', 'OfficerLookup'),
    'Members': ('accounts.lookups', 'MemberLookup'),
    'AssocMembers': ('accounts.lookups', 'AssocMemberLookup'),
    'Events': ('finance.lookups', 'EventLookup'),
    'ProjectTags': ('finance.lookups', 'ProjectTagLookup')
}

# For a local password (people without a WPI login); most sign in through Microsoft. docs/help/accounts/local-login.rst
# tells people these rules.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.' + name} for name in (
        'UserAttributeSimilarityValidator', 'MinimumLengthValidator', 'CommonPasswordValidator',
        'NumericPasswordValidator')
]

AUTHENTICATION_BACKENDS = (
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
    'DESCRIPTION': 'The LNL API is a simple REST API which can be used to connect apps and services with the LNL '
                   'Database (LNLDB). This guide provides some basic documentation for most of our endpoints.',
    'VERSION': '1.0.0',
    'CONTACT': {
        'name': 'LNL Webmaster',
        'email': 'lnl-w@wpi.edu'
    },
    'SERVE_PUBLIC': False,
    'SERVE_PERMISSIONS': ['rest_framework.permissions.IsAuthenticated'],
    'SERVE_INCLUDE_SCHEMA': False
}

# How far ahead Home's "coming up" section looks, in hours.
LANDING_TIMEDELTA = 72

# Email addresses the site sends from and to.
DEFAULT_TO_ADDR = "lnl@wpi.edu"
DEFAULT_FROM_ADDR = 'WPI Lens and Lights <lnl@wpi.edu>'
EMAIL_FROM_NOREPLY = "WPI Lens and Lights <lnl-no-reply@wpi.edu>"
EMAIL_TARGET_VP = "lnl-vp@wpi.edu"
EMAIL_TARGET_VP_DB = "gr-lnl-vp-db@wpi.edu"
EMAIL_TARGET_S = "lnl-s@wpi.edu"
EMAIL_TARGET_T = "lnl-t@wpi.edu"
EMAIL_TARGET_W = "lnl-w@wpi.edu"
EMAIL_TARGET_HP = "lnl-hp@wpi.edu"

SEND_EMAIL_ORG_TRANSFER = True

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/db/"

AIRPLANE_MODE = True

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
# A letter's body in an email (emails/letters.py): no @ links, which point into the site, but bare links and email
# addresses become links, and a new line shows as one.
_BARE_ADDRESS = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
MARKDOWN_DEUX_STYLES["email"] = dict(
    MARKDOWN_DEUX_STYLES["default"],
    link_patterns=[(_BARE_LINK, lambda m: m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)),
                   (_BARE_ADDRESS, lambda m: "mailto:" + m.group(0))],
    extras={key: value for key, value in MARKDOWN_DEUX_STYLES["notes"]["extras"].items() if key != "demote-headers"},
)

EASYMDE_OPTIONS = {
    'status': False,
    'forceSync': True,
    'parsingConfig' : { 'allowAtxHeaderWithoutSpace': True, },
    'promptURLs': True,
    'spellChecker': False,
    'inputStyle': 'contenteditable',
    'nativeSpellcheck': True,
    'hideIcons': ["fullscreen"],
    'indentWithTabs': True,
    'tabSize': 4,
    'sideBySideFullscreen': False,
    'minHeight': '80px',
    'previewImagesInEditor': True,
    # Left to itself EasyMDE fetches Font Awesome from a CDN for its toolbar, and the site never loads anything from one.
    # lnl-theme.css draws the toolbar's fa-* icons with Bootstrap Icons instead.
    'autoDownloadFontAwesome': False,

}

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'lnldb-cache'
    }
}

MPTT_ADMIN_LEVEL_INDENT = 20

# local_settings.py, if present, runs last and can override anything above.
try:
    local_settings_file = open(here('local_settings.py'), 'r')
    local_settings_script = local_settings_file.read()
    exec (local_settings_script)
    print("Successfully loaded local settings file", file=sys.stderr)
except IOError:
    pass

if "STATIC_ROOT" in locals() and not os.path.exists(STATIC_ROOT):
    os.makedirs(STATIC_ROOT)

if "MEDIA_ROOT" in locals() and not os.path.exists(MEDIA_ROOT):
    os.makedirs(MEDIA_ROOT)

if PRIVATE_MEDIA_ROOT and not os.path.exists(PRIVATE_MEDIA_ROOT):
    os.makedirs(PRIVATE_MEDIA_ROOT, mode=0o750)
