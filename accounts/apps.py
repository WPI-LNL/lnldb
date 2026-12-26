"""Accounts app setup."""
from django.apps import AppConfig


class AcctConfig(AppConfig):
    name = 'accounts'
    verbose_name = "Account Module"

    def ready(self):
        from . import acting  # noqa: F401  (logs acting as someone)
