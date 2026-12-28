"""Run the site's scheduled jobs that are due. The server runs this every 15 minutes (``docs/develop/deploy.rst``,
"Scheduled jobs"). If the last run is still going, it stops without doing anything, and ``--only`` says so.

By hand::

    python manage.py run_scheduled_jobs --list            # the jobs, and when each last ran
    python manage.py run_scheduled_jobs --only <name>     # run one now, due or not
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from data.jobs import NOTHING_TO_DO, OneAtATime, all_jobs, run_due
from data.models import JobRun


class Command(BaseCommand):
    help = "Run the scheduled jobs that are due."

    def add_arguments(self, parser):
        parser.add_argument('--list', action='store_true', help="List the jobs and run nothing.")
        parser.add_argument('--only', metavar='NAME', help="Run this one job now, whether it is due or not.")

    def handle(self, *args, **options):
        names = {job.name for job in all_jobs()}
        if options['list']:
            records = {record.name: record for record in JobRun.objects.all()}
            for job in all_jobs():
                last = records[job.name].started if job.name in records else None
                self.stdout.write('%s (%s), last ran %s\n    %s' % (
                    job.name, job.schedule,
                    timezone.localtime(last).strftime('%Y-%m-%d %H:%M') if last else 'never', job.description))
            return
        if options['only'] and options['only'] not in names:
            raise CommandError('There is no job called %s. Try --list.' % options['only'])
        # Opened by hand, not with ``with``, so that only opening the lock becomes a CommandError.
        try:
            lock = OneAtATime().__enter__()
        except OSError as error:
            raise CommandError('No job ran, because the lock file could not be opened: %s' % error)
        try:
            if not lock.held:
                if options['only']:
                    raise CommandError('%s did not run, because another run is going. Try again in a minute.' % options['only'])
                return
            ran = run_due(only=options['only'])
        finally:
            lock.__exit__()
        for record in ran:
            if record.failed or record.message != NOTHING_TO_DO or options['only']:
                self.stdout.write('%s: %s' % (record.name, record.message))
        if any(record.failed for record in ran):
            raise CommandError('A job failed.')
