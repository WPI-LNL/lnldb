"""The GBM slides: one picture per slide of a deck, 1920 by 1080, to show full screen and to paste into the meeting's
PowerPoint (``docs/plans/gbm-slides.md``). Drawn with Pillow and a font kept in the repository, so it needs nothing more
on a server or a laptop. Everything on a slide comes from ``events.decks.slide``, read from the event each time.
"""
import functools
import io
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.cache import cache, caches
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 1920, 1080
FONT = Path(__file__).resolve().parent.parent / 'static' / 'fonts' / 'HelveticaNeue.ttf'
MARGIN = 96
PHOTO = 760  # the picture's width, at the right
#: LNL's yellow on the navbar's near-black (DESIGN.md)
BLACK, YELLOW, WHITE, GRAY = '#1c1c1c', '#fff204', '#ffffff', '#b8b8b8'
#: How small a too-full slide's type may get, as a share of its normal size: still read across a room.
SCALES = (1, 0.9, 0.8, 0.7, 0.6)
#: Seconds a drawn slide is kept, and whether one fits. A slide that says something new is drawn anew at once.
KEEP_DRAWN, KEEP_FITS = 60 * 60, 24 * 60 * 60


@functools.lru_cache
def _font(size):
    # Not Pillow's own font, which has no accented letters or dashes and draws a box for each.
    return ImageFont.truetype(FONT, size)


def _wrap(draw, text, font, width):
    """``text`` in lines no wider than ``width``. A word longer than a line is cut to fit."""
    def pieces(word):
        while len(word) > 1 and draw.textlength(word, font=font) > width:
            end = 1
            while draw.textlength(word[:end + 1], font=font) <= width:
                end += 1
            yield word[:end]
            word = word[end:]
        yield word

    lines = []
    for paragraph in str(text).splitlines() or ['']:
        line = ''
        for word in (piece for word in paragraph.split() for piece in pieces(word)):
            trial = ('%s %s' % (line, word)).strip()
            if line and draw.textlength(trial, font=font) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


class _Writer:
    """Writes lines down the slide, and stops at ``bottom``."""

    def __init__(self, draw, left, width, top, bottom):
        self.draw, self.left, self.width, self.y, self.bottom = draw, left, width, top, bottom
        self.full = False

    def write(self, text, size, color, bold=False, most=None, after=0):
        font = _font(size)
        lines = _wrap(self.draw, text, font, self.width)
        if most and len(lines) > most:
            lines = lines[:most]
            lines[-1] = lines[-1].rstrip('.,;: ') + '...'
        step = int(size * 1.25)
        for line in lines:
            if self.y + step > self.bottom:
                self.full = True
                return
            self.draw.text((self.left, self.y), line, font=font, fill=color, stroke_width=1 if bold else 0,
                           stroke_fill=color)
            self.y += step
        self.y += after


def _picture(picture):
    """The picture cut to the slide's right side, or None when its file is missing or broken."""
    if not picture:
        return None
    try:
        with picture.open('rb') as handle:
            return ImageOps.fit(ImageOps.exif_transpose(Image.open(handle)).convert('RGB'), (PHOTO, HEIGHT))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _under(service, label):
    """A service's name under its department's heading, without the department's name again: Lighting Level 2 under
    Lighting is Level 2."""
    if service.lower().startswith(label.lower() + ' '):
        return service[len(label) + 1:]
    return service


