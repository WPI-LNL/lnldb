"""A WSGI entry point at the repository root, for a host that looks for ``wsgi.py`` there. Unused here: ``runserver``
loads ``lnldb/wsgi.py`` and the server loads ``passenger_wsgi.py``."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lnldb.settings")

application = get_wsgi_application()
