"""The letters that go with a bill sign Lens and Lights, as the rest of the site does. A letter whose last line somebody
has reworded is left alone."""
from django.db import migrations

OLD, NEW = 'WPI Lens & Lights Treasurer', 'WPI Lens and Lights Treasurer'


def resign(old, new):
    """Signs the two letters ``new`` where they end with ``old``."""
    def run(apps, schema_editor):
        letters = apps.get_model('emails', 'Letter').objects.using(schema_editor.connection.alias)
        for letter in letters.filter(key__in=('bill', 'multibill')):
            body = letter.body.rstrip()
            if body.endswith(old):
                letter.body = body[:-len(old)] + new
                letter.save(update_fields=['body'])
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0011_welcome_numbers_and_slack_welcome'),
    ]

    operations = [migrations.RunPython(resign(OLD, NEW), resign(NEW, OLD))]
