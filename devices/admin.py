"""Admin for laptops: add, change or retire one here."""
from django.contrib import admin

from . import models


admin.site.register(models.Laptop)
