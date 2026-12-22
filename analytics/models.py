"""The analytics app's one model, which has no table: it only holds the permission to see the charts."""
from django.db import models


class Analytics(models.Model):
    """No table and no rows: it holds ``analytics.view_analytics``, as ``data.GlobalPerms`` holds ``data.search``."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ('view_analytics', 'See analytics'),
        )
