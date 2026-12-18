"""Ties Phase 3's Home sections to the Treasurer (docs/plans/home-by-role.md, H5): no payer yet, unpaid bills and this
fiscal year, by the position's exact title. A position that isn't there is skipped, and the admin can change any of them
after. Rolling back takes off only these ties, and a row left just as it was made goes too."""
from django.db import migrations

TIES = (('payers', 'Treasurer', 46), ('unpaid', 'Treasurer', 48), ('year', 'Treasurer', 15))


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
            # A row left as it was made is the same as no row (a section with none shows in its default place).
            if section.active and section.order == order and not section.positions.exists() \
                    and not section.groups.exists():
                section.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0019_treasurer_sections'),
    ]

    operations = [
        migrations.RunPython(tie, untie),
    ]
