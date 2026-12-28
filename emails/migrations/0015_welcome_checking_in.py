"""The welcome letter says "Checking in", as the site does, where it said "Event sign-in", and points to Crew wanted.
The change is made only where the letter still has the words it replaces, so one an officer reworded is left alone."""
from django.db import migrations

OLD = ('**Event sign-in**: sign in and out of events at https://lnl.wpi.edu/crew so they count towards becoming '
       'active.\n')
NEW = ('**Checking in**: check in and out of events at https://lnl.wpi.edu/crew so they count towards becoming '
       'active.\n\n**Find something to do**: Crew wanted, under Events on LNLDB, lists the crew events still need.\n')


def swap(old, new):
    def run(apps, schema_editor):
        letters = apps.get_model('emails', 'Letter').objects.using(schema_editor.connection.alias)
        for letter in letters.filter(key='welcome'):
            if old in letter.body:
                letter.body = letter.body.replace(old, new, 1)
                letter.save(update_fields=['body'])
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('emails', '0014_reviewed_letter_words'),
    ]

    operations = [migrations.RunPython(swap(OLD, NEW), swap(NEW, OLD))]
