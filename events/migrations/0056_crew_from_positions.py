"""Move the positions into the new shape: one crew row per person, a crew chief or named crew, with departments.

- A position whose role was a lead becomes a crew chief. Named roles become the row's roles.
- Departments: a named role's own; for an old crew chief, the category its note starts with (0036 put it there, and
  0046 added the old setup place after a comma), which comes off the note since the department says it now; otherwise
  the first category the event books. A row with none of these
  is left with no department and listed for an officer to fix. Nobody is ticked as lead: before, a lead was only a crew
  chief.
- Someone with several positions on one event, or one group, keeps one row: a chief if any was, with all their roles,
  departments and parts, the earliest call time, and every note. Their hours, check-ins and the group copies made from
  the others point at the row that stays.

Going back makes one position per row and role again, with the "Crew chief" role for a chief. Departments that came from
no role are lost on the way back.
"""
from django.db import migrations


def _first_booked(ServiceInstance, event_id):
    return ServiceInstance.objects.filter(event_id=event_id).order_by(
        'service__category__order', 'service__category__name').values_list('service__category', flat=True).first()


def reshape(apps, schema_editor):
    Position = apps.get_model('events', 'Position')
    PositionArea = apps.get_model('events', 'PositionArea')
    Category = apps.get_model('events', 'Category')
    ServiceInstance = apps.get_model('events', 'ServiceInstance')
    by_name = {category.name.strip().lower(): category.pk for category in Category.objects.all()}
    without = []
    for position in Position.objects.filter(role__isnull=False).select_related('role').iterator(chunk_size=500):
        role = position.role
        category = None
        if role.is_lead:
            position.tier = 'chief'
            head, _, rest = position.note.partition(',')
            category = by_name.get(head.strip().lower())
            if category is not None:
                position.note = rest.strip()
            category = category or role.category_id
        else:
            position.tier = 'named'
            position.roles.add(role)
            category = role.category_id
        if category is None and position.event_id:
            category = _first_booked(ServiceInstance, position.event_id)
        position.save()
        if category is not None:
            PositionArea.objects.get_or_create(position=position, category_id=category)
        else:
            without.append(position.pk)
    merge(apps)
    left = Position.objects.filter(pk__in=without, areas__isnull=True).count()
    if left:
        print('\n  %d crew rows have no department. Give them one on the event\'s Edit crew page.' % left)


def merge(apps):
    """One row per person on an event or a group."""
    from django.db.models import Count
    Position = apps.get_model('events', 'Position')
    PositionArea = apps.get_model('events', 'PositionArea')
    Hours = apps.get_model('events', 'Hours')
    CrewAttendanceRecord = apps.get_model('events', 'CrewAttendanceRecord')
    for owner in ('event', 'group'):
        doubles = Position.objects.filter(person__isnull=False, **{owner + '__isnull': False}).values(
            owner, 'person').annotate(rows=Count('pk')).filter(rows__gt=1)
        for double in doubles:
            rows = sorted(Position.objects.filter(**{owner: double[owner], 'person': double['person']}),
                          key=lambda row: (row.tier != 'chief', row.pk))
            keep, others = rows[0], rows[1:]
            whole = not keep.occurrences.exists()
            notes = [keep.note] if keep.note else []
            reasons = [keep.override_reason] if keep.override_reason else []
            for other in others:
                keep.roles.add(*other.roles.all())
                for area in PositionArea.objects.filter(position=other):
                    mine, _ = PositionArea.objects.get_or_create(position=keep, category_id=area.category_id)
                    if area.is_lead and not mine.is_lead:
                        mine.is_lead = True
                        mine.save()
                if other.occurrences.exists():
                    keep.occurrences.add(*other.occurrences.all())
                else:
                    whole = True
                if other.call_time and (keep.call_time is None or other.call_time < keep.call_time):
                    keep.call_time = other.call_time
                notes += [other.note] if other.note and other.note not in notes else []
                reasons += [other.override_reason] if other.override_reason and other.override_reason not in reasons else []
                keep.from_group_id = keep.from_group_id or other.from_group_id
                Hours.objects.filter(position=other).update(position=keep)
                CrewAttendanceRecord.objects.filter(position=other).update(position=keep)
                Position.objects.filter(from_group=other).update(from_group=keep)
                other.delete()
            if whole:
                keep.occurrences.clear()
            keep.note = '; '.join(notes)[:128]
            keep.override_reason = '; '.join(reasons)[:255]
            keep.save()


def unshape(apps, schema_editor):
    """One position per row and role, as before."""
    Position = apps.get_model('events', 'Position')
    CrewRole = apps.get_model('events', 'CrewRole')
    chief = CrewRole.objects.filter(is_lead=True).order_by('order').first()
    if chief is None:
        chief = CrewRole.objects.create(name='Crew chief', order=10, is_lead=True, requires_active=True)
    for position in Position.objects.prefetch_related('roles', 'areas__category', 'occurrences').iterator(
            chunk_size=500):
        areas = [area.category for area in position.areas.all()]
        roles = sorted(position.roles.all(), key=lambda role: (role.order, role.name))
        if position.tier == 'chief':
            position.role = chief
            if not position.note and areas:
                position.note = areas[0].name
            extra = []
        elif roles:
            position.role, extra = roles[0], roles[1:]
        else:
            position.role = (CrewRole.objects.filter(is_lead=False, category__in=areas).order_by('order').first()
                             or CrewRole.objects.filter(is_lead=False).order_by('order').first() or chief)
            extra = []
        position.save()
        for role in extra:
            copy = Position.objects.create(
                event_id=position.event_id, group_id=position.group_id, role=role, person_id=position.person_id,
                note=position.note, call_time=position.call_time, override_reason=position.override_reason,
                from_group_id=position.from_group_id)
            copy.occurrences.set(position.occurrences.all())


class Migration(migrations.Migration):
    dependencies = [('events', '0055_crew_tiers')]

    operations = [migrations.RunPython(reshape, unshape)]
