"""Ties two Home sections to the officers whose work they are (docs/plans/home-by-role.md, H5): requests waiting for an
answer to the Vice President, billing and money to the Treasurer, by the positions' exact titles. A position that
isn't there is skipped, and the admin can change either after. Rolling back takes off only these two ties."""
from django.db import migrations

TIES = (('approve', 'Vice President', 50), ('money', 'Treasurer', 10))


def tie(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    Officer = apps.get_model('accounts', 'Officer')
    for key, title, order in TIES:
        position = Officer.objects.filter(title=title).first()
        if position is not None:
            section, _ = HomeSection.objects.get_or_create(key=key, defaults={'order': order})
            section.positions.add(position)


def untie(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    Officer = apps.get_model('accounts', 'Officer')
    for key, title, order in TIES:
        for section in HomeSection.objects.filter(key=key):
            section.positions.remove(*Officer.objects.filter(title=title))


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0015_home_section_positions'),
        ('accounts', '0024_link_stand_ins'),
    ]

    operations = [
        migrations.RunPython(tie, untie),
    ]
