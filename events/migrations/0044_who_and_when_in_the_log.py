"""Puts who approved, reviewed, closed and cancelled each event, and when, in the status log, before 0045 drops the old
columns that held it.

0028 gave every event one entry for the status it was given, dated the day of that upgrade. Where an old column says when
that really happened, the entry takes its date and person. The earlier steps it passed through get entries of their own.

Going back fills the old columns in again from the status and the log, and removes the entries made here.
"""
import datetime

from django.db import migrations

GIVEN = 'Set by migration'
HERE = 'From before statuses.'
BATCH = 500
#: A change made since statuses wrote both the column and the log, a moment apart.
SAME = datetime.timedelta(minutes=1)
STEPS = (('approved', 'confirmed'), ('reviewed', 'reviewed'), ('closed', 'closed'), ('cancelled', 'cancelled'))


def fill_log(apps, schema_editor):
    events = apps.get_model('events', 'BaseEvent')._base_manager
    StatusChange = apps.get_model('events', 'StatusChange')
    log = {}
    for change in StatusChange.objects.only('pk', 'event_id', 'at', 'by_id', 'to_state', 'note').order_by('at'):
        log.setdefault(change.event_id, []).append(change)
    new, dated = [], []
    columns = [name + end for name, _ in STEPS for end in ('', '_on', '_by')]
    for event in events.values('pk', 'state', *columns).iterator():
        entries = log.get(event['pk'], [])
        for name, state in STEPS:
            at, by = event[name + '_on'], event[name + '_by']
            if not event[name] or at is None:
                continue
            if name == 'closed' and event['cancelled']:
                continue  # how a declined event was marked; its cancelled column says when
            if name == 'cancelled' and event['state'] == 'declined':
                state = 'declined'
            given = next((entry for entry in entries if entry.to_state == state and entry.note.startswith(GIVEN)), None)
            if given is not None:
                given.at, given.by_id = at, by
                given.note = HERE + ' ' + given.note
                dated.append(given)
            elif not any(entry.to_state == state and abs(entry.at - at) < SAME for entry in entries):
                new.append(StatusChange(event_id=event['pk'], at=at, by_id=by, from_state='', to_state=state, note=HERE))
    StatusChange.objects.bulk_update(dated, ['at', 'by', 'note'], batch_size=BATCH)
    StatusChange.objects.bulk_create(new, batch_size=BATCH)


def fill_columns(apps, schema_editor):
    """The old columns as they would be for each event's status."""
    BaseEvent = apps.get_model('events', 'BaseEvent')
    events = BaseEvent._base_manager
    StatusChange = apps.get_model('events', 'StatusChange')
    words = {'expected': 'Pre-Request', 'requested': 'Prospective', 'accepted': 'Incoming', 'confirmed': 'Confirmed'}
    latest = {}
    for change in StatusChange.objects.order_by('at', 'pk').values('event_id', 'to_state', 'at', 'by_id'):
        latest[change['event_id'], change['to_state']] = (change['at'], change['by_id'])
    test = set(apps.get_model('events', 'EventKind').objects.filter(purpose='test').values_list('pk', flat=True))
    rows = []
    for event in events.only('pk', 'state', 'costs_billed', 'kind_id', 'visibility').iterator():
        called_off = event.state in ('cancelled', 'declined')
        on = {'approved': event.state in ('confirmed', 'happened', 'reviewed', 'closed')
              or called_off and (event.pk, 'confirmed') in latest,
              'reviewed': event.state in ('reviewed', 'closed'), 'closed': event.state in ('closed', 'declined'),
              'cancelled': called_off or event.costs_billed}
        for name, state in STEPS:
            if name in ('closed', 'cancelled') and event.state == 'declined':
                state = 'declined'
            at, by = latest.get((event.pk, state), (None, None)) if on[name] else (None, None)
            setattr(event, name, on[name])
            setattr(event, name + '_on', at)
            setattr(event, name + '_by_id', by)
        event.event_status = words.get(event.state, 'Post Event')
        event.sensitive = event.visibility == 'involved'
        event.test_event = event.kind_id in test
        rows.append(event)
    BaseEvent._base_manager.bulk_update(
        rows, [name + end for name, _ in STEPS for end in ('', '_on', '_by')] + ['event_status', 'sensitive', 'test_event'],
        batch_size=100)
    StatusChange.objects.filter(note=HERE).delete()


class Migration(migrations.Migration):

    dependencies = [('events', '0043_copied_events')]

    operations = [migrations.RunPython(fill_log, fill_columns)]
