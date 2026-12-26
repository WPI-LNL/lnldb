"""Everything the site does on a schedule.

The server runs one command, ``manage.py run_scheduled_jobs``, every 15 minutes. It runs the jobs that are due and
remembers when each last ran (``data.models.JobRun``). Adding a job is a code change and never a server change: write
it in the app's ``jobs.py`` with ``@every``, ``@daily`` or ``@weekly``, and add it to the table in ``docs/develop/deploy.rst``.

Every job must be safe to run twice, because a run can be interrupted: check whether the work is already done (the
event already happened, the email already sent) instead of trusting that this is the first time. A job returns a short
line saying what it did, or nothing when there was nothing to do. One that works through a list uses ``each``, so one
bad row doesn't hold up the rest.
"""
import datetime
import hashlib
import logging
import os
import traceback

from django.conf import settings
from django.core.files import locks
from django.db import connection
from django.utils import timezone
from django.utils.module_loading import autodiscover_modules

from helpers.settings_row import read_once

logger = logging.getLogger(__name__)

#: The command's own entry in the log, so a cron line that stops can be noticed.
HEARTBEAT = 'run_scheduled_jobs'
#: How long the command can go without running before the admin warns.
QUIET = datetime.timedelta(hours=1)
#: What a job that returned nothing is recorded as. The command prints nothing for it.
NOTHING_TO_DO = 'Nothing to do.'
#: What a job is recorded as while it runs, and so what stays if the run is stopped before the job ends.
DID_NOT_FINISH = 'Did not finish.'
#: How long after it failed a weekly job, or a daily one that asks for it, is tried again. The others come round soon
#: enough.
RETRY = datetime.timedelta(hours=1)

_jobs = {}


class Job:
    """One scheduled job: its name, what it does, when it is due, and whether one that failed is tried again (``RETRY``)."""

    def __init__(self, name, function, schedule, due, retry=False):
        self.name, self.function, self.schedule, self._due, self.retry = name, function, schedule, due, retry

    @property
    def description(self):
        """The first line of the function's docstring, for the command's list and the admin."""
        return (self.function.__doc__ or '').strip().split('\n')[0]

    def is_due(self, last, now, failed=False):
        """Whether to run it now, given when it last started (None if never) and whether it failed then."""
        return self._due(last, now) or self.retry and failed and now - last >= RETRY


def every(name, minutes):
    """A job that is due again this many minutes after it last started."""
    gap = datetime.timedelta(minutes=minutes)

    def due(last, now):
        # A little early counts, so a run that starts a second sooner than the last one didn't isn't put off a turn.
        return last is None or now - last >= gap - datetime.timedelta(minutes=1)

    def register(function):
        _jobs[name] = Job(name, function, 'every %d minutes' % minutes, due)
        return function
    return register


def weekly(name, weekday, hour):
    """A job for a time of the week, such as Monday (0) at 8. It runs once, on the first run of the command after that
    time, and again each hour after one that failed. The first time the site ever sees it, it waits for the next one
    rather than catching up."""
    def due(last, now):
        local = timezone.localtime(now)
        # fold=0: on the night the clocks go back an hour comes twice, and the job's time is the first of the two.
        latest = (local - datetime.timedelta(days=(local.weekday() - weekday) % 7)).replace(
            hour=hour, minute=0, second=0, microsecond=0, fold=0)
        if latest > local:
            latest -= datetime.timedelta(days=7)
        return last is not None and last < latest

    def register(function):
        day = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')[weekday]
        _jobs[name] = Job(name, function, '%s at %d:00' % (day, hour), due, retry=True)
        return function
    return register


