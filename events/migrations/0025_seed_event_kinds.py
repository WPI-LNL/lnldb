"""Seed the event kinds and sub-types, then give every event a kind and a visibility.

Kind: a test event becomes Test / Joke, and an event whose every service is projection becomes Movie. Every other
event becomes Event, since a past rental or internal event can't be told apart from the data; an officer changes those
by hand, helped by the admin's "looks like another kind" filter.

Visibility, from the flags it replaces, in this order: a test is Officers, a sensitive event Involved, one not approved
Officers, and the rest Public. Tests and sensitive events count as set by hand, so confirming one never shows it.

The old flags are not touched, so going back only removes the new columns and rows.
"""
from django.db import migrations
from django.db.models import Q

EVERYTHING = dict(billable=True, needs_crew=True, client_facing=True, checkin_allowed=True, counts_for_activity=True,
                  times_required=True, counts_in_stats=True, needs_cc_report=True)


def kind(name, order, visibility, purpose='', **different):
    return dict(EVERYTHING, name=name, order=order, default_visibility=visibility, purpose=purpose, **different)


KINDS = [
    kind('Event', 10, 'public', 'default'),
    kind('Movie', 20, 'public', 'movie'),
    kind('Rental', 30, 'members', needs_crew=False, needs_cc_report=False),
    kind('Internal', 40, 'members', billable=False, client_facing=False, needs_cc_report=False),
    kind('Placeholder', 50, 'members', 'not-ours', billable=False, needs_crew=False, client_facing=False,
         checkin_allowed=False, counts_for_activity=False, times_required=False, counts_in_stats=False,
         needs_cc_report=False),
    kind('Test / Joke', 60, 'members', 'test', billable=False, client_facing=False, counts_for_activity=False,
         times_required=False, counts_in_stats=False, needs_cc_report=False),
]

#: (kind, sub-type, its own default visibility). Setup and strike are public so new students can find them.
SUBTYPES = [
    ('Internal', 'Training', ''),
    ('Internal', 'Setup', 'public'),
    ('Internal', 'Strike', 'public'),
    ('Internal', 'Maintenance', ''),
    ('Movie', 'Internal showing', 'members'),
]


def mark_projection(apps, schema_editor):
    apps.get_model('events', 'Category').objects.filter(name='Projection').update(is_projection=True)


def seed_kinds(apps, schema_editor):
    EventKind = apps.get_model('events', 'EventKind')
    EventSubtype = apps.get_model('events', 'EventSubtype')
    for values in KINDS:
        values = dict(values)
        if values['name'] == 'Movie':
            values.update(default_start='20:00', default_end='23:00')
        EventKind.objects.get_or_create(name=values.pop('name'), defaults=values)
    for order, (kind_name, name, visibility) in enumerate(SUBTYPES, 1):
        EventSubtype.objects.get_or_create(kind=EventKind.objects.get(name=kind_name), name=name,
                                           defaults={'order': order * 10, 'default_visibility': visibility})


def movies(apps):
    """The ids of events with at least one projection service and no other kind of service."""
    ServiceInstance = apps.get_model('events', 'ServiceInstance')
    Event = apps.get_model('events', 'Event')
    booked = ServiceInstance.objects.values_list('event_id', flat=True)
    current = set(booked.filter(service__category__name='Projection'))
    current -= set(booked.exclude(service__category__name='Projection'))
    old = Event._base_manager.filter(projection__isnull=False, lighting__isnull=True, sound__isnull=True)
    mixed = Event._base_manager.filter(otherservices__isnull=False) \
        .exclude(otherservices__category__name='Projection').values_list('pk', flat=True)
    return current | (set(old.values_list('pk', flat=True)) - set(mixed))


def fill_events(apps, schema_editor):
    EventKind = apps.get_model('events', 'EventKind')
    events = apps.get_model('events', 'BaseEvent')._base_manager
    ids = {name: EventKind.objects.get(name=name).pk for name in ('Event', 'Movie', 'Test / Joke')}

    events.update(kind_id=ids['Event'])
    films = sorted(movies(apps))
    for start in range(0, len(films), 500):
        events.filter(pk__in=films[start:start + 500]).update(kind_id=ids['Movie'])
    events.filter(test_event=True).update(kind_id=ids['Test / Joke'])

    events.filter(test_event=True).update(visibility='officers', visibility_by_hand=True)
    events.filter(test_event=False, sensitive=True).update(visibility='involved', visibility_by_hand=True)
    events.filter(test_event=False, sensitive=False, approved=False).update(visibility='officers')
    events.filter(test_event=False, sensitive=False, approved=True).update(visibility='public')


def clear_events(apps, schema_editor):
    """Let go of the kinds, so the tables can be dropped."""
    apps.get_model('events', 'BaseEvent')._base_manager.update(kind_id=None, subtype_id=None)


def let_officers_choose(apps, schema_editor):
    """Give the Officer group the new permission, as finance's 0006 does. On a new database there is no group yet, and
    ``fixtures/groups.json`` gives it."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='edit_event_visibility', defaults={'name': 'Choose who can see an event'})
    officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0024_event_kinds'),
    ]

    operations = [
        migrations.RunPython(mark_projection, migrations.RunPython.noop),
        migrations.RunPython(seed_kinds, migrations.RunPython.noop),
        migrations.RunPython(fill_events, clear_events),
        # Going back leaves the permission on the group, where an administrator may have wanted it.
        migrations.RunPython(let_officers_choose, migrations.RunPython.noop),
    ]
