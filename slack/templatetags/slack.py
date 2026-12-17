"""``slack`` filter: turns ``#channel`` in text into a link to that Slack channel."""
import re

from django import template
from django.template.defaultfilters import stringfilter

register = template.Library()

regex = re.compile(r'#(?P<channel_id>[\w-]{3,})')


@register.filter
@stringfilter
def slack(value):
    """ Returns a html link to any Slack channels mentioned in the text (must be prefixed with #) """
    return regex.sub(r'[#\g<channel_id>](https://wpilnl.slack.com/app_redirect?channel=\g<channel_id>)', value)
