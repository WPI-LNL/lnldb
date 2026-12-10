"""File storage that overwrites."""
from django.core.files.storage import FileSystemStorage
from django.conf import settings

import os


class OverwriteStorage(FileSystemStorage):
    """File storage that replaces a file of the same name instead of saving a renamed copy."""

    def get_available_name(self, name, max_length=None):
        if self.exists(name):
            os.remove(os.path.join(settings.MEDIA_ROOT, name))
        return name