def daily(name, hour, retry=False):
    """A job for a time of day. It runs once, on the first run of the command after that time, and with ``retry`` again
    each hour after one that failed, for a job that wouldn't pick up tomorrow what it missed today."""
    def due(last, now):
        # fold=0: on the night the clocks go back an hour comes twice, and the job's time is the first of the two.
        latest = timezone.localtime(now).replace(hour=hour, minute=0, second=0, microsecond=0, fold=0)
        if latest > now:
            latest -= datetime.timedelta(days=1)
        return last is not None and last < latest

    def register(function):
        _jobs[name] = Job(name, function, 'every day at %d:00' % hour, due, retry=retry)
        return function
    return register


class SomeFailed(Exception):
    """A job got through its list, but not every row worked. The admin shows it as failed, with what went wrong first."""


def each(rows, do):
    """Call ``do`` with each row and return how many times it did something (gave back anything true). One that fails is
    logged and the rest still get their turn; then the job fails, so someone looks."""
    done, failed = 0, []
    for row in rows:
        try:
            done += bool(do(row))
        except Exception as error:
            logger.exception('A scheduled job failed on %r.', row)
            failed.append((row, error))
    if failed:
        row, error = failed[0]
        raise SomeFailed('%d worked and %d failed. The first to fail was %s %s.' % (
            done, len(failed), type(row).__name__, getattr(row, 'pk', row))) from error
    return done


def all_jobs():
    """Every job there is, by name."""
    autodiscover_modules('jobs')
    return [_jobs[name] for name in sorted(_jobs)]


class OneAtATime:
    """Lets one run through at a time on this server. The lock is a file in ``JOBS_LOCK_DIR``, a folder only the
    site's own account writes to, and goes with the process, so one that dies leaves none behind. ``held`` is False
    for the run that came second. A lock file that can't be opened raises ``OSError``."""

    def __enter__(self):
        database = hashlib.sha1(str(connection.settings_dict['NAME']).encode()).hexdigest()[:12]
        os.makedirs(settings.JOBS_LOCK_DIR, exist_ok=True)
        self.file = open(os.path.join(settings.JOBS_LOCK_DIR, 'lnldb-jobs-%s.lock' % database), 'w')
        try:
            self.held = bool(locks.lock(self.file, locks.LOCK_EX | locks.LOCK_NB))
        except OSError:
            self.held = False
        return self

    def __exit__(self, *exc):
        if self.held:
            locks.unlock(self.file)
        self.file.close()


def run_due(now=None, only=None):
    """Run the jobs that are due, or just the one named ``only`` whether it is due or not. Each runs on its own, so one
    that fails is logged and the rest still run. Returns the ``JobRun`` of each job that ran."""
    from data.models import JobRun

    now = now or timezone.now()
    ran = []
    if only is None:
        JobRun.objects.update_or_create(name=HEARTBEAT, defaults={'started': now, 'finished': now, 'failed': False})
    for job in all_jobs():
        if only is not None and job.name != only:
            continue
        record, _ = JobRun.objects.get_or_create(name=job.name)
        if only is None and not job.is_due(record.started, now, record.failed):
            if record.started is None:
                record.started = now  # a daily or weekly job counts from the first time the site sees it
                record.save()
            continue
        # Saved as failed until it finishes, so a run that is stopped halfway (a restart, a kill) shows in the admin
        # and a job with ``retry`` is tried again.
        record.started, record.finished, record.failed, record.message = now, None, True, DID_NOT_FINISH
        record.save()
        try:
            with read_once():
                record.message, record.failed = (job.function() or NOTHING_TO_DO), False
        except Exception:
            logger.exception('The scheduled job %s failed.', job.name)
            record.message, record.failed = traceback.format_exc()[-2000:], True
        record.finished = timezone.now()
        record.save()
        ran.append(record)
    return ran


def quiet_since(now=None):
    """When the command last ran, if that is too long ago (or ``'never'``). None while it is running as it should."""
    from data.models import JobRun

    now = now or timezone.now()
    last = JobRun.objects.filter(name=HEARTBEAT).values_list('started', flat=True).first()
    if last is None:
        return 'never'
    return last if now - last > QUIET else None