def _layout(slide, photo, scale):
    """The slide drawn with its type at ``scale``, and whether it ran out of room."""
    image = Image.new('RGB', (WIDTH, HEIGHT), BLACK)
    pen = ImageDraw.Draw(image)
    right = WIDTH - MARGIN
    if photo is not None:
        image.paste(photo, (WIDTH - PHOTO, 0))
        right = WIDTH - PHOTO - MARGIN
    pen.rectangle((0, 0, 16, HEIGHT), fill=YELLOW)
    out = _Writer(pen, MARGIN, right - MARGIN, MARGIN - 16, HEIGHT - MARGIN)

    def write(text, size, color, **kwargs):
        if 'after' in kwargs:
            kwargs['after'] = int(kwargs['after'] * scale)
        out.write(text, int(size * scale), color, **kwargs)

    if slide['off']:
        write('CANCELED', 44, YELLOW, bold=True, after=12)
    else:
        write('CREW CHIEFS WANTED' if slide['wanted'] else 'COMING UP', 30, YELLOW, bold=True, after=12)
    write(slide['title'], 76, WHITE, bold=True, most=2, after=8)
    details = ' · '.join(part for part in (slide['when'], slide['where']) if part)
    if details:
        write(details, 36, GRAY, most=2, after=4)
    if not slide['confirmed'] and not slide['off']:
        write('Not confirmed yet', 30, YELLOW, after=4)
    if slide['line']:
        write(slide['line'], 34, WHITE, most=2, after=4)
    for part in slide['parts']:
        write(part, 28, GRAY, most=1)
    out.y += int(24 * scale)
    heading = None
    for department in slide['departments']:
        # A split department has a line per role in a row: one heading over them all.
        name = str(department.get('department') or department['label'])
        if name != heading:
            if heading is not None:
                out.y += int(14 * scale)
            write(name, 40, YELLOW, bold=True, after=2)
            heading = name
        if department['services']:
            write(' · '.join(_under(service, name) for service in department['services']), 28, GRAY,
                  most=2)
        chief = ' · '.join(filter(None, [department['chief'] or 'Crew chief wanted', department.get('role')]))
        write(chief, 30, WHITE if department['chief'] else YELLOW)
        if department['pitch']:
            write(department['pitch'], 28, WHITE, most=3)
    return image, out.full


def _drawn(slide):
    """One slide with its type made smaller step by step until everything fits (``SCALES``); past the smallest it stops
    at the bottom."""
    photo = _picture(slide['picture'])
    for scale in SCALES:
        image, full = _layout(slide, photo, scale)
        if not full:
            break
    return image


def draw(slide):
    """One slide as a PNG, in bytes, to paste into PowerPoint."""
    buffer = io.BytesIO()
    _drawn(slide).save(buffer, 'PNG')
    return buffer.getvalue()


def _cache():
    """Drawn slides are kept in a small cache of their own, since each is large (``CACHES`` in the settings)."""
    return caches['slides' if 'slides' in settings.CACHES else 'default']


def for_page(slide, mark):
    """One slide to show on a page, as (bytes, content type): a JPEG when it has a picture, a third of the PNG's size.
    ``mark`` stands for everything the slide says (``decks.fingerprint``), so whoever may see it gets the one already
    drawn. The caller checks they may."""
    kept = _cache().get(mark)
    if kept is None:
        buffer = io.BytesIO()
        if slide['picture']:
            _drawn(slide).save(buffer, 'JPEG', quality=90, subsampling=0)  # full color, or small yellow type smears
        else:
            _drawn(slide).save(buffer, 'PNG')
        kept = buffer.getvalue(), 'image/jpeg' if slide['picture'] else 'image/png'
        _cache().set(mark, kept, KEEP_DRAWN)
    return kept


def fits(slide, mark=None):
    """Whether everything on a slide fits at the smallest type ``draw`` uses. Lays it out once, without its picture's
    pixels, only the room it takes, and with its ``mark`` (``decks.fingerprint``) remembers the answer."""
    if mark:
        return cache.get_or_set('slide-fits-' + mark, lambda: fits(slide), KEEP_FITS)
    room = Image.new('RGB', (PHOTO, HEIGHT)) if slide['picture'] else None
    return not _layout(slide, room, SCALES[-1])[1]


def deck(slides):
    """Slides as PNGs in one zip file, in bytes, given as (number in the deck, slide) so a download of some of them
    keeps the numbers of their places."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for number, slide in slides:
            archive.writestr('%02d-%s.png' % (number, slugify(slide['title'])[:60] or 'event'), draw(slide))
    return buffer.getvalue()
