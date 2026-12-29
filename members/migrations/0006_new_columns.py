"""From master's last migration to today's models."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('members', '0005_auto_20201028_2249'),
    ]

    operations = [
        migrations.AddField(
            model_name='trainee',
            name='expiration_date',
            field=models.DateField(blank=True, null=True, verbose_name='Expiry'),
        ),
        migrations.AddField(
            model_name='trainee',
            name='revoked_reason',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='trainingtype',
            name='authorizes_above_stage',
            field=models.BooleanField(default=False, help_text='People with a valid training of this type are listed on the CPD authorization page as allowed above the Alden stage.', verbose_name='Authorizes above-stage access'),
        ),
        migrations.AlterField(
            model_name='training',
            name='expiration_date',
            field=models.DateField(blank=True, help_text="Filled in for each person recorded in this session. Each person's own expiry is the one that counts.", null=True, verbose_name='Default expiry'),
        ),
    ]
