"""The client types a new install starts with. They are edited in the admin afterwards.

No client is given a type here. Types for real clients are loaded from a private file by
``manage.py load_analytics_choices`` or set by hand on the client's page.
"""
from django.db import migrations

#: ``(name, order, group, purpose)``. External counts with departments: finance already sums them together.
TYPES = [
    ('Student organization', 10, 'student_org', 'student_org'),
    ('Department', 20, 'department', 'department'),
    ('External', 30, 'department', ''),
    ("LNL's own", 40, 'internal', 'internal'),
    ("Can't be placed", 50, 'unknown', ''),
]


def seed(apps, schema_editor):
    ClientType = apps.get_model('events', 'ClientType')
    for name, order, group, purpose in TYPES:
        ClientType.objects.get_or_create(name=name, defaults={'order': order, 'group': group, 'purpose': purpose})


def unseed(apps, schema_editor):
    """Take back the seeded types no client uses. One a client was given stays, and so does its client's choice."""
    ClientType = apps.get_model('events', 'ClientType')
    ClientType.objects.filter(name__in=[row[0] for row in TYPES], clients__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [('events', '0060_client_types')]

    operations = [migrations.RunPython(seed, unseed)]
