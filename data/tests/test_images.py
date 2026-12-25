"""Pictures made small on upload (``data/images.py``): which ones are read at all, and odd ones that must still
come out right."""
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.fields.files import FieldFile
from django.test import SimpleTestCase
from PIL import Image

from accounts.models import ProfilePhoto
from data.images import MOST_PIXELS, TOO_MANY_PIXELS, a_picture_we_keep, compress
from projection.models import FilmShowing


def png(size):
    """A one-color PNG, a few kilobytes on the disk whatever its size."""
    out = BytesIO()
    Image.new('L', size, 120).save(out, 'PNG')
    return out.getvalue()


def _new(data, field):
    """The picture as a form hands it to the field: not stored yet."""
    file = FieldFile(None, field, 'poster.png')
    file.file = SimpleUploadedFile('poster.png', data, content_type='image/png')
    file._committed = False
    return file


class PixelLimitTests(SimpleTestCase):
    """A picture is read only if it has no more than ``MOST_PIXELS``, however small its file."""
    FIELDS = (FilmShowing._meta.get_field('poster'), ProfilePhoto._meta.get_field('img'))

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.huge, cls.poster = png((8200, 8200)), png((2200, 3400))

    def test_the_limit_is_under_the_test_picture(self):
        self.assertLess(MOST_PIXELS, 8200 * 8200)
        self.assertLess(len(self.huge), 1024 * 1024)

    def test_a_picture_with_too_many_pixels_is_refused_on_every_picture_field(self):
        for field in self.FIELDS:
            with self.subTest(field=str(field)):
                self.assertIn(a_picture_we_keep, field.validators)
                with self.assertRaisesMessage(ValidationError, TOO_MANY_PIXELS):
                    field.run_validators(_new(self.huge, field))

    def test_it_is_never_read_into_memory(self):
        self.assertIsNone(compress(self.huge, (1100, 1700)))

    def test_an_ordinary_poster_still_passes_and_is_made_small(self):
        for field in self.FIELDS:
            with self.subTest(field=str(field)):
                field.run_validators(_new(self.poster, field))
        made = Image.open(BytesIO(compress(self.poster, (1100, 1700))))
        self.assertEqual((made.format, made.size), ('WEBP', (1100, 1700)))

    def test_a_phones_largest_photos_pass(self):
        for size in ((8192, 6144), (9248, 6936)):  # what 50 and 64 megapixel phones make
            with self.subTest(size=size):
                self.FIELDS[1].run_validators(_new(png(size), self.FIELDS[1]))


class OddPictureTests(SimpleTestCase):
    def test_damaged_notes_in_a_picture_do_not_stop_its_upload(self):
        """Which way is up is read from notes in the file (EXIF). When they can't be read, the picture still can."""
        out = BytesIO()
        Image.new('RGB', (90, 60), 'navy').save(out, 'WEBP', exif=b'Exif\0\0MMno such notes')
        made = Image.open(BytesIO(compress(out.getvalue(), (45, 45))))
        self.assertEqual((made.format, made.size), ('WEBP', (45, 30)))

    def test_a_clear_background_stays_clear(self):
        for mode in ('RGBA', 'LA', 'P'):
            out = BytesIO()
            if mode == 'P':
                Image.new('P', (40, 40), 0).save(out, 'GIF', transparency=0)
            else:
                Image.new(mode, (40, 40)).save(out, 'PNG')
            made = Image.open(BytesIO(compress(out.getvalue(), (40, 40))))
            self.assertEqual(made.convert('RGBA').getpixel((20, 20))[3], 0, mode)

    def test_a_16_bit_gray_picture_keeps_its_grays(self):
        out = BytesIO()
        Image.new('I;16', (40, 40), 0x8000).save(out, 'PNG')
        made = Image.open(BytesIO(compress(out.getvalue(), (40, 40)))).convert('L')
        self.assertAlmostEqual(made.getpixel((20, 20)), 0x80, delta=3)
