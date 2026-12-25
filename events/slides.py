"""The slides of a call for crew chiefs: one picture per card, 1920 by 1080, for the general body meeting and to paste into
its deck (``docs/plans/cc-interest.md``, C14). Drawn with Pillow and its own font, so it needs nothing more on a server
or a laptop. Everything on a slide comes from the card (``events.calls.card``), so nothing is typed twice.
"""
import io
import zipfile

from django.utils import formats, timezone
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 1920, 1080
MARGIN = 96
PHOTO = 760  # the picture's width, at the right
#: LNL's yellow on the navbar's near-black (DESIGN.md)
BLACK, YELLOW, WHITE, GRAY = '#1c1c1c', '#ffe303', '#ffffff', '#b8b8b8'
WHERE = "Answer at lnl.wpi.edu, under Events, Crew chief calls"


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


def _when(card):
    if not card['starts']:
        return ''
    starts, ends = timezone.localtime(card['starts']), timezone.localtime(card['ends'])
    text = formats.date_format(starts, 'D M j, g:i A')
    if ends.date() != starts.date():
        text += ' to %s' % formats.date_format(ends, 'D M j')
    return text


def draw(card):
    """One card as a PNG, in bytes."""
    image = Image.new('RGB', (WIDTH, HEIGHT), BLACK)
    pen = ImageDraw.Draw(image)
    right = WIDTH - MARGIN
    picture = card['option'].picture
    if picture:
        try:
            with picture.open('rb') as handle:
                photo = ImageOps.fit(ImageOps.exif_transpose(Image.open(handle)).convert('RGB'), (PHOTO, HEIGHT))
            image.paste(photo, (WIDTH - PHOTO, 0))
            right = WIDTH - PHOTO - MARGIN
        except (OSError, ValueError):
            pass  # a missing or broken picture leaves the slide without one
    pen.rectangle((0, 0, 16, HEIGHT), fill=YELLOW)
    footer = _font(28)
    pen.text((MARGIN, HEIGHT - MARGIN), WHERE, font=footer, fill=GRAY)
    out = _Writer(pen, MARGIN, right - MARGIN, MARGIN - 16, HEIGHT - MARGIN - 48)
    out.write('CREW CHIEFS WANTED', 30, YELLOW, bold=True, after=12)
    out.write(card['item'], 76, WHITE, bold=True, most=2, after=8)
    out.write(' · '.join(part for part in [_when(card), str(card['place'] or '')] + card['clients'] if part),
              36, GRAY, most=2, after=4)
    if not card['confirmed']:
        out.write('Not confirmed yet', 30, YELLOW, after=4)
    for department, services in card['departments']:
        out.write('%s: %s' % (department, ' · '.join(service.longname for service in services)), 28, GRAY, most=2)
    out.y += 28
    for choice in card['choices']:
        out.write(choice, 44, YELLOW, bold=True)
        if choice.pitch:
            out.write(choice.pitch, 32, WHITE, most=3)
        if choice.booked:
            out.write(' · '.join(service.longname for service in choice.booked), 28, GRAY, most=2)
        out.y += 16
        if out.full:
            break
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def deck(cards):
    """Every card as a PNG, numbered in the call's order, in one zip file, in bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for number, card in enumerate(cards, start=1):
            archive.writestr('%02d-%s.png' % (number, slugify(str(card['item']))[:60] or 'event'), draw(card))
    return buffer.getvalue()
