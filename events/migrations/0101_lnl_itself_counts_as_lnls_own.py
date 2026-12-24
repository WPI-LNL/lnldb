"""Say that the category for LNL itself counts as LNL's own, where it says nothing.

0100 fills in the other categories that say nothing, but only made this one. One that was already there stayed empty: one
somebody had made by hand, or one kept with its clients when 0099 was rolled back and applied again. Its clients' events
then counted by their Workday fund. Rolling back changes nothing.
"""
from django.db import migrations


def say(apps, schema_editor):
    apps.get_model('events', 'ClientCategory').objects.filter(name='LNL itself', counts_as='').update(counts_as='internal')


class Migration(migrations.Migration):

    dependencies = [('events', '0100_say_what_categories_count_as')]

    operations = [migrations.RunPython(say, migrations.RunPython.noop)]
