"""Home's Crew chief calls open section is now part of Crew wanted (``docs/plans/cc-interest.md``, C34), so its admin
row goes. 0040 takes its key off the list. Rolling back ties a new row to the Vice President again, as 0036 did."""
from django.db import migrations

KEY, TITLE, ORDER = 'calls', 'Vice President', 45


def remove(apps, schema_editor):
    apps.get_model('data', 'HomeSection').objects.filter(key=KEY).delete()


def put_back(apps, schema_editor):
    HomeSection = apps.get_model('data', 'HomeSection')
    position = apps.get_model('accounts', 'Officer').objects.filter(title=TITLE).first()
    if position is not None:
        section, _ = HomeSection.objects.get_or_create(key=KEY, defaults={'order': ORDER})
        section.positions.add(position)


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0038_officers_take_pictures_down'),
    ]

    operations = [
        migrations.RunPython(remove, put_back),
    ]
