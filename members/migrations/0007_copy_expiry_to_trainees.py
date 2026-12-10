"""Per-person training expiry and the above-stage flag, filled in from what was there before.

Forward: every person gets their session's expiry, and any training type whose name contains "Batten" (what the
CPD authorization page matched on until now) gets ``authorizes_above_stage``.

Backward: a session whose people all share one expiry gets that date back as its own, so an expiry changed for the
whole session survives a rollback. A date changed for one person only cannot be represented before this migration
and is lost.
"""
from django.db import migrations


def forward(apps, schema_editor):
    Training = apps.get_model('members', 'Training')
    Trainee = apps.get_model('members', 'Trainee')
    TrainingType = apps.get_model('members', 'TrainingType')
    for training in Training.objects.exclude(expiration_date=None).only('pk', 'expiration_date'):
        Trainee.objects.filter(training_id=training.pk).update(expiration_date=training.expiration_date)
    TrainingType.objects.filter(name__icontains='batten').update(authorizes_above_stage=True)


def backward(apps, schema_editor):
    Training = apps.get_model('members', 'Training')
    Trainee = apps.get_model('members', 'Trainee')
    for training in Training.objects.all().only('pk', 'expiration_date'):
        dates = set(Trainee.objects.filter(training_id=training.pk).values_list('expiration_date', flat=True))
        if len(dates) == 1:
            (only,) = dates
            if only != training.expiration_date:
                Training.objects.filter(pk=training.pk).update(expiration_date=only)


class Migration(migrations.Migration):

    dependencies = [
        ('members', '0006_trainee_expiry_and_reason'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
