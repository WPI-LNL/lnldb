"""Private uploads: kept apart from public ones, sent only by a view that checks permission, deleted with their row,
and moved by ``manage.py private_files``."""
import os
import tempfile
from io import StringIO

from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from data.apps import private_files_are_private
from data.management.commands.private_files import FOLDERS
from data.storage import inside_public, private_fields, private_storage
from events.models import EventAttachment
from events.tests.generators import Event2019Factory

from .util import ViewTestCase


class TwoFolders:
    """A public and a private folder for one test."""

    def setUp(self):
        for setting, name in (('MEDIA_ROOT', 'public'), ('PRIVATE_MEDIA_ROOT', 'private')):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            setattr(self, name, folder.name)
            changed = override_settings(**{setting: folder.name})
            changed.enable()
            self.addCleanup(changed.disable)
        super().setUp()

    def attach(self, event, name='stage plot.pdf', content=b'plot'):
        return EventAttachment.objects.create(event=event, attachment=SimpleUploadedFile(name, content))


class AttachmentFileTests(TwoFolders, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create()
        self.att = self.attach(self.event)

    def test_stored_privately_under_a_random_name(self):
        self.assertRegex(self.att.attachment.name, r'^eventuploads/%d/[A-Za-z0-9]{32}$' % self.event.pk)
        self.assertEqual(self.att.file_name, 'stage plot.pdf')
        self.assertTrue(os.path.exists(os.path.join(self.private, self.att.attachment.name)))
        self.assertEqual(os.listdir(self.public), [])

    def test_older_files_keep_their_name(self):
        EventAttachment.objects.filter(pk=self.att.pk).update(attachment='eventuploads/1/rider.pdf', original_name='')
        self.assertEqual(EventAttachment.objects.get(pk=self.att.pk).file_name, 'rider.pdf')

    def test_sent_only_to_those_who_can_see_the_event(self):
        url = self.att.attachment.url
        self.assertEqual(url, reverse('events:attachment', args=[self.event.pk, self.att.pk]))
        self.assertEqual(self.client.get(url).status_code, 403)

        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        response = self.client.get(url)
        self.assertEqual(b''.join(response.streaming_content), b'plot')
        self.assertIn('stage plot.pdf', response['Content-Disposition'])

        self.event.set_visibility('involved')
        self.event.save()
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_a_file_keeps_its_name_and_its_kind_and_only_a_pdf_or_picture_opens_in_the_browser(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        for name, sent, kind, ask in (
                ('stage plot.pdf', 'inline; filename="stage plot.pdf"', 'application/pdf', ''),
                ('stage plot.pdf', 'attachment; filename="stage plot.pdf"', 'application/pdf', '?download'),
                ('Shot 9.41\u202fPM.png', "inline; filename*=utf-8''Shot%209.41%E2%80%AFPM.png", 'image/png', ''),
                ('files.tar.gz', 'attachment; filename="files.tar.gz"', 'application/gzip', ''),
                ('page.html', 'attachment; filename="page.html"', 'text/html', '')):
            with self.subTest(name + ask):
                response = self.client.get(self.attach(self.event, name).attachment.url + ask)
                self.assertEqual((response['Content-Disposition'], response['Content-Type'], response['Content-Length']),
                                 (sent, kind, '4'))
                self.assertNotIn('Content-Encoding', response)
                self.assertEqual(b''.join(response.streaming_content), b'plot')

    def test_not_found_under_another_event(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        other = Event2019Factory.create()
        self.assertEqual(self.client.get(reverse('events:attachment', args=[other.pk, self.att.pk])).status_code, 404)

    def test_a_missing_file_is_not_found(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        private_storage().delete(self.att.attachment.name)
        self.assertEqual(self.client.get(self.att.attachment.url).status_code, 404)

    def test_the_file_goes_with_its_row(self):
        path = os.path.join(self.private, self.att.attachment.name)
        with self.captureOnCommitCallbacks(execute=True):
            self.att.delete()
        self.assertFalse(os.path.exists(path))

    def test_replacing_a_file_deletes_the_old_one(self):
        old = os.path.join(self.private, self.att.attachment.name)
        self.att.attachment = SimpleUploadedFile('new plot.pdf', b'new')
        with self.captureOnCommitCallbacks(execute=True):
            self.att.save()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(os.path.join(self.private, self.att.attachment.name)))
        self.assertEqual(self.att.file_name, 'new plot.pdf')

    def test_saving_without_a_new_file_keeps_it(self):
        self.att.note = 'Final'
        with self.captureOnCommitCallbacks(execute=True):
            self.att.save()
        self.assertTrue(os.path.exists(os.path.join(self.private, self.att.attachment.name)))


class MoveCommandTests(TwoFolders, TestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create()
        with override_settings(PRIVATE_MEDIA_ROOT=''):
            self.att = self.attach(self.event)
        self.name = self.att.attachment.name

    def run_step(self, *args, **kwargs):
        out = StringIO()
        # skip_checks=False: as from the command line, which runs Django's system checks first.
        call_command('private_files', *args, stdout=out, skip_checks=False, **kwargs)
        return out.getvalue()

    def at(self, folder):
        return os.path.exists(os.path.join(folder, self.name))

    def test_copy_check_then_delete(self):
        self.assertTrue(self.at(self.public))
        with self.assertRaises(CommandError):
            self.run_step('check')

        self.assertIn('Would copy 1', self.run_step('copy', dry_run=True))
        self.assertFalse(self.at(self.private))
        self.assertIn('Copied 1', self.run_step('copy'))
        self.assertIn('already there 1', self.run_step('copy'))
        self.assertIn('1 files open', self.run_step('check'))

        self.run_step('delete-public', dry_run=True)
        self.assertTrue(self.at(self.public))
        self.assertIn('Deleted 1', self.run_step('delete-public'))
        self.assertFalse(self.at(self.public))
        self.assertTrue(self.at(self.private))

    def test_every_private_folder_is_looked_in_for_orphans(self):
        self.assertLessEqual({'eventdocuments', 'access-requests'}, set(FOLDERS))
        for folder in FOLDERS:
            os.makedirs(os.path.join(self.private, folder, '1'))
            with open(os.path.join(self.private, folder, '1', 'left.pdf'), 'wb'):
                pass
        out = self.run_step('orphans')
        self.assertEqual(out.count('left.pdf'), 5)
        self.assertNotIn(os.path.basename(self.name), out)

    def test_a_public_copy_is_kept_unless_the_private_one_matches(self):
        self.assertIn('Kept', self.run_step('delete-public'))
        self.run_step('copy')
        with open(os.path.join(self.private, self.name), 'wb') as handle:
            handle.write(b'PLOT')
        self.assertIn('Kept', self.run_step('delete-public'))
        self.assertTrue(self.at(self.public))

    def test_a_row_whose_name_leads_out_of_the_folders_is_left_alone(self):
        self.run_step('copy')
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        kept = os.path.join(elsewhere.name, 'kept.txt')
        with open(kept, 'wb') as handle:
            handle.write(b'not a stored file')
        up = os.path.join('..', os.path.basename(elsewhere.name), 'kept.txt')
        for name in (kept, up):
            EventAttachment.objects.filter(pk=self.att.pk).update(attachment=name)
            self.assertIn('left alone', self.run_step('copy', to=self.private))
            self.assertIn('Deleted 0', self.run_step('delete-public'))
            with self.assertRaises(CommandError):
                self.run_step('check')
            self.assertTrue(os.path.exists(kept))
            self.assertEqual(os.listdir(elsewhere.name), ['kept.txt'])

    def test_the_private_folder_cannot_be_inside_the_public_one(self):
        with self.assertRaises(CommandError):
            self.run_step('copy', to=os.path.join(self.public, 'private'))
        self.assertTrue(inside_public(self.public))
        self.assertFalse(inside_public(self.public + '-private'))  # beside it, under a longer name

    def test_orphans_are_listed_and_kept(self):
        stray = os.path.join(self.public, 'eventuploads', 'stray.pdf')
        with open(stray, 'wb') as handle:
            handle.write(b'x')
        out = self.run_step('orphans')
        self.assertIn('stray.pdf', out)
        self.assertNotIn(os.path.basename(self.name), out)
        self.assertTrue(os.path.exists(stray))

    def test_each_folder_says_how_many_orphans_it_has_and_lists_them_in_order(self):
        strays = {self.public: ['finance/receipts/b.pdf', 'eventuploads/2/a.pdf', 'elsewhere/not-looked-at.pdf'],
                  self.private: ['meeting_uploads/c.pdf']}
        for folder, names in strays.items():
            for name in names:
                os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
                with open(os.path.join(folder, name), 'wb'):
                    pass
        expected = ''
        for root in sorted(os.path.realpath(folder) for folder in strays):
            names = sorted(os.path.normpath(name) for folder, found in strays.items() for name in found
                           if os.path.realpath(folder) == root and not name.startswith('elsewhere'))
            expected += '%s: %d files no row points at.\n' % (root, len(names))
            expected += ''.join('  No row: %s\n' % name for name in names)
        self.assertEqual(self.run_step('orphans'), expected)


class PublicFolderRouteTests(SimpleTestCase):
    """What a development server hands out itself: a poster or an officer's photo by its name, and nothing by a path."""

    def test_it_takes_a_file_name_in_one_of_the_two_folders(self):
        from lnldb.urls import PUBLIC_FILE  # the route itself is only there with DEBUG on
        for path in ('media/films/poster.webp', 'media/officers/president.webp'):
            self.assertRegex(path, PUBLIC_FILE)
        for path in ('media/eventuploads/3/plot.pdf', 'media/films/a/poster.webp', 'media/films/..\\eventuploads\\3\\plot.pdf',
                     'media/officers/..\\plot.pdf'):
            self.assertNotRegex(path, PUBLIC_FILE)


class TestMediaTests(TestCase):
    def test_tests_keep_their_files_to_themselves(self):
        self.assertIn('lnldb-test-media-', settings.MEDIA_ROOT)
        self.assertEqual(settings.PRIVATE_MEDIA_ROOT, '')

    def test_and_their_scheduled_jobs_lock(self):
        """ Every test run names its lock file alike, so in one shared folder two runs at once stop each other's jobs. """
        self.assertIn('lnldb-test-media-', settings.JOBS_LOCK_DIR)


class PrivateSettingTests(TwoFolders, TestCase):
    def test_every_restricted_upload_is_private(self):
        self.assertEqual({'%s.%s' % (model._meta.label, field.name) for model, field in private_fields()},
                         {'events.EventAttachment.attachment', 'events.Document.file', 'meetings.MtgAttachment.file',
                          'finance.Encumbrance.receipt_file', 'finance.ParsedTransaction.receipt_file',
                          'finance.MultiBillingEmail.invoice', 'access.AccessRequest.file',
                          'events.Event2019.picture', 'events.EventGroup.picture', 'events.DeckSlide.picture'})

    def test_deploy_check_warns_about_a_public_folder(self):
        self.assertEqual(private_files_are_private(None), [])
        for inside in ('', self.public, os.path.join(self.public, 'private')):
            with override_settings(PRIVATE_MEDIA_ROOT=inside):
                self.assertEqual([w.id for w in private_files_are_private(None)], ['data.W001'])


class CommandsKeepDjangosMethodsTests(SimpleTestCase):
    def test_no_command_replaces_a_method_django_calls(self):
        """A step named like ``check`` replaces Django's system check, and the command then fails from the command line
        while ``call_command``, which skips that check, still passes."""
        from django.core.management import get_commands, load_command_class
        from django.core.management.base import BaseCommand
        ours = {name: app for name, app in get_commands().items() if not app.startswith('django')}
        kept = ('check', 'execute', 'run_from_argv', 'create_parser', 'print_help', 'get_version', 'check_migrations')
        classes = {name: type(load_command_class(app, name)) for name, app in ours.items()}
        replaced = sorted('%s.%s' % (name, method) for name, cls in classes.items() for method in kept
                          if method in vars(cls) and vars(cls)[method] is not getattr(BaseCommand, method))
        self.assertEqual(replaced, [])
