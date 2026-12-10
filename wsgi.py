"""A WSGI entry point at the repository root, for servers that look for ``wsgi.py`` there."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lnldb.settings")

application = get_wsgi_application()
