"""The site's settings, on a scratch database and with nothing that reaches outside this machine.

Used only by the scripts in this folder (``scratch.django_env`` selects it). It stops at once if the database is not
one those scripts made, so a mistake in a check can't change a database someone works in.
"""
import os

from lnldb.settings import *  # noqa: F401,F403
from lnldb.settings import DATABASES

from scratch import is_scratch

_folder = os.environ.get('LNL_SCRATCH_FOLDER', '')
_database = DATABASES['default']
if not is_scratch(_database['ENGINE'], _database['NAME'], _folder):
    raise SystemExit('Refusing to run: %s is not a scratch database made by tools/checks. If lnldb/local_settings.py '
                     'sets DATABASES, let it keep the one from DATABASE_URL.' % _database['NAME'])

DEBUG = True
# With DEBUG on, django-permission looks each permission's name up in the database at every refusal, which production
# never does. Off here, so a page checked on a copy asks what it asks in production.
PERMISSION_CHECK_PERMISSION_PRESENCE = False
MEDIA_ROOT = os.path.join(_folder, 'media')
PRIVATE_MEDIA_ROOT = os.path.join(_folder, 'private')
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
SLACK_TOKEN = None
SNIPE_URL = SNIPE_API_KEY = ''
# The toolbar covers the right side of every page.
DEBUG_TOOLBAR_CONFIG = {'SHOW_TOOLBAR_CALLBACK': lambda request: False}
