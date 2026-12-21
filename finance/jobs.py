"""Finance's scheduled jobs (``data/jobs.py`` runs them)."""
from io import StringIO

from django.core.management import call_command

from data.jobs import weekly


@weekly('billing-digest', weekday=0, hour=8)
def billing_digest():
    """Email the Treasurer the events ready to bill, the bills that have waited too long and the events ready to close."""
    out = StringIO()
    call_command('billing_digest', stdout=out)
    return out.getvalue().strip()
