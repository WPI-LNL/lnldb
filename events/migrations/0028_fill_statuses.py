"""Give every event its status, from the old flags and word, with an entry in the status log.

The flags decide, in this order, and the old word is read only for an event with no flag set, because most events have
a word that isn't one of the five or that contradicts their flags:

- cancelled, and its history has a Deny, or it was closed without ever being approved: Declined;
- cancelled otherwise: Cancelled; closed: Closed; reviewed: Reviewed;
- approved: Happened if it has ended, else Confirmed;
- no flag: Pre-Request is Expected, Incoming is Accepted, Confirmed is Confirmed, Post Event is Happened, and anything
  else is Requested.

Every 2012 event still open after that is then closed, and only those have an old flag changed. The log marks each, so
going back clears the flag on exactly those rows. Going back otherwise only drops the new columns and the log.

The log entry of a cancelled or declined event says what it was before, which is what Reopen goes back to.
"""
from django.db import migrations
from django.utils import timezone

WORDS = {'Pre-Request': 'expected', 'Incoming': 'accepted', 'Confirmed': 'confirmed', 'Post Event': 'happened'}
CLOSED_HERE = 'closed by migration'
BATCH = 500


def denied_events(apps):
    """The ids of events with a Deny in their history."""
    Version = apps.get_model('reversion', 'Version')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    types = ContentType.objects.filter(app_label='events', model__in=('baseevent', 'event', 'event2019'))
    ids = Version.objects.filter(content_type__in=types, revision__comment__startswith='Denied') \
        .values_list('object_id', flat=True)
    return {int(pk) for pk in ids if str(pk).isdigit()}


def status_of(event, denied, now):
    """``(status, status before it)`` for one event's old fields."""
    word = WORDS.get(event['event_status'], 'requested')
    if event['cancelled']:
        before = 'confirmed' if event['approved'] else word if word in ('expected', 'accepted') else 'requested'
        if event['pk'] in denied or (event['closed'] and not event['approved']):
            return 'declined', before
        return 'cancelled', before
    if event['closed']:
        return 'closed', ''
    if event['reviewed']:
        return 'reviewed', ''
    if event['approved']:
        return ('happened' if event['datetime_end'] < now else 'confirmed'), ''
    return word, ''


def fill(apps, schema_editor):
    events = apps.get_model('events', 'BaseEvent')._base_manager
    StatusChange = apps.get_model('events', 'StatusChange')
    now = timezone.now()
    denied = denied_events(apps)
    old_style = set(apps.get_model('events', 'Event')._base_manager.values_list('pk', flat=True))

    by_status, log, closing = {}, [], []
    flags = ('approved', 'reviewed', 'closed', 'cancelled')
    for event in events.values('pk', 'event_status', 'datetime_end', *flags):
        status, before = status_of(event, denied, now)
        by_status.setdefault(status, []).append(event['pk'])
        was = ', '.join(name for name in flags if event[name]) or 'no flags'
        log.append(StatusChange(event_id=event['pk'], at=now, from_state=before, to_state=status,
                                note='Set by migration from: %s / %s' % (event['event_status'] or 'no word', was)))
        if event['pk'] in old_style and status not in ('closed', 'cancelled', 'declined'):
            closing.append(event['pk'])
            log.append(StatusChange(event_id=event['pk'], at=now, from_state=status, to_state='closed',
                                    note=CLOSED_HERE))

    def update(pks, **values):
        for start in range(0, len(pks), BATCH):
            events.filter(pk__in=pks[start:start + BATCH]).update(**values)

    for status, pks in by_status.items():
        update(pks, state=status)
    update(closing, state='closed', closed=True, closed_on=now, closed_by=None)
    StatusChange.objects.bulk_create(log, batch_size=BATCH)


def unclose(apps, schema_editor):
    StatusChange = apps.get_model('events', 'StatusChange')
    events = apps.get_model('events', 'BaseEvent')._base_manager
    pks = list(StatusChange.objects.filter(note=CLOSED_HERE).values_list('event_id', flat=True))
    for start in range(0, len(pks), BATCH):
        events.filter(pk__in=pks[start:start + BATCH]).update(closed=False, closed_on=None)
    StatusChange.objects.all().delete()


def let_officers_accept(apps, schema_editor):
    """Give the Officer group the new permission, as 0025 does."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='accept_event', defaults={'name': 'Accept an event: say LNL will do it'})
    officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('reversion', '0001_squashed_0004_auto_20160611_1202'),
        ('events', '0027_event_statuses'),
    ]

    operations = [
        migrations.RunPython(fill, unclose),
        # Going back leaves the permission on the group, where an administrator may have wanted it.
        migrations.RunPython(let_officers_accept, migrations.RunPython.noop),
    ]
