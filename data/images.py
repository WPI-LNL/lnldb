"""Pictures made small on upload, as Squoosh would: turned upright, shrunk to fit a box, stripped of metadata
and saved as WebP. Used for film posters and officer photos, which are shown on public pages, and for the
private pictures of events, groups and slides."""
import os
from io import BytesIO

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from PIL import Image, ImageOps, UnidentifiedImageError

from data.storage import PrivateFileField

#: WebP quality, near Squoosh's default: no visible loss at the sizes these pictures are shown.
WEBP_QUALITY = 80
#: The only kinds of picture kept or decoded here. A form's own image check still reads the header of any kind first.
FORMATS = ('JPEG', 'PNG', 'WEBP', 'GIF')
#: The most pixels a picture may have, wide times high. A file that is small on the disk can hold far more, and reading
#: it takes four bytes of the server's memory for each. A phone's 50 or 64 megapixel photo is under this (the largest
#: are 8192 by 6144 and 9248 by 6936).
MOST_PIXELS = 65_000_000
NOT_A_PICTURE = "Use a JPEG, PNG, WebP or GIF picture."
TOO_MANY_PIXELS = "That picture has too many pixels. Use one under %d megapixels." % (MOST_PIXELS // 1_000_000)


def _opened(data):
    """The picture in ``data``, opened and not yet read: its header only. None if it has more than ``MOST_PIXELS``."""
    try:
        image = Image.open(BytesIO(data), formats=FORMATS)
    except Image.DecompressionBombError:
        return None
    if image.width * image.height > MOST_PIXELS:
        image.close()
        return None
    return image


def compress(data, max_size):
    """The picture in ``data`` as WebP bytes, no larger than ``max_size`` (width, height), or None if it is not
    one of ``FORMATS`` or has more than ``MOST_PIXELS``."""
    try:
        image = _opened(data)
        if image is None:
            return None
        image.load()
    except (UnidentifiedImageError, OSError):
        return None
    try:
        image = ImageOps.exif_transpose(image)
    except Exception:  # Pillow raises all kinds when the picture's own notes are damaged; the picture itself was read
        pass
    if image.mode.startswith('I;16'):  # 16-bit gray, whose values convert() would cut off at white
        image = image.convert('I').point([value >> 8 for value in range(65536)], 'L')
    has_alpha = image.mode in ('RGBA', 'LA', 'PA') or (image.mode == 'P' and 'transparency' in image.info)
    image = image.convert('RGBA' if has_alpha else 'RGB')
    image.thumbnail(max_size)  # shrinks only, never enlarges
    out = BytesIO()
    image.save(out, 'WEBP', quality=WEBP_QUALITY, method=6)
    return out.getvalue()


def check_picture(data):
    """Refuse a picture that is not one of ``FORMATS``, or has more than ``MOST_PIXELS``, saying which."""
    try:
        image = _opened(data)
    except (UnidentifiedImageError, OSError):
        raise ValidationError(NOT_A_PICTURE)
    if image is None:
        raise ValidationError(TOO_MANY_PIXELS)
    image.close()


def a_picture_we_keep(upload):
    """Refuse a new upload that is not one of ``FORMATS``, or has more than ``MOST_PIXELS``. A file already stored is
    not read again."""
    if upload and not upload._committed:
        upload.open('rb')
        try:
            check_picture(upload.read())
        finally:
            upload.seek(0)


def compressed(model_instance, field, max_size):
    """Shrink a field's new upload with ``compress`` before it is stored."""
    file = getattr(model_instance, field.attname)
    if file and not file._committed:
        file.open('rb')
        data = compress(file.read(), max_size)
        if data is not None:
            file.file = ContentFile(data)
            file.name = os.path.splitext(os.path.basename(file.name))[0] + '.webp'


class CompressedImageField(models.ImageField):
    """An image field that compresses each new upload with ``compress`` before it is stored. Only ``FORMATS`` are
    read, and none with more than ``MOST_PIXELS``: a form refuses anything else, and a save from code stores it as it
    came."""
    default_validators = [a_picture_we_keep]

    def __init__(self, *args, max_size=(1600, 1600), **kwargs):
        self.max_size = max_size
        super().__init__(*args, **kwargs)

    def pre_save(self, model_instance, add):
        compressed(model_instance, self, self.max_size)
        return super().pre_save(model_instance, add)

    def deconstruct(self):
        # Migrations see a plain ImageField: the column is the same, and compressing happens only in Python.
        name, path, args, kwargs = super().deconstruct()
        return name, 'django.db.models.ImageField', args, kwargs


class PrivatePictureField(PrivateFileField):
    """A picture kept in the private store, compressed like ``CompressedImageField``'s."""
    default_validators = [a_picture_we_keep]

    def pre_save(self, model_instance, add):
        compressed(model_instance, self, (1600, 1600))
        return super().pre_save(model_instance, add)

    def formfield(self, **kwargs):
        return super().formfield(**{'form_class': forms.ImageField, **kwargs})
