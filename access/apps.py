"""The access app: card access levels and who holds them, temp IDs and cards, and the lockbox
(``docs/reference/access.rst``)."""
from django.apps import AppConfig


class AccessConfig(AppConfig):
    name = 'access'
    verbose_name = 'Access'

    def ready(self):
        from . import signals  # noqa: F401
