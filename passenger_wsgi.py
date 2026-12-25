"""The WSGI entry point Phusion Passenger loads on the server: switches to the virtualenv's Python, then starts
Django."""
import os
import sys

cwd = os.getcwd()
sys.path.append(cwd)

VENV_DIR = '/home/lnl/env'
APP_DIR = '/home/lnl/lnldb'
INTERP = VENV_DIR + "/bin/python3"

# Restart under the virtualenv's Python if Passenger started a different one.
if sys.executable != INTERP:
    os.execl(INTERP, INTERP, *sys.argv)

sys.path.append(APP_DIR + '/lnldb')

sys.path.insert(0, VENV_DIR + '/bin')
sys.path.insert(0, APP_DIR)

os.environ['LD_LIBRARY_PATH'] = VENV_DIR + '/lib'
os.environ['DJANGO_SETTINGS_MODULE'] = "lnldb.settings"

from django.core.wsgi import get_wsgi_application  # NOQA isort:skip
application = _application = get_wsgi_application()
