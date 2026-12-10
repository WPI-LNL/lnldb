# -*- coding: utf-8 -*-
"""The API app: public, read-only endpoints the club's website reads."""
from __future__ import unicode_literals

from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = 'api'
    verbose_name = 'API'
