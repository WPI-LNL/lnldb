"""What analytics keeps in the database: the permission to see the charts, and the days marked on them."""
import reversion
from django.db import models


class Analytics(models.Model):
    """No table and no rows: it holds ``analytics.view_analytics``, as ``data.GlobalPerms`` holds ``data.search``."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = (
            ('view_analytics', 'See analytics'),
        )


@reversion.register()
class Milestone(models.Model):
    """A day that explains a change in the figures, such as a new price list. Every chart of terms or years has a line
    on it. The list starts empty and is edited in the admin."""
    day = models.DateField(help_text="The day it took effect.")
    label = models.CharField(max_length=60, help_text="A few words, such as New price list. Everyone who can see "
                                                      "analytics reads them.")
    notes = models.TextField(blank=True, help_text="Anything worth keeping about it. Shown only here.")

    class Meta:
        ordering = ('day', 'pk')

    def __str__(self):
        return self.label
