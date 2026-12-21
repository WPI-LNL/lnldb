"""Members' own radios beside LNL's (docs/plans/radios.md, Phase 4): an owner, manufacturer, model, serial, status and
a transfer waiting, an MDC only for LNL's radios, and the log of each member radio's steps. Rolling back fails once a
member's radio is saved, since it has no MDC."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0030_mdc_holders_agreed_on_paper'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='radio',
            options={'ordering': ['name', 'manufacturer', 'radio_model', 'pk'], 'permissions': (('use_radio', "Take LNL's radios out of the charger and bring them back"),)},
        ),
        migrations.AddField(
            model_name='radio',
            name='manufacturer',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name='radio',
            name='needs_help',
            field=models.BooleanField(default=False, verbose_name='Needs help programming it'),
        ),
        migrations.AddField(
            model_name='radio',
            name='owner',
            field=models.ForeignKey(blank=True, help_text="Blank for LNL's own radios.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='radios_owned', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='radio',
            name='radio_model',
            field=models.CharField(blank=True, max_length=40, verbose_name='Model'),
        ),
        migrations.AddField(
            model_name='radio',
            name='serial',
            field=models.CharField(blank=True, max_length=60, verbose_name='Serial number'),
        ),
        migrations.AddField(
            model_name='radio',
            name='status',
            field=models.CharField(choices=[('asked', 'Waiting for approval'), ('active', 'In use'), ('turned-down', 'Turned down'), ('retired', 'Retired')], default='active', max_length=12),
        ),
        migrations.AddField(
            model_name='radio',
            name='transfer_to',
            field=models.ForeignKey(blank=True, help_text='Who the owner asked to transfer it to, until the Repeater Manager decides.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='radio',
            name='mdc',
            field=models.CharField(blank=True, help_text="LNL's radios only: a member's radio sends its owner's.", max_length=32, null=True, unique=True, verbose_name='MDC'),
        ),
        migrations.AlterField(
            model_name='radio',
            name='name',
            field=models.CharField(blank=True, help_text='What LNL calls it, such as Spare 3 or Shop.', max_length=40),
        ),
        migrations.CreateModel(
            name='RadioChange',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('added', 'Added'), ('approved', 'Approved'), ('turned-down', 'Turned down'), ('retired', 'Retired'), ('transfer-asked', 'Asked to transfer'), ('transferred', 'Transferred'), ('transfer-turned-down', 'Turned down transfer')], max_length=24)),
                ('note', models.TextField(blank=True)),
                ('on', models.DateTimeField(auto_now_add=True)),
                ('by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('radio', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='changes', to='accounts.radio')),
                ('to', models.ForeignKey(blank=True, help_text='Who a transfer is to.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'member radio log entry',
                'verbose_name_plural': 'member radio log',
                'ordering': ('-on', '-pk'),
            },
        ),
    ]
