"""Turn ``@123`` in text into a link to event 123, as HTML (``eventlink``) or Markdown (``mdeventlink``).

Based on http://greenash.net.au/thoughts/2010/06/an-inline-image-django-template-filter/. Both filters find events of
both event models. ``@`` with an ID that matches nothing, or an event hidden from members, stays plain text, because a
filter can't tell who is reading.

No template uses these filters now.
"""
import re

from django import template
from django.template.defaultfilters import stringfilter
from django.urls.base import reverse
from django.utils.html import escape

from events.models import BaseEvent
from events.visibility import LISTED

register = template.Library()

regex = re.compile(r'@(?P<eventid>\d+)')


def link_events(value, targeturlname, make_link):
    """Replace each ``@<id>`` in ``value`` with ``make_link(event name, url)``."""
    def replace(match):
        event = BaseEvent.objects.filter(pk=match.group('eventid'), visibility__in=LISTED).first()
        if event is None:
            return match.group()
        return make_link(event.event_name, reverse(targeturlname or "events:detail", args=(event.id,)))
    return regex.sub(replace, value)


@register.filter
@stringfilter
def eventlink(value, targeturlname=None):
    """Replace each ``@<id>`` with an HTML link to the event, labelled with its name."""
    return link_events(value, targeturlname, lambda name, url: '<a href="%s">@%s</a>' % (url, escape(name)))


@register.filter
@stringfilter
def mdeventlink(value, targeturlname=None):
    """``eventlink`` for Markdown: writes Markdown links, so ``|markdown`` can follow it."""
    return link_events(value, targeturlname, lambda name, url: '[@%s](%s)' % (name, url))
