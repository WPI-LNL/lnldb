"""The scheduler: what is due, one failure not stopping the rest, one run at a time, and noticing when it stops."""
import datetime
import os
import shutil
import tempfile
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data import jobs
from data.models import JobRun
from data.tests.util import ViewTestCase


def at(year, month, day, hour, minute=0):
    return timezone.make_aware(datetime.datetime(year, month, day, hour, minute))


class DueTests(TestCase):
    def setUp(self):
        self.ran = []
        own = mock.patch.dict(jobs._jobs, clear=True)
        own.start()
        self.addCleanup(own.stop)
        nothing = mock.patch.object(jobs, 'autodiscover_modules')
        nothing.start()
        self.addCleanup(nothing.stop)

    def run_at(self, now):
        self.ran.clear()
        jobs.run_due(now)
        return list(self.ran)

    def test_every_so_often(self):
        jobs.every('often', minutes=15)(lambda: self.ran.append('often'))
        start = at(2027, 1, 4, 9)
        self.assertEqual(self.run_at(start), ['often'])
        self.assertEqual(self.run_at(start + datetime.timedelta(minutes=5)), [])
        # A run that starts a few seconds early still counts
        self.assertEqual(self.run_at(start + datetime.timedelta(minutes=14, seconds=58)), ['often'])

    def test_once_a_week_after_its_time(self):
        jobs.weekly('digest', weekday=0, hour=8)(lambda: self.ran.append('digest'))
        # 2027-01-04 is a Monday. Seeing the job for the first time on a Wednesday sends nothing for that Monday.
        self.assertEqual(self.run_at(at(2027, 1, 6, 12)), [])
        self.assertEqual(self.run_at(at(2027, 1, 11, 7, 45)), [])
        self.assertEqual(self.run_at(at(2027, 1, 11, 8)), ['digest'])
        self.assertEqual(self.run_at(at(2027, 1, 11, 8, 15)), [])
        self.assertEqual(self.run_at(at(2027, 1, 17, 23)), [])
        # The server was off on Monday morning: it runs once, on the first run afterwards
        self.assertEqual(self.run_at(at(2027, 1, 19, 10)), ['digest'])
        self.assertEqual(self.run_at(at(2027, 1, 19, 10, 15)), [])

    def test_a_weekly_one_that_failed_is_tried_again_each_hour(self):
        def digest():
            self.ran.append('digest')
            if len(tries) < 2:
                tries.append(1)
                raise OSError('no mail server')
        tries = []
        jobs.weekly('digest', weekday=0, hour=8)(digest)
        self.run_at(at(2027, 1, 4, 7))
        with self.assertLogs('data.jobs', 'ERROR'):
            self.assertEqual(self.run_at(at(2027, 1, 4, 8)), ['digest'])
            self.assertEqual(self.run_at(at(2027, 1, 4, 8, 15)), [])
            self.assertEqual(self.run_at(at(2027, 1, 4, 9)), ['digest'])
        self.assertEqual(self.run_at(at(2027, 1, 4, 10)), ['digest'])  # it worked, so that is the week's
        self.assertEqual(self.run_at(at(2027, 1, 4, 12)), [])

    def test_a_daily_one_that_asks_for_it_is_tried_again_each_hour_until_it_works(self):
        fails = [OSError('no mail server')]

        def remind():
            self.ran.append('remind')
            if fails:
                raise fails.pop()
        jobs.daily('remind', hour=9, retry=True)(remind)
        self.run_at(at(2027, 1, 4, 7))
        with self.assertLogs('data.jobs', 'ERROR'):
            self.assertEqual(self.run_at(at(2027, 1, 4, 9)), ['remind'])
        self.assertEqual(self.run_at(at(2027, 1, 4, 9, 15)), [])
        self.assertEqual(self.run_at(at(2027, 1, 4, 10)), ['remind'])
        self.assertEqual(self.run_at(at(2027, 1, 4, 11)), [])  # sent, so not again

    def test_a_weekly_one_stopped_halfway_is_marked_and_tried_again(self):
        """ A restart or a kill is no Exception, so nothing catches it: the row has to say failed before the job starts. """
        def digest():
            self.ran.append('digest')
            if len(self.ran) == 1 and not tries:
                tries.append(1)
                raise KeyboardInterrupt
        tries = []
        jobs.weekly('digest', weekday=0, hour=8)(digest)
        self.run_at(at(2027, 1, 4, 7))
        with self.assertRaises(KeyboardInterrupt):
            jobs.run_due(at(2027, 1, 4, 8))
        record = JobRun.objects.get(name='digest')
        self.assertEqual((record.failed, record.finished, record.message), (True, None, jobs.DID_NOT_FINISH))
        self.assertEqual(self.run_at(at(2027, 1, 4, 8, 15)), [])
        self.assertEqual(self.run_at(at(2027, 1, 4, 9)), ['digest'])
        self.assertFalse(JobRun.objects.get(name='digest').failed)
        self.assertEqual(self.run_at(at(2027, 1, 4, 10)), [])

    def test_a_daily_one_runs_once_on_the_night_the_clocks_go_back(self):
        """ 2027-11-07 has two 1:00s. The job's time is the first, so the second is not a new day's. """
        def one_am(fold, minute=0):
            return datetime.datetime(2027, 11, 7, 1, minute, tzinfo=timezone.get_default_timezone(), fold=fold)
        self.assertNotEqual(one_am(0).utcoffset(), one_am(1).utcoffset())
        jobs.daily('nightly', hour=1)(lambda: self.ran.append('nightly'))
        jobs.weekly('sunday', weekday=6, hour=1)(lambda: self.ran.append('sunday'))
        self.run_at(at(2027, 11, 6, 12))
        self.assertEqual(self.run_at(one_am(0)), ['nightly', 'sunday'])
        self.assertEqual(self.run_at(one_am(1)), [])
        self.assertEqual(self.run_at(one_am(1, 15)), [])

    def test_running_one_by_hand_first_does_not_stop_the_rest_for_good(self):
        jobs.every('often', minutes=15)(lambda: self.ran.append('often'))
        jobs.daily('missing-payers', hour=7)(lambda: self.ran.append('missing-payers'))
        jobs.run_due(at(2027, 1, 4, 9), only='often')
        self.assertEqual(list(JobRun.objects.values_list('name', flat=True)), ['often'])
        self.assertEqual(self.run_at(at(2027, 1, 4, 9, 15)), ['often'])
        self.assertIn('missing-payers', self.run_at(at(2027, 1, 5, 7)))

    def test_a_job_left_with_no_start_time_counts_from_the_next_run(self):
        jobs.weekly('digest', weekday=0, hour=8)(lambda: self.ran.append('digest'))
        JobRun.objects.create(name='digest')
        self.assertEqual(self.run_at(at(2027, 1, 6, 12)), [])
        self.assertEqual(JobRun.objects.get(name='digest').started, at(2027, 1, 6, 12))
        self.assertEqual(self.run_at(at(2027, 1, 11, 8)), ['digest'])

    def test_one_that_fails_does_not_stop_the_others(self):
        def broken():
            raise ValueError('no such thing')
        jobs.every('a-broken', minutes=15)(broken)
        jobs.every('b-fine', minutes=15)(lambda: self.ran.append('fine') or 'Did one.')
        with self.assertLogs('data.jobs', 'ERROR'):
            self.assertEqual(self.run_at(at(2027, 1, 4, 9)), ['fine'])
        failed, fine = JobRun.objects.get(name='a-broken'), JobRun.objects.get(name='b-fine')
        self.assertTrue(failed.failed)
        self.assertIn('no such thing', failed.message)
        self.assertEqual((fine.failed, fine.message), (False, 'Did one.'))

    def test_quiet_since_says_when_the_command_last_ran_too_long_ago(self):
        now = at(2027, 1, 4, 9)
        self.assertEqual(jobs.quiet_since(now), 'never')
        jobs.run_due(now)
        self.assertIsNone(jobs.quiet_since(now + datetime.timedelta(minutes=50)))
        self.assertEqual(jobs.quiet_since(now + datetime.timedelta(hours=2)), now)


