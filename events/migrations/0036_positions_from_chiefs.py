"""Seed the crew roles, and turn every crew chief on record into a lead position.

Each old chief keeps their row (``EventCCInstance``), now tied to a position with the category they covered as its note, so
past events show as many chiefs as they had. Their setup times and places stay on the old rows and are not copied: they
were required, so many are filler.

Which trainings a role asks for starts empty, to be set in the admin. On a new database the service categories come
later, from a fixture, so a role's category is set in the admin there too.
"""
from django.db import migrations

ROLES = [
    # name, order, category, lead
    ('Crew chief', 10, None, True),
    ('LD', 20, 'Lighting', False),
    ('Lighting programmer / board op', 30, 'Lighting', False),
    ('Spot op', 40, 'Lighting', False),
    ('A1', 50, 'Sound', False),
    ('A2', 60, 'Sound', False),
    ('Monitors', 70, 'Sound', False),
    ('Projectionist', 80, 'Projection', False),
    ('Video', 90, 'Misc', False),
    ('Rigger', 100, 'Misc', False),
    ('Stage manager', 110, None, False),
]


def seed(apps, schema_editor):
    CrewRole = apps.get_model('events', 'CrewRole')
    Category = apps.get_model('events', 'Category')
    for name, order, category, lead in ROLES:
        CrewRole.objects.get_or_create(name=name, defaults={
            'order': order, 'is_lead': lead, 'requires_active': lead,
            'category': Category.objects.filter(name=category).first() if category else None})


def chiefs_to_positions(apps, schema_editor):
    EventCCInstance = apps.get_model('events', 'EventCCInstance')
    Position = apps.get_model('events', 'Position')
    chief = apps.get_model('events', 'CrewRole').objects.filter(is_lead=True).order_by('order').first()
    for row in EventCCInstance.objects.filter(position__isnull=True).select_related('category').iterator():
        position = Position.objects.create(event_id=row.event_id, role=chief, person_id=row.crew_chief_id,
                                           note=row.category.name)
        EventCCInstance.objects.filter(pk=row.pk).update(position=position)


def forget_positions(apps, schema_editor):
    """Going back, the old rows stay and only lose their positions."""
    apps.get_model('events', 'EventCCInstance').objects.update(position=None)


def let_officers_assign(apps, schema_editor):
    """Give the Officer group the new permission, as 0025 does."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='assign_positions',
        defaults={'name': 'Assign crew chiefs and other crew positions'})
    officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0035_crew_positions'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
        migrations.RunPython(chiefs_to_positions, forget_positions),
        migrations.RunPython(let_officers_assign, migrations.RunPython.noop),
    ]
