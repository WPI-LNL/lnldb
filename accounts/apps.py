"""Accounts app setup."""
from django.apps import AppConfig


class AcctConfig(AppConfig):
    name = 'accounts'
    verbose_name = "Accounts"

    def ready(self):
        from . import acting  # noqa: F401  (logs acting as someone)
