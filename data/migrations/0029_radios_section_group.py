"""Keeps the Radios section on Home to the Repeater Manager group (docs/plans/radios.md, R8), which accounts 0028
makes where it is missing. The admin can change it after. Rolling back takes off only the group, and a row left just as
it was made goes too."""
from django.db import migrations

GROUP, KEY, ORDER = 'Repeater Manager', 'radios', 50


def keep_to_group(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    group = apps.get_model('auth', 'Group').objects.filter(name=GROUP).first()
    if group is not None:
        section, _ = HomeSection.objects.get_or_create(key=KEY, defaults={'order': ORDER})
        section.groups.add(group)


def let_go(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    for section in HomeSection.objects.filter(key=KEY):
        section.groups.remove(*apps.get_model('auth', 'Group').objects.filter(name=GROUP))
        # A row left as it was made is the same as no row.
        if section.active and section.order == ORDER and not section.groups.exists() \
                and not section.positions.exists():
            section.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0028_radios_section'),
        ('accounts', '0028_radio_permissions'),
    ]

    operations = [
        migrations.RunPython(keep_to_group, let_go),
    ]
