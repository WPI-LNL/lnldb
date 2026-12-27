"""The kind of charge called Hired in is called Sub-rentals, as an event's page calls them. One that somebody has renamed is
left alone."""
from django.db import migrations

OLD, NEW = 'Hired in', 'Sub-rentals'


def rename(old, new):
    """Names the kind ``new`` where it is called ``old``, unless another kind has that name."""
    def run(apps, schema_editor):
        kinds = apps.get_model('analytics', 'ChargeKind').objects.using(schema_editor.connection.alias)
        if not kinds.filter(name=new).exists():
            kinds.filter(name=old, purpose='hired').update(name=new)
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0011_sub_rentals_words'),
    ]

    operations = [migrations.RunPython(rename(OLD, NEW), rename(NEW, OLD))]
