"""The API app: public, read-only endpoints the club's website reads."""

from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = 'api'
    verbose_name = 'API'
