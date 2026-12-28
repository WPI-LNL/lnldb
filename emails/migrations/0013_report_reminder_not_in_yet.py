"""The report reminder opens with "Your crew chief report for {event} isn't in yet." rather than saying the crew chief
owes one. A letter whose first sentence somebody has reworded is left alone."""
from django.db import migrations

OLD = 'You still owe a crew chief report for **{event}**.'
NEW = "Your crew chief report for **{event}** isn't in yet."


def reword(old, new):
    """Starts the report reminder with ``new`` where it starts with ``old``."""
    def run(apps, schema_editor):
        letters = apps.get_model('emails', 'Letter').objects.using(schema_editor.connection.alias)
        for letter in letters.filter(key='report-reminder'):
            if letter.body.startswith(old):
                letter.body = new + letter.body[len(old):]
                letter.save(update_fields=['body'])
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0012_bill_letters_signature'),
    ]

    operations = [migrations.RunPython(reword(OLD, NEW), reword(NEW, OLD))]
