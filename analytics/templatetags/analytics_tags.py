"""``{% analytics_box event %}``: the small Analytics box on an event's page, for people who classify for analytics.

The event page loads this library rather than importing analytics, so events stays unaware of it in its code.
"""
from django import template

from analytics.facts import CALLED_OFF, NOT_COUNTED_KIND, NOT_COUNTED_LEFT_OUT, NOT_COUNTED_OFF, stage_of
from analytics.forms import ExclusionForm
from analytics.models import EventExclusion
from events.clients import can_see_type
from finance.models import TYPE_SOURCE_WORDS, client_type_answer

register = template.Library()


@register.inclusion_tag('analytics/_event_box.html', takes_context=True)
def analytics_box(context, event):
    """Whether the event counts in analytics and why, its client type and where that came from, and the way to leave it
    out or put it back. Nothing for anyone without ``analytics.edit_analytics``."""
    request = context.get('request')
    if request is None or not request.user.has_perm('analytics.edit_analytics'):
        return {'show': False}
    excluded = EventExclusion.objects.filter(event=event).first()
    if not event.kind.counts_in_stats:
        why_not = NOT_COUNTED_KIND
    elif stage_of(event) == CALLED_OFF:
        why_not = NOT_COUNTED_OFF
    elif excluded is not None:
        why_not = NOT_COUNTED_LEFT_OUT
    else:
        why_not = ''
    answer = client_type_answer(event)
    # The event's Billing panel says what sort of client it counts as to those who see it, with the way to change it,
    # so the box only says it to the rest.
    shown_in_billing = request.user.has_perm('events.view_event_billing', event) and can_see_type(request.user)
    return {'show': True, 'event': event, 'why_not': why_not, 'excluded': excluded, 'answer': answer,
            'source': TYPE_SOURCE_WORDS[answer.source], 'form': ExclusionForm(), 'request': request,
            'kind_counts': event.kind.counts_in_stats, 'show_type': not shown_in_billing}
