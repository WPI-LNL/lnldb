"""Where uploaded files are kept.

Two stores. The public one (``MEDIA_ROOT``, Django's default) holds film posters and officers' photos, which the web
server may hand to anyone. The private one (``PRIVATE_MEDIA_ROOT``) holds files only some people may open: event and
meeting attachments, saved event documents, sent invoices, receipts, uploaded bank exports and card access request files
(they hold WPI IDs). Nothing but the site reads it, and a private file is only ever sent by a view that checks
permission first (``data.views.serve_file``, ``finance:receipt``).

``manage.py private_files`` moves existing files from one to the other. ``docs/develop/deploy.rst`` has the steps.

``HashedStaticStorage`` is for the site's own styles and scripts, not uploads.
"""
import os
import re

from django.conf import settings
from django.contrib.staticfiles.storage import ManifestStaticFilesStorage
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, storages
from django.db import models, transaction
from django.db.models.signals import post_delete, pre_save
from django.utils.crypto import get_random_string


class OverwriteStorage(FileSystemStorage):
    """File storage that replaces a file of the same name instead of saving a renamed copy."""

    def get_available_name(self, name, max_length=None):
        if self.exists(name):
            os.remove(os.path.join(settings.MEDIA_ROOT, name))
        return name


class HashedStaticStorage(ManifestStaticFilesStorage):
    """The site's styles, scripts and pictures, each served under a name that changes with what is in it
    (``lnl.3f2a9c.js``). A browser may then keep a file for good and still gets the new one after a release, and a page
    never runs last week's script. ``collectstatic`` makes the names, and leaves the comments out of the stylesheets.
    With ``DEBUG`` on, or for a file ``collectstatic`` hasn't seen, the address is the plain name."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._urls = {}

    def url(self, name, force=False):
        # A page names about thirty files, and working out each address again was 2 ms of every request. The names are
        # read once, when the site starts, so an address is kept until collectstatic runs in this process.
        key = (name, force or not settings.DEBUG)
        if key not in self._urls:
            self._urls[key] = super().url(name, force)
        return self._urls[key]

    def save_manifest(self):
        super().save_manifest()
        self._urls.clear()

    def stored_name(self, name):
        # Django would work out a name here and link to a file that isn't there.
        return super().stored_name(name) if self.hash_key(self.clean_name(name)) in self.hashed_files else name

    def _save(self, name, content):
        if name.endswith('.css'):
            # Working out the hashed name read the file to its end, so start again from the top.
            content.seek(0)
            css = content.read().decode('utf-8')
            content = ContentFile(re.sub(r'/\*(?!!).*?\*/', '', css, flags=re.DOTALL).encode('utf-8'))
        return super()._save(name, content)


class PrivateStorage(FileSystemStorage):
    """The private folder on the server's disk. With no ``PRIVATE_MEDIA_ROOT`` set, it is the public folder, so a
    server keeps working until its files are moved. Read each time rather than cached, so tests can point it elsewhere."""

    @property
    def base_location(self):
        return settings.PRIVATE_MEDIA_ROOT or settings.MEDIA_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def inside_public(folder):
    """Whether a folder is the public one or sits inside it, where the web server would hand its files to anyone."""
    folder, public = os.path.realpath(folder), os.path.realpath(settings.MEDIA_ROOT)
    return folder == public or folder.startswith(public + os.sep)


def private_storage():
    """The store for private files: ``PrivateStorage`` on a server's own disk, or the S3 bucket."""
    return storages['private']


class PrivateFieldFile(models.fields.files.FieldFile):
    """A private file's address is the page that checks permission and sends it, never its place in the store. The
    model says which page in ``private_file_url``. Every link goes through ``url``, the upload box's included."""

    @property
    def url(self):
        self._require_file()
        if self.instance.pk is None:
            return ''
        return self.instance.private_file_url()


class PrivateFileField(models.FileField):
    """A file field kept in the private store."""
    attr_class = PrivateFieldFile

    def __init__(self, *args, **kwargs):
        kwargs['storage'] = private_storage
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        # Migrations see a plain FileField: the column is the same, and which folder a server uses is its own setting.
        name, path, args, kwargs = super().deconstruct()
        kwargs.pop('storage', None)
        return name, 'django.db.models.FileField', args, kwargs


def random_file_name(filename):
    """A stored name nobody can guess, with nothing of the name it was uploaded under: a web server goes by a file's
    extension, and these files are only ever sent by a view, under a name the row keeps. Save that name beside it."""
    return get_random_string(32)


def delete_files_with_rows(model, field_name):
    """Delete a file from the store when its row is deleted or takes a different file. Without this the file would stay
    on the server for good."""

    def remove(stored):
        storage, name = stored.storage, stored.name
        transaction.on_commit(lambda: storage.delete(name))

    def on_delete(sender, instance, **kwargs):
        stored = getattr(instance, field_name)
        if stored:
            remove(stored)

    def on_save(sender, instance, raw=False, **kwargs):
        if raw or not instance.pk:
            return
        before = sender._default_manager.filter(pk=instance.pk).first()
        if before is None:
            return
        old, new = getattr(before, field_name), getattr(instance, field_name)
        if old and old.name != new.name:
            remove(old)

    uid = '%s.%s' % (model._meta.label, field_name)
    post_delete.connect(on_delete, sender=model, weak=False, dispatch_uid=uid + '.delete')
    pre_save.connect(on_save, sender=model, weak=False, dispatch_uid=uid + '.save')


def private_fields():
    """Every private file field on the site, as ``(model, field)``."""
    from django.apps import apps
    return [(model, field) for model in apps.get_models() for field in model._meta.local_fields
            if isinstance(field, PrivateFileField)]
