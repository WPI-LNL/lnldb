"""The mark an event called off carries wherever a list says its status: the slashed circle, so a canceled or declined
event never reads as one that was closed. Put it before the word::

    {% load status_marks %}
    <td>{{ event|off_mark }}{{ event.status }}</td>

The calendars draw one hollow and struck through, and its status label on the event page is hollow (lnl-theme.css).
"""
from django import template
from django.utils.safestring import mark_safe

from events.states import OFF

register = template.Library()


@register.filter
def off_mark(event):
    """The slashed circle, held to the word after it, when the event was canceled or declined; nothing otherwise. A
    canceled event whose costs are billed has a status that says where its bill is, so the word Canceled goes first."""
    mark = '<span class="bi bi-slash-circle lnl-off-mark" aria-hidden="true"></span>&nbsp;'
    if getattr(event, 'state', None) in OFF:
        return mark_safe(mark)
    return mark_safe(mark + 'Canceled · ') if getattr(event, 'costs_billed', False) else ''
