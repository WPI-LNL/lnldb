"""Give Lighting, Sound and Projection a color row each, the one the code drew them in when they had none. A color somebody
chose stays. Rolling back leaves the rows, which say what the code before this says."""
from django.db import migrations

COLORS = {'lighting': '#EDC948', 'sound': '#4E79A7', 'projection': '#B07AA1'}


def fill(apps, schema_editor):
    ServiceColor = apps.get_model('finance', 'ServiceColor')
    for category in apps.get_model('events', 'Category').objects.filter(purpose__in=COLORS):
        ServiceColor.objects.get_or_create(category=category, defaults={'color': COLORS[category.purpose]})


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0025_bill_names_and_project_tags_kept'),
        ('events', '0105_category_purpose'),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
