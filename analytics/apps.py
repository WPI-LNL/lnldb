"""App configuration for event analytics."""
from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """Registers event analytics."""
    name = 'analytics'
    verbose_name = "Event analytics"
    default_auto_field = 'django.db.models.AutoField'

    def ready(self):
        """Classify charge lines as they are saved, and keep a person's choices on a copied event."""
        from analytics.signals import connect
        connect()
