"""Puts LNL's own admin site (``lnldb/admin_site.py``) in place of Django's."""
from django.contrib.admin.apps import AdminConfig


class LNLAdminConfig(AdminConfig):
    default_site = 'lnldb.admin_site.LNLAdminSite'

    def ready(self):
        super().ready()
        # The API gave out tokens once, and doesn't any more (docs/plans/dead-code-cleanup.md).
        from django.contrib import admin
        from rest_framework.authtoken.models import TokenProxy
        admin.site.unregister(TokenProxy)
