"""Template tags that mark the rows of a list whose event is Projection's (a film), with the site's purple bar.

One query covers a whole list, or none when its events came with their ``kind``, so call ``projection_rows`` once, before
the loop::

    {% load projection_marks %}
    {% projection_rows events as films %}
    {% for event in events %}
        <tr class="{{ event|projection_class:films }}">
            <td>{{ event.event_name }}{{ event|projection_word:films }}</td>

A row can be an event, anything pointing at one (a crew chief record, hours, a report, a dict with an ``event``), one
of finance's billing items, or a search result. A multi-bill is Projection's when every event on it is a film, the rule
of finance's filter (``finance.billing.filter_items``).
"""
from django import template
from django.utils.safestring import mark_safe

from events.models import BaseEvent, events_with_projection

register = template.Library()


def _event_ids(row):
    """The ids of the events a row is about: usually one, several for a multi-bill, none for a row about
    something else."""
    row = getattr(row, 'obj', row)              # a search result
    if isinstance(row, BaseEvent):
        return {row.pk}
    if isinstance(row, dict):
        event = row.get('event')
        return {event.pk} if event else set()
    if getattr(row, 'event_id', None):
        return {row.event_id}
    events = getattr(row, 'events', None)       # a billing item, or a multi-bill's events (prefetch them)
    if hasattr(events, 'all'):
        events = list(events.all())
    if isinstance(events, (list, tuple)):
        return {event.pk for event in events}
    return set()


@register.simple_tag
def projection_rows(rows):
    """The ids of the events with projection among these rows, for the two filters below."""
    films, ids = set(), set()
    for row in rows or ():
        event = row.get('event') if isinstance(row, dict) else getattr(row, 'obj', row)
        if isinstance(event, BaseEvent) and BaseEvent._meta.get_field('kind').is_cached(event):
            films |= {event.pk} if event.is_film else set()
        else:
            ids |= _event_ids(row)
    return films | events_with_projection(ids)


def _is_projections(row, projection):
    ids = _event_ids(row) if projection else set()
    return bool(ids) and ids <= projection


@register.filter
def projection_class(row, projection):
    """``lnl-row-projection``, the class that draws the bar, if the row's event has projection."""
    return 'lnl-row-projection' if _is_projections(row, projection) else ''


@register.filter
def projection_word(row, projection):
    """The word Projection for screen readers, who can't see the bar. Goes after the event's name."""
    if _is_projections(row, projection):
        return mark_safe('<span class="visually-hidden"> (Projection)</span>')
    return ''
