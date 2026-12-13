"""What event analytics stores: the two permissions, and from Phase 3 the classifications people make."""
from django.db import models


class Access(models.Model):
    """No table and no rows: it holds the two analytics permissions, which belong to no one model."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ('view_analytics', 'See event analytics'),
            ('edit_analytics', 'Classify clients, charges and rental equipment'),
        )
