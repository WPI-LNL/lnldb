"""Move private uploads out of the web server's folder, one safe step at a time. Nothing is deleted until a copy in the
private folder has been checked. ``docs/develop/deploy.rst`` ("Private files") has the order to run these in.

- ``copy --to <folder>`` copies every private file there, keeping its path, so no row changes. Run it again to pick up
  files uploaded since.
- ``check`` opens every row's file from the folder the site uses now, and lists any that are missing.
- ``delete-public`` deletes the copies left in the public folder, each only if the private copy is identical.
- ``orphans`` lists attachments and finance's files (``FOLDERS``) in either folder that no row points at. It deletes
  nothing.
"""
import filecmp
import os
import shutil

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from data.storage import private_fields, private_storage

#: Where ``orphans`` looks. Private files are also kept in ``eventdocuments`` and ``access-requests``, which it leaves out.
FOLDERS = ('eventuploads', 'meeting_uploads', 'finance')


def stored_names():
    """The stored path of every private file a row points at, with the row it belongs to."""
    for model, field in private_fields():
        rows = model._default_manager.exclude(**{field.name: ''}).exclude(**{field.name: None})
        for pk, name in rows.values_list('pk', field.name):
            yield '%s %s' % (model._meta.label, pk), name


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument('step', choices=['copy', 'check', 'delete-public', 'orphans'])
        parser.add_argument('--to', help='For copy: the new private folder. Defaults to PRIVATE_MEDIA_ROOT.')
        parser.add_argument('--dry-run', action='store_true', help='Say what would happen and change nothing.')

    def handle(self, *args, **options):
        if not getattr(settings, 'MEDIA_ROOT', ''):
            raise CommandError('Files are not on this server\'s disk, so there is nothing to move.')
        self.dry_run = options['dry_run']
        getattr(self, options['step'].replace('-', '_'))(options)

    def public(self, name):
        return os.path.join(settings.MEDIA_ROOT, name)

    def private_root(self, options):
        root = options['to'] or settings.PRIVATE_MEDIA_ROOT
        if not root:
            raise CommandError('Set PRIVATE_MEDIA_ROOT, or name the folder with --to.')
        root, public = os.path.realpath(root), os.path.realpath(settings.MEDIA_ROOT)
        if root == public or root.startswith(public + os.sep):
            raise CommandError('%s is inside the public folder.' % root)
        return root

    def copy(self, options):
        root = self.private_root(options)
        copied = already = 0
        missing = []
        for row, name in stored_names():
            source, target = self.public(name), os.path.join(root, name)
            if os.path.exists(target):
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

    def check(self, options):
        storage = private_storage()
        opened, missing = 0, []
        for row, name in stored_names():
            try:
                with storage.open(name, 'rb') as handle:
                    handle.read(1)
                opened += 1
            except OSError:
                missing.append('%s: %s' % (row, name))
        self.stdout.write('%d files open from %s.' % (opened, storage.location))
        self.report('Could not open', missing)
        if missing:
            raise CommandError('%d files are missing.' % len(missing))

    def delete_public(self, options):
        root = self.private_root(options)
        deleted, kept = 0, []
        for row, name in stored_names():
            source, target = self.public(name), os.path.join(root, name)
            if not os.path.exists(source):
                continue
            if not os.path.exists(target) or not filecmp.cmp(source, target, shallow=False):
                kept.append('%s: %s' % (row, name))
                continue
            if not self.dry_run:
                os.remove(source)
            deleted += 1
        self.stdout.write('%s %d public copies.' % ('Would delete' if self.dry_run else 'Deleted', deleted))
        self.report('Kept, with no identical private copy', kept)

    def orphans(self, options):
        known = {os.path.normpath(name) for row, name in stored_names()}
        roots = {os.path.realpath(settings.MEDIA_ROOT)}
        if settings.PRIVATE_MEDIA_ROOT:
            roots.add(os.path.realpath(settings.PRIVATE_MEDIA_ROOT))
        for root in sorted(roots):
            found = []
            for folder in FOLDERS:
                for path, _folders, files in os.walk(os.path.join(root, folder)):
                    for file in files:
                        name = os.path.normpath(os.path.relpath(os.path.join(path, file), root))
                        if name not in known:
                            found.append(name)
            self.stdout.write('%s: %d files no row points at.' % (root, len(found)))
            self.report('No row', sorted(found))

    def report(self, label, names):
        for name in names:
            self.stdout.write('  %s: %s' % (label, name))
