"""Public pictures made small on upload, as Squoosh would: turned upright, shrunk to fit a box, stripped of metadata
and saved as WebP. Used for film posters and officer photos, which are shown on public pages."""
import os
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from PIL import Image, ImageOps, UnidentifiedImageError

#: WebP quality, near Squoosh's default: no visible loss at the sizes these pictures are shown.
WEBP_QUALITY = 80
#: The only kinds of picture kept or decoded here. A form's own image check still reads the header of any kind first.
FORMATS = ('JPEG', 'PNG', 'WEBP', 'GIF')


def compress(data, max_size):
    """The picture in ``data`` as WebP bytes, no larger than ``max_size`` (width, height), or None if it is not
    one of ``FORMATS``."""
    try:
        image = Image.open(BytesIO(data), formats=FORMATS)
        image = ImageOps.exif_transpose(image)
    except (UnidentifiedImageError, OSError):
        return None
    has_alpha = image.mode in ('RGBA', 'LA', 'PA') or (image.mode == 'P' and 'transparency' in image.info)
    image = image.convert('RGBA' if has_alpha else 'RGB')
    image.thumbnail(max_size)  # shrinks only, never enlarges
    out = BytesIO()
    image.save(out, 'WEBP', quality=WEBP_QUALITY, method=6)
    return out.getvalue()


def a_picture_we_keep(upload):
    """Refuse a new upload that is not one of ``FORMATS``. A file already stored is not read again."""
    if upload and not upload._committed:
        upload.open('rb')
        try:
            Image.open(BytesIO(upload.read()), formats=FORMATS).close()
        except (UnidentifiedImageError, OSError):
            raise ValidationError("Use a JPEG, PNG, WebP or GIF picture.")
        finally:
            upload.seek(0)


class CompressedImageField(models.ImageField):
    """An image field that compresses each new upload with ``compress`` before it is stored. Only ``FORMATS`` are
    read: a form refuses anything else, and a save from code stores it as it came."""
    default_validators = [a_picture_we_keep]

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
