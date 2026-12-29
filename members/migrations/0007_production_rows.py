"""Every trainee gets their session's expiry, and a training type whose name has "Batten" in it, which the CPD
authorization page matched on before, authorizes work above the stage. From members 0007 before the collapse
(``docs/plans/dev-data.md``). Going back changes no row.
"""
from django.db import migrations


def fill(apps, schema_editor):
    Training = apps.get_model('members', 'Training')
    Trainee = apps.get_model('members', 'Trainee')
    for training in Training.objects.exclude(expiration_date=None).only('pk', 'expiration_date'):
        Trainee.objects.filter(training_id=training.pk).update(expiration_date=training.expiration_date)
    apps.get_model('members', 'TrainingType').objects.filter(name__icontains='batten').update(authorizes_above_stage=True)


class Migration(migrations.Migration):

    dependencies = [
        ('members', '0006_new_columns'),
    ]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
