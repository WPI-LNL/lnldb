"""``{% letter %}``: draws the words of a letter that is a part of an email (``emails/letters.py``), such as the crew
chief's resources. ``{% letter "survey" "html" event=event.event_name %}`` gives the HTML, and ``"text"`` the plain-text
part; the other arguments fill its placeholders. The preview and the editor pass unsaved words in ``letter_words``.

``|letter_html`` and ``|letter_text`` draw what somebody typed for one email (a meeting notice's message) the way a
letter's body is drawn, so it keeps the emails' rules too: styles on each tag, bare links made links, no ``@name`` made
a link into the site, and a text part with no stars in it."""
from django import template
from django.utils.safestring import mark_safe

from emails import letters

register = template.Library()


@register.simple_tag(takes_context=True)
def letter(context, key, part='html', **values):
    words = (context.get('letter_words') or {}).get(key) or letters.words(key)
    if part == 'html':
        # The values are what people typed, such as an event's name, so they are text, never Markdown
        body = letters.fill(words[1], {name: letters.escape_markdown(value) for name, value in values.items()})
        return mark_safe(letters.to_html(body))
    return letters.to_text(letters.fill(words[1], values))


@register.filter
def letter_html(text):
    return mark_safe(letters.to_html(text or ''))


@register.filter
def letter_text(text):
    return letters.to_text(text or '')
