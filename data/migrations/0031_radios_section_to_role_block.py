"""Moves the Radios section from the Repeater Manager's group list to its role groups, so it shows in a Repeater
Manager block at the top of Home like an officer's (docs/plans/radios.md). Rolling back moves it back."""
from django.db import migrations

GROUP, KEY = 'Repeater Manager', 'radios'


def to_role(apps, schema_editor):
    group = apps.get_model('auth', 'Group').objects.filter(name=GROUP).first()
    for section in apps.get_model('data', 'HomeSection').objects.filter(key=KEY, groups=group) if group else []:
        section.groups.remove(group)
        section.role_groups.add(group)


def back(apps, schema_editor):
    group = apps.get_model('auth', 'Group').objects.filter(name=GROUP).first()
    for section in apps.get_model('data', 'HomeSection').objects.filter(key=KEY, role_groups=group) if group else []:
        section.role_groups.remove(group)
        section.groups.add(group)


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0030_home_section_role_groups'),
    ]

    operations = [
        migrations.RunPython(to_role, back),
    ]
