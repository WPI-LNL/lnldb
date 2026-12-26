"""``slack`` filter: turns ``#channel`` in text into a link to that Slack channel."""
import re

from django import template
from django.template.defaultfilters import stringfilter

register = template.Library()

#: Channel names are lower case with a letter in them, and start a word: not the end of a web address, a heading or a number.
regex = re.compile(r'(?<![^\s(*_>])(?<!\]\()#(?P<channel_id>(?=[\d_-]*[a-z])[a-z0-9_-]{3,80})(?![\w-])')


@register.filter
@stringfilter
def slack(value):
    """Turns each ``#channel`` in the text into a Markdown link to that Slack channel. Use it before ``markdown``."""
    from data.models import ClubDetails
    if not regex.search(value):
        return value
    workspace = ClubDetails.load().slack_url.rstrip('/')
    return regex.sub(lambda match: '[#%s](%s/app_redirect?channel=%s)' % (match[1], workspace, match[1]), value)
