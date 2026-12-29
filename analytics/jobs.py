"""Analytics' scheduled job (``data/jobs.py`` runs it)."""
from django.utils import timezone

from data.jobs import weekly

from .models import MemberCount


@weekly('count-members', weekday=0, hour=3)
def count_members():
    """Keep how many people are in each membership group today, for the Crew tab's Members chart."""
    MemberCount.keep(timezone.localdate())
    return 'Members counted.'
