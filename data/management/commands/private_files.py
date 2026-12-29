"""Move private uploads out of the web server's folder, one safe step at a time. Nothing is deleted until a copy in the
private folder has been checked. ``docs/develop/deploy.rst`` ("Private files") has the order to run these in.

- ``copy --to <folder>`` copies every private file there, keeping its path, so no row changes. Run it again to pick up
  files uploaded since.
- ``check`` opens every row's file from the folder the site uses now, and lists any that are missing.
- ``delete-public`` deletes the copies left in the public folder, each only if the private copy is identical.
- ``orphans`` lists the files under the private folders (``FOLDERS``: attachments, event documents, card access request
  files and finance's files), in the public place or the private one, that no row points at. An import or a books file
  that is waiting to be confirmed has no row yet, so it is listed too. It deletes nothing.
"""
import filecmp
import os
import shutil

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.management.base import BaseCommand, CommandError
from django.utils._os import safe_join

from data.storage import inside_public, private_fields, private_storage

#: The folders private files are stored under. Nothing public is ever saved in them.
FOLDERS = ('eventuploads', 'eventdocuments', 'meeting_uploads', 'access-requests', 'finance')


def stored_names():
    """The stored path of every private file a row points at, with the row it belongs to."""
    for model, field in private_fields():
        rows = model._default_manager.exclude(**{field.name: ''}).exclude(**{field.name: None})
        for pk, name in rows.values_list('pk', field.name):
            yield '%s %s' % (model._meta.label, pk), name


def inside(root, name):
    """Where a stored file is under ``root``, or None for a name that leads out of it. A row's name is never trusted to
    stay in the folder: these steps copy and delete by it."""
    try:
        return safe_join(root, name)
    except (SuspiciousFileOperation, ValueError):
        return None


def files_under(root):
    """The path, from ``root``, of every file in the private folders (``FOLDERS``) under it."""
    for folder in FOLDERS:
        for path, _folders, files in os.walk(os.path.join(root, folder)):
            for file in files:
                yield os.path.normpath(os.path.relpath(os.path.join(path, file), root))


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument('step', choices=['copy', 'check', 'delete-public', 'orphans'])
        parser.add_argument('--to', help='For copy: the new private folder. Defaults to PRIVATE_MEDIA_ROOT.')
        parser.add_argument('--dry-run', action='store_true', help='Say what would happen and change nothing.')

    def handle(self, *args, **options):
        if not settings.MEDIA_ROOT:
            raise CommandError('Files are not on this server\'s disk, so there is nothing to move.')
        self.dry_run = options['dry_run']
        # Each step is a method named step_<step>: a method named check would replace Django's own system check.
        getattr(self, 'step_' + options['step'].replace('-', '_'))(options)

    def public(self, name):
        return inside(settings.MEDIA_ROOT, name)

    def private_root(self, options):
        root = options['to'] or settings.PRIVATE_MEDIA_ROOT
        if not root:
            raise CommandError('Set PRIVATE_MEDIA_ROOT, or name the folder with --to.')
        root = os.path.realpath(root)
        if inside_public(root):
            raise CommandError('%s is inside the public folder.' % root)
        return root

    def step_copy(self, options):
        root = self.private_root(options)
        copied = already = 0
        missing, outside = [], []
        for row, name in stored_names():
            source, target = self.public(name), inside(root, name)
            if not (source and target):
                outside.append('%s: %s' % (row, name))
            elif os.path.exists(target):
                already += 1
            elif not os.path.exists(source):
                missing.append('%s: %s' % (row, name))
            else:
                if not self.dry_run:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy2(source, target)
                copied += 1
        self.stdout.write('%s %d, already there %d.' % ('Would copy' if self.dry_run else 'Copied', copied, already))
        self.report('In neither folder', missing)
        self.report('Not a name in the folder, left alone', outside)

    def step_check(self, options):
        storage = private_storage()
        opened, missing = 0, []
        for row, name in stored_names():
            try:
                with storage.open(name, 'rb') as handle:
                    handle.read(1)
                opened += 1
            except (OSError, SuspiciousFileOperation, ValueError):
                missing.append('%s: %s' % (row, name))
        self.stdout.write('%d files open from %s.' % (opened, storage.location))
        self.report('Could not open', missing)
        if missing:
            raise CommandError('%d files are missing.' % len(missing))

    def step_delete_public(self, options):
        root = self.private_root(options)
        deleted, kept = 0, []
        for row, name in stored_names():
            source, target = self.public(name), inside(root, name)
            if not source or not os.path.exists(source):
                continue
            if not target or not os.path.exists(target) or not filecmp.cmp(source, target, shallow=False):
                kept.append('%s: %s' % (row, name))
                continue
            if not self.dry_run:
                os.remove(source)
            deleted += 1
        self.stdout.write('%s %d public copies.' % ('Would delete' if self.dry_run else 'Deleted', deleted))
        self.report('Kept, with no identical private copy', kept)

    def step_orphans(self, options):
        known = {os.path.normpath(name) for row, name in stored_names()}
        roots = {os.path.realpath(settings.MEDIA_ROOT)}
        if settings.PRIVATE_MEDIA_ROOT:
            roots.add(os.path.realpath(settings.PRIVATE_MEDIA_ROOT))
        for root in sorted(roots):
            found = sorted(name for name in files_under(root) if name not in known)
            self.stdout.write('%s: %d files no row points at.' % (root, len(found)))
            self.report('No row', found)

    def report(self, label, names):
        for name in names:
            self.stdout.write('  %s: %s' % (label, name))
