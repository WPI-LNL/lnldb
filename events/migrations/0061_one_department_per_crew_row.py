"""One department per crew row, and the role as free text (crew plan CR19 and CR20, replacing CR8).

- A row covering several departments is split into one row per department. The first department, in the categories'
  order, stays on the row, with its hours, check-ins and interest; each other one gets a new row with the same tier,
  person, note, call time, reason and parts. A group's row is split the same way, and each copy on an event points at
  the group row of its own department.
- The role becomes text: the names of the row's roles in its department, joined with commas ("LD, Programmer"). A role
  with no department, or one in a department the row doesn't cover, goes on the row's first department.
- 0060 already dropped the one-row-per-person rules: someone in two departments now has two rows. One row per person
  per department is kept by the form, since the department is in a table of its own.

Going back merges each person's rows on an event or group into the first again, moving their departments, hours,
check-ins, interest and copies onto it, and gives it back the roles whose names match a role in the admin. A typed
role that matches none is lost on the way back. The roles themselves are dropped in 0062.
"""
from django.db import migrations, models


def _ordered_areas(position):
    return sorted(position.areas.select_related('category'),
                  key=lambda area: (area.category.order, area.category.name, area.pk))


def split(apps, schema_editor):
    Position = apps.get_model('events', 'Position')
    PositionArea = apps.get_model('events', 'PositionArea')
    split_group_rows = {}  # (group row pk, category pk) -> the group row that now holds that department
    # Group rows first, so the copies on events can point at the right one.
    for position in list(Position.objects.filter(group__isnull=False)) + list(Position.objects.filter(event__isnull=False)):
        areas = _ordered_areas(position)
        roles = list(position.roles.all().order_by('order', 'name'))
        covered = {area.category_id for area in areas}
        first = areas[0].category_id if areas else None
        text_for = {}
        for role in roles:
            home = role.category_id if role.category_id in covered else first
            text_for.setdefault(home, []).append(role.name)
        position.role = ', '.join(text_for.get(first, []))[:64]
        if position.event_id and position.from_group_id:
            position.from_group_id = split_group_rows.get((position.from_group_id, first), position.from_group_id)
        position.save()
        if position.group_id and first is not None:
            split_group_rows[(position.pk, first)] = position.pk
        parts = list(position.occurrences.all())
        for area in areas[1:]:
            from_group = position.from_group_id
            if position.event_id and from_group:
                from_group = split_group_rows.get((from_group, area.category_id), from_group)
            new = Position.objects.create(
                event_id=position.event_id, group_id=position.group_id, tier=position.tier, person_id=position.person_id,
                note=position.note, call_time=position.call_time, override_reason=position.override_reason,
                from_group_id=from_group, role=', '.join(text_for.get(area.category_id, []))[:64])
            new.occurrences.set(parts)
            PositionArea.objects.filter(pk=area.pk).update(position=new)
            if position.group_id:
                split_group_rows[(position.pk, area.category_id)] = new.pk


def merge(apps, schema_editor):
    Position = apps.get_model('events', 'Position')
    PositionArea = apps.get_model('events', 'PositionArea')
    PositionInterest = apps.get_model('events', 'PositionInterest')
    CrewRole = apps.get_model('events', 'CrewRole')
    Hours = apps.get_model('events', 'Hours')
    CrewAttendanceRecord = apps.get_model('events', 'CrewAttendanceRecord')
    roles_by_name = {role.name.strip().lower(): role for role in CrewRole.objects.all()}

    def give_roles(position):
        names = [name.strip().lower() for name in position.role.split(',')]
        position.roles.add(*[roles_by_name[name] for name in names if name in roles_by_name])

    for position in Position.objects.exclude(role=''):
        give_roles(position)
    for where in ('event', 'group'):
        people = (Position.objects.filter(**{where + '__isnull': False}, person__isnull=False)
                  .values(where, 'person').annotate(rows=models.Count('pk')).filter(rows__gt=1))
        for found in people:
            rows = list(Position.objects.filter(**{where: found[where], 'person': found['person']}).order_by('pk'))
            keep, others = rows[0], rows[1:]
            for other in others:
                if other.tier == 'chief':
                    keep.tier = 'chief'
                if other.call_time and (keep.call_time is None or other.call_time < keep.call_time):
                    keep.call_time = other.call_time
                if other.note and other.note not in keep.note:
                    keep.note = ('%s; %s' % (keep.note, other.note) if keep.note else other.note)[:128]
                keep.roles.add(*other.roles.all())
                keep.occurrences.add(*other.occurrences.all())
                for area in PositionArea.objects.filter(position=other):
                    mine = PositionArea.objects.filter(position=keep, category=area.category_id).first()
                    if mine is None:
                        PositionArea.objects.filter(pk=area.pk).update(position=keep)
                    elif area.is_lead and not mine.is_lead:
                        PositionArea.objects.filter(pk=mine.pk).update(is_lead=True)
                Hours.objects.filter(position=other).update(position=keep)
                CrewAttendanceRecord.objects.filter(position=other).update(position=keep)
                Position.objects.filter(from_group=other).update(from_group=keep)
                for interest in PositionInterest.objects.filter(position=other):
                    if PositionInterest.objects.filter(position=keep, person=interest.person_id).exists():
                        interest.delete()
                    else:
                        PositionInterest.objects.filter(pk=interest.pk).update(position=keep)
                other.delete()
            keep.save()


class Migration(migrations.Migration):

    dependencies = [('events', '0060_crew_row_role_text')]

    operations = [migrations.RunPython(split, merge)]
