"""Puts each old crew chief's setup time and place on their position, before 0047 drops the old rows. The time becomes the
call time, and a place other than the event's own goes in the note.

Going back makes a row for each lead again, with the category the position's note or role names, or else the first one the
event books.
"""
from django.db import migrations

BATCH = 500


def carry_over(apps, schema_editor):
    Position = apps.get_model('events', 'Position')
    changed = []
    for row in apps.get_model('events', 'EventCCInstance').objects.filter(position__isnull=False) \
            .select_related('position', 'setup_location').iterator():
        position, where = row.position, row.setup_location
        if position.call_time is None:
            position.call_time = row.setup_start
        home = apps.get_model('events', 'BaseEvent')._base_manager.filter(pk=row.event_id).values_list('location', flat=True)
        if where is not None and where.pk != home.first():
            position.note = ('%s, setup in %s' % (position.note, where.name) if position.note else
                             'Setup in %s' % where.name)[:128]
        changed.append(position)
    Position.objects.bulk_update(changed, ['call_time', 'note'], batch_size=BATCH)


def make_rows_again(apps, schema_editor):
    EventCCInstance = apps.get_model('events', 'EventCCInstance')
    categories = {category.name: category for category in apps.get_model('events', 'Category').objects.order_by('-order')}
    booked = dict(apps.get_model('events', 'ServiceInstance').objects.order_by('-pk')
                  .values_list('event', 'service__category'))
    first = next(iter(categories.values()), None)
    rows = []
    for position in apps.get_model('events', 'Position').objects.filter(
            role__is_lead=True, person__isnull=False, event__isnull=False, chief__isnull=True).select_related('role'):
        named = categories.get(position.note.split(',')[0])
        category = (named and named.pk) or position.role.category_id or booked.get(position.event_id) or (first and first.pk)
        if category:
            rows.append(EventCCInstance(position=position, event_id=position.event_id, crew_chief_id=position.person_id,
                                        category_id=category, setup_start=position.call_time))
    EventCCInstance.objects.bulk_create(rows, batch_size=BATCH)


class Migration(migrations.Migration):

    dependencies = [('events', '0045_drop_old_status_fields')]

    operations = [migrations.RunPython(carry_over, make_rows_again)]
