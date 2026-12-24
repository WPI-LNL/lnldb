"""Analytics app setup."""
from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """The analytics app (the charts and reports at /db/analytics/)."""

    name = 'analytics'

    def ready(self):
        """Keep what a person said about a charge when its event is copied, so a weekly series is sorted once."""
        from events.copying import charge_copied

        from .charge_views import keep_on_copy
        charge_copied.connect(keep_on_copy, weak=False, dispatch_uid='analytics.keep_on_copy')
