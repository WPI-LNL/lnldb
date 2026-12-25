"""Markdown to HTML, for everything people write on the site: the ``|markdown`` filter in templates and the letters in
``emails/letters.py`` both call ``render``.

``TEMPLATES`` in the settings loads this module under django-markdown-deux's name for its own tags, so a template still
says ``{% load markdown_deux_tags %}``. The styles are ``MARKDOWN_DEUX_STYLES``.
"""
import re
from urllib.parse import unquote, urlsplit

import html5lib
from django import template
from django.conf import settings
from django.utils.html import linebreaks
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe
from html5lib.constants import namespaces
from html5lib.filters import sanitizer
from markdown_deux import markdown

register = template.Library()

# markdown2 takes longer the longer the text is and the more of these it holds, so text past the limits below is shown as
# typed. 20,000 characters may hold 300 of them, and no text is formatted past 40,000. Table bars and tildes cost less, so 5
# of those count as one, and 20 stars or new lines. Long meeting minutes stay well inside.
_MARKS = re.compile(r'[\[`@\\<]|://|www\.')
_TABLE_MARKS = re.compile(r'[|~]')
_LIGHT_MARKS = re.compile(r'[*_\n]')
MOST_WORK = 20000 * 300
LONGEST = 40000

# All the HTML our Markdown makes. Any other element is shown as text and any other attribute dropped, so what goes on a
# page is decided here and not by markdown2.
ELEMENTS = frozenset((namespaces['html'], name) for name in (
    'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'blockquote', 'pre', 'code', 'em', 'strong', 's', 'del',
    'strike', 'a', 'img', 'br', 'hr', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'input'))
#: What a picture's address ends in. Anything else in a picture's place is shown as a link.
PICTURES = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.avif')
ATTRIBUTES = frozenset((None, name) for name in ('href', 'src', 'alt', 'title', 'align', 'start', 'style', 'checked'))


def _too_much(text):
    marks = (len(_MARKS.findall(text)) + len(_TABLE_MARKS.findall(text)) // 5
             + len(_LIGHT_MARKS.findall(text)) // 20)
    return len(text) > LONGEST or marks * len(text) > MOST_WORK


def _a_picture_here(src):
    """Whether an address is a picture file of this site: on it, named as a picture and with nothing after a "?". It is
    read as typed and again with each ``%XX`` as the character it stands for, which is how the site reads an address. Of
    ``ALLOWED_HOSTS`` only the first is this site: the others hold other people's pages."""
    if not src or not url_has_allowed_host_and_scheme(src, set(settings.ALLOWED_HOSTS[:1])):
        return False
    return all(not address.query and address.path.lower().endswith(PICTURES)
               for address in (urlsplit(src), urlsplit(unquote(src))))


def _only_pictures_here(tokens):
    """A picture from another site becomes a link to it, so opening a page asks no other site for anything. So does one
    whose address is not a picture file: a page that shows it would ask for that address as whoever is reading."""
    links = 0
    for token in tokens:
        if token.get('name') == 'a':
            links += 1 if token['type'] == 'StartTag' else -1
        if token.get('name') != 'img' or _a_picture_here(token['data'].get((None, 'src'))):
            yield token
            continue
        src, words = token['data'].get((None, 'src')), token['data'].get((None, 'alt'))
        link = {'name': 'a', 'namespace': namespaces['html']}
        if src and not links:  # inside a link, its words are enough
            yield dict(link, type='StartTag', data={(None, 'href'): src})
        yield {'type': 'Characters', 'data': words or src or ''}
        if src and not links:
            yield dict(link, type='EndTag')


def _only_check_boxes(tokens):
    """The one input a page may have is a list's check box ("- [x]"), which nobody can tick."""
    for token in tokens:
        if token.get('name') == 'input':
            box = {(None, 'type'): 'checkbox', (None, 'disabled'): ''}
            if (None, 'checked') in token['data']:
                box[(None, 'checked')] = ''
            token['data'] = box
        yield token


def clean(html):
    """``html`` with only the elements and attributes above, links only to web, email and phone addresses and to this
    site, and pictures only from this site's picture files. Of CSS it keeps ``text-align``, for a table's columns, and
    html5lib always lets a small margin or a plain color through."""
    # html5lib calls its sanitizer deprecated, but is installed already for WeasyPrint. If it ever goes, use nh3 with the
    # same lists. "data" is listed only because html5lib fails on one it isn't told of: with no content type allowed, it
    # drops them all.
    tokens = sanitizer.Filter(
        html5lib.getTreeWalker('etree')(html5lib.parseFragment(html)),
        allowed_elements=ELEMENTS, allowed_attributes=ATTRIBUTES, allowed_css_properties=frozenset(['text-align']),
        allowed_css_keywords=frozenset(), allowed_svg_properties=frozenset(),
        allowed_protocols=frozenset(['http', 'https', 'mailto', 'tel', 'data']), allowed_content_types=frozenset())
    # "<" is escaped inside attributes too: emails/letters.py finds tags in the result with a pattern.
    return html5lib.serializer.HTMLSerializer(
        quote_attr_values='always', omit_optional_tags=False, use_trailing_solidus=True, escape_lt_in_attrs=True).render(
            _only_check_boxes(_only_pictures_here(tokens)))


def render(text, style='default'):
    """Markdown as HTML that is safe to put on a page. Text that would take too long, or is nested too deep, is shown as
    typed, with its line breaks."""
    text = str(text or '')
    if not _too_much(text):
        try:
            return mark_safe(clean(markdown(text, style)))
        except RecursionError:
            pass
    return mark_safe(linebreaks(text, autoescape=True))


@register.filter(name='markdown', is_safe=True)
def markdown_filter(value, style='default'):
    """``{{ text|markdown }}``, or ``{{ text|markdown:"notes" }}`` for another style."""
    return render(value, style)
