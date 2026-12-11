"""The events app's scheduled jobs (``data/jobs.py`` runs them). Each change is logged in the event's status log with
nobody as the person who made it."""
import reversion
from django.db.models import F, Q
from django.utils import timezone

from data.jobs import every
from events.models import BaseEvent, StatusChange
from events.states import State
from events.workflow import Refused, move


def _move_each(events, to, comment):
    """Move each event, in its own revision. One that can't go, because someone just changed it, is left."""
    moved = 0
    for event in events:
        try:
            with reversion.create_revision():
                move(event, to)
                reversion.set_comment(comment)
            moved += 1
        except Refused:
            continue
    return moved


@every('mark-events-happened', minutes=15)
def mark_happened():
    """Confirmed events whose end has passed become Happened."""
    now = timezone.now()
    over = BaseEvent.objects.filter(state=State.CONFIRMED, datetime_end__lt=now).exclude(occurrences__end__gte=now)
    moved = _move_each(over, State.HAPPENED, 'Happened')
    return '%d events happened.' % moved if moved else ''


@every('close-events-with-no-bill', minutes=15)
def close_unbilled():
    """Reviewed events that need no bill close: kinds that are never billed, and those marked No bill needed."""
    candidates = BaseEvent.objects.filter(state=State.REVIEWED).filter(
        Q(kind__billable=False) | Q(no_bill_needed__isnull=False)).filter(
        billings__isnull=True, multibillings__isnull=True)
    # Only ones a review put here. An event someone reopened from Closed waits for them, and one from before statuses
    # has no review in its log (close_finished_events deals with those).
    events = []
    for event in candidates:
        last = event.status_changes.filter(to_state=State.REVIEWED).exclude(from_state=F('to_state')).first()
        if last is not None and last.from_state not in ('', State.CLOSED):
            events.append(event)
    moved = _move_each(events, State.CLOSED, 'Closed')
    return '%d events closed.' % moved if moved else ''
