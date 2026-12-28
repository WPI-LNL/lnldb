"""The WSGI application ``runserver`` uses (``WSGI_APPLICATION`` in the settings). The server loads
``passenger_wsgi.py`` at the root of the repository instead."""
import os

from django.core.wsgi import get_wsgi_application

os.environ['DJANGO_SETTINGS_MODULE'] = 'lnldb.settings'

application = get_wsgi_application()

