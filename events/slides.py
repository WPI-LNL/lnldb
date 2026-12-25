"""The GBM slides: one picture per slide of a deck, 1920 by 1080, to show full screen and to paste into the meeting's
PowerPoint (``docs/plans/gbm-slides.md``). Drawn with Pillow and its own font, so it needs nothing more on a server or a
laptop. Everything on a slide comes from ``events.decks.slide``, read from the event each time.
"""
import io
import zipfile

from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 1920, 1080
MARGIN = 96
PHOTO = 760  # the picture's width, at the right
#: LNL's yellow on the navbar's near-black (DESIGN.md)
BLACK, YELLOW, WHITE, GRAY = '#1c1c1c', '#ffe303', '#ffffff', '#b8b8b8'
#: How small a too-full slide's type may get, as a share of its normal size: still read across a room.
SCALES = (1, 0.9, 0.8, 0.7)


def _font(size):
    return ImageFont.load_default(size=size)


def _wrap(draw, text, font, width):
    """``text`` in lines no wider than ``width``. A word longer than a line stands alone."""
    lines = []
    for paragraph in str(text).splitlines() or ['']:
        line = ''
        for word in paragraph.split():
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
    except (OSError, ValueError):
        return None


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
    for department in slide['departments']:
        write('%s · %s' % (department['label'], department['chief'] or 'Crew chief wanted'), 40, YELLOW, bold=True)
        if department['pitch']:
            write(department['pitch'], 30, WHITE, most=3)
        if department['services']:
            write(' · '.join(department['services']), 26, GRAY, most=2)
        out.y += int(14 * scale)
    return image, out.full


def draw(slide):
    """One slide as a PNG, in bytes, with its type made smaller step by step until everything fits (``SCALES``); past
    the smallest it stops at the bottom."""
    photo = _picture(slide['picture'])
    for scale in SCALES:
        image, full = _layout(slide, photo, scale)
        if not full:
            break
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def deck(slides):
    """Every slide as a PNG, numbered in the deck's order, in one zip file, in bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for number, slide in enumerate(slides, start=1):
            archive.writestr('%02d-%s.png' % (number, slugify(slide['title'])[:60] or 'event'), draw(slide))
    return buffer.getvalue()
