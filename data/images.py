"""Public pictures made small on upload, as Squoosh would: turned upright, shrunk to fit a box, stripped of metadata
and saved as WebP. Used for film posters and officer photos, which are shown on public pages."""
import os
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import models
from PIL import Image, ImageOps, UnidentifiedImageError

#: WebP quality, near Squoosh's default: no visible loss at the sizes these pictures are shown.
WEBP_QUALITY = 80


def compress(data, max_size):
    """The picture in ``data`` as WebP bytes, no larger than ``max_size`` (width, height), or None if Pillow can't
    read it."""
    try:
        image = Image.open(BytesIO(data))
        image = ImageOps.exif_transpose(image)
    except (UnidentifiedImageError, OSError):
        return None
    has_alpha = image.mode in ('RGBA', 'LA', 'PA') or (image.mode == 'P' and 'transparency' in image.info)
    image = image.convert('RGBA' if has_alpha else 'RGB')
    image.thumbnail(max_size)  # shrinks only, never enlarges
    out = BytesIO()
    image.save(out, 'WEBP', quality=WEBP_QUALITY, method=6)
    return out.getvalue()


class CompressedImageField(models.ImageField):
    """An image field that compresses each new upload with ``compress`` before it is stored. A file Pillow can't read
    is stored as it came, so nothing uploaded is lost."""

    def __init__(self, *args, max_size=(1600, 1600), **kwargs):
        self.max_size = max_size
        super().__init__(*args, **kwargs)

    def pre_save(self, model_instance, add):
        file = getattr(model_instance, self.attname)
        if file and not file._committed:
            file.open('rb')
            data = compress(file.read(), self.max_size)
            if data is not None:
                file.file = ContentFile(data)
                file.name = os.path.splitext(os.path.basename(file.name))[0] + '.webp'
        return super().pre_save(model_instance, add)

    def deconstruct(self):
        # Migrations see a plain ImageField: the column is the same, and compressing happens only in Python.
        name, path, args, kwargs = super().deconstruct()
        return name, 'django.db.models.ImageField', args, kwargs
