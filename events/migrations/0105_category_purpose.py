"""Say what each service category is to old events, so code no longer finds one by its name. Each gets the purpose code took
from its name until now, spelled exactly so, and any other gets none: no event comes to a different total."""
from django.db import migrations, models

#: What the code called each category when it went by the name.
PURPOSES = {'Lighting': 'lighting', 'Sound': 'sound', 'Projection': 'projection', 'Rigging': 'rigging', 'Power': 'power',
            'Misc': 'misc'}


def fill(apps, schema_editor):
    # Compared here, not in the database: MariaDB takes "lighting" for "Lighting", which the code never did
    for category in apps.get_model('events', 'Category').objects.all():
        if category.name in PURPOSES:
            category.purpose = PURPOSES[category.name]
            category.save(update_fields=['purpose'])


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0104_admin_names_and_officer_permissions'),
    ]

    operations = [
        migrations.AddField(
            model_name='category',
            name='purpose',
            field=models.CharField(blank=True, choices=[('lighting', 'Lighting'), ('sound', 'Sound'), ('projection', 'Projection'), ('rigging', 'Rigging'), ('power', 'Power'), ('misc', 'Misc')], help_text='What this category is to old events, whatever it is called now. Their 15% discount and their extras go by it, so changing it can change what one came to. Leave it empty for a new kind of service.', max_length=16),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
