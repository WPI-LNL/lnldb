"""Radios that can be checked out of the charger, who has each, and the radio log (docs/plans/radios.md, Phase 1)."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0026_meeting_invites_all'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='radio',
            options={'ordering': ['name'], 'permissions': (('use_radio', "Take LNL's radios out of the charger and bring them back"),)},
        ),
        migrations.AddField(
            model_name='radio',
            name='checkout',
            field=models.BooleanField(default=False, verbose_name='Can be checked out'),
        ),
        migrations.AddField(
            model_name='radio',
            name='holder',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='radios_held', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='radio',
            name='since',
            field=models.DateField(blank=True, help_text='When it left the charger.', null=True),
        ),
        migrations.CreateModel(
            name='RadioMove',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('out', 'Checked out'), ('in', 'Checked in'), ('hand-off', 'Handed off')], max_length=10)),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('in_charger', models.ManyToManyField(blank=True, related_name='+', to='accounts.radio', verbose_name='Radios in the charger')),
                ('missing', models.ManyToManyField(blank=True, help_text="Radios that should have been in the charger and weren't ticked.", related_name='+', to='accounts.radio')),
                ('radio', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='moves', to='accounts.radio')),
                ('to', models.ForeignKey(blank=True, help_text='Who has the radio after; blank when it went back in the charger.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'radio log entry',
                'verbose_name_plural': 'radio log',
                'ordering': ('-on', '-pk'),
            },
        ),
    ]
