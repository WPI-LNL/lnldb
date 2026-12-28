"""Internal, as seeded, needs a sub-type (0119). Going back leaves the box as it is, since 0119 going back drops it."""

from django.db import migrations


def internal_needs_one(apps, schema_editor):
    """The seeded Internal kind, if it is still there under that name with sub-types to choose from."""
    EventKind = apps.get_model('events', 'EventKind')
    ids = list(EventKind.objects.filter(name='Internal', subtypes__isnull=False).values_list('pk', flat=True))
    EventKind.objects.filter(pk__in=ids).update(subtype_required=True)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0119_kind_needs_a_subtype'),
    ]

    operations = [
        migrations.RunPython(internal_needs_one, migrations.RunPython.noop),
    ]
