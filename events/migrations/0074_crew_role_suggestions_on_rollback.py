"""The rows half of dropping the crew role suggestions (``CrewRole``): nothing going forward, as 0075 drops the table.
Rolling back puts back the roles migration 0036 seeded, Crew chief retired as 0058 left it, since what was edited in the
admin since is gone. A crew row's role is free text and stays as it is.
"""
from django.db import migrations

ROLES = [
    # name, order, department, active
    ('Crew chief', 10, None, False),
    ('LD', 20, 'Lighting', True),
    ('Lighting programmer / board op', 30, 'Lighting', True),
    ('Spot op', 40, 'Lighting', True),
    ('A1', 50, 'Sound', True),
    ('A2', 60, 'Sound', True),
    ('Monitors', 70, 'Sound', True),
    ('Projectionist', 80, 'Projection', True),
    ('Video', 90, 'Misc', True),
    ('Rigger', 100, 'Misc', True),
    ('Stage manager', 110, None, True),
]


def reseed(apps, schema_editor):
    CrewRole = apps.get_model('events', 'CrewRole')
    Category = apps.get_model('events', 'Category')
    for name, order, department, active in ROLES:
        category = Category.objects.filter(name=department).first() if department else None
        CrewRole.objects.get_or_create(name=name, defaults={'order': order, 'category': category, 'active': active})


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0073_drop_personal_client'),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, reseed),
    ]
