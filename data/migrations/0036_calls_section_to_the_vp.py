"""Ties the Crew chief calls open section on Home to the Vice President, beside Crew wanted, by the position's exact
title. A position that isn't there is skipped, and the admin can change it after. Rolling back takes off only this tie,
and a row left just as it was made goes too."""
from django.db import migrations

KEY, TITLE, ORDER = 'calls', 'Vice President', 45


def tie(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    position = apps.get_model('accounts', 'Officer').objects.filter(title=TITLE).first()
    if position is not None:
        section, _ = HomeSection.objects.get_or_create(key=KEY, defaults={'order': ORDER})
        section.positions.add(position)


def untie(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    Officer = apps.get_model('accounts', 'Officer')
    for section in HomeSection.objects.filter(key=KEY):
        section.positions.remove(*Officer.objects.filter(title=TITLE))
        # A row left as it was made is the same as no row (a section with none shows in its default place).
        if section.active and section.order == ORDER and not section.positions.exists() and not section.groups.exists():
            section.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0035_home_calls_section'),
    ]

    operations = [
        migrations.RunPython(tie, untie),
    ]