class CommandTests(ViewTestCase):
    def call(self, *args):
        out = StringIO()
        call_command('run_scheduled_jobs', *args, stdout=out)
        return out.getvalue()

    def test_lists_the_sites_jobs(self):
        names = self.call('--list')
        for name in ('mark-events-happened', 'close-events-with-no-bill', 'billing-digest'):
            self.assertIn(name, names)
        self.assertFalse(JobRun.objects.exists())

    def test_runs_what_is_due_and_one_job_by_name(self):
        self.call()
        self.assertTrue(JobRun.objects.get(name='mark-events-happened').finished)
        self.assertIsNone(JobRun.objects.get(name='billing-digest').finished)
        self.assertIn('Nothing', self.call('--only', 'billing-digest'))
        with self.assertRaises(CommandError):
            self.call('--only', 'nothing-like-it')

    def test_a_second_run_stops_quietly(self):
        with jobs.OneAtATime() as first:
            self.assertTrue(first.held)
            self.assertEqual(self.call(), '')
        self.assertFalse(JobRun.objects.exists())

    def test_one_asked_for_by_hand_says_when_it_could_not_run(self):
        with jobs.OneAtATime():
            with self.assertRaisesMessage(CommandError, 'another run is going'):
                self.call('--only', 'billing-digest')
        self.assertFalse(JobRun.objects.exists())

    def test_the_lock_is_kept_in_the_sites_own_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with self.settings(JOBS_LOCK_DIR=os.path.join(folder, 'locks')):
            with jobs.OneAtATime() as lock:
                self.assertTrue(lock.held)
                self.assertEqual(os.path.dirname(lock.file.name), os.path.join(folder, 'locks'))
                name = lock.file.name
            self.call()
            self.assertTrue(JobRun.objects.get(name='mark-events-happened').finished)
            # A lock file that can't be opened is said out loud, and nothing runs.
            JobRun.objects.all().delete()
            os.remove(name)
            os.mkdir(name)
            with self.assertRaisesMessage(CommandError, 'lock file could not be opened'):
                self.call()
            self.assertFalse(JobRun.objects.exists())

    def test_the_admin_says_when_they_stop(self):
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get(reverse('admin:index')), 'have never run here')
        self.call()
        self.assertNotContains(self.client.get(reverse('admin:data_jobrun_changelist')), 'scheduled jobs last ran')
        JobRun.objects.filter(name=jobs.HEARTBEAT).update(started=timezone.now() - datetime.timedelta(hours=3))
        self.assertContains(self.client.get(reverse('admin:index')), 'scheduled jobs last ran')
