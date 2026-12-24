"""The analytics lists people edit in the Django admin."""
from django.contrib import admin
from reversion.admin import VersionAdmin

from .models import Milestone


@admin.register(Milestone)
class MilestoneAdmin(VersionAdmin):
    """The days marked on every chart of terms or years."""
    list_display = ('label', 'day')
    date_hierarchy = 'day'
    search_fields = ('label', 'notes')
