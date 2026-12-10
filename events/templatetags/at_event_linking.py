"""Turn ``@123`` in text into a link to event 123, as HTML (``eventlink``) or Markdown (``mdeventlink``).

Based on http://greenash.net.au/thoughts/2010/06/an-inline-image-django-template-filter/. Both filters look up the
2012 ``Event`` model, so ``@`` and the ID of a 2019 event stays plain text.
"""
import re

from django import template
from django.template.defaultfilters import stringfilter
from django.urls.base import reverse

from events.models import Event

register = template.Library()

regex = re.compile(r'@(?P<eventid>\d+)')


@register.filter
@stringfilter
def eventlink(value, targeturlname=None):
    """Replace each ``@<id>`` with an HTML link to the event, labelled with its name."""
    new_value = value
    it = regex.finditer(value)
    for m in it:
        r = m.groupdict()
        try:
            event = Event.objects.get(pk=r['eventid'])
            if targeturlname:
                new_value = new_value.replace(m.group(), '<a href="%s">@%s</a>' % (
                    reverse(targeturlname, args=(event.id,)), event.event_name))
            else:
                new_value = new_value.replace(m.group(), '<a href="%s">@%s</a>' % (
                    reverse("events:detail", args=(event.id,)), event.event_name))
        except Event.DoesNotExist:
            pass
    return new_value


@register.filter
@stringfilter
def mdeventlink(value, targeturlname=None):
    """``eventlink`` for Markdown: writes Markdown links, so ``|markdown`` can follow it."""
    new_value = value
    it = regex.finditer(value)
    for m in it:
        r = m.groupdict()
        try:
            event = Event.objects.get(pk=r['eventid'])
            if targeturlname:
                new_value = new_value.replace(m.group(), '[@%s](%s)' % (
                    event.event_name, reverse(targeturlname, args=(event.id,))))
            else:
                new_value = new_value.replace(m.group(), '[@%s](%s)' % (
                    event.event_name, reverse("events:detail", args=(event.id,))))
        except Event.DoesNotExist:
            pass
    return new_value
