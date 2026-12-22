"""Analytics app setup."""
from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """The analytics app (the charts at /db/analytics/)."""

    name = 'analytics'
