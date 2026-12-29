"""From master's last migration to today's models."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '__first__'),
        ('analytics', '0001_initial'),
        ('events', '0021_new_tables_and_columns'),
        ('finance', '0002_new_tables_and_columns'),
    ]

    operations = [
        migrations.AddField(
            model_name='chargechoice',
            name='multibill',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='finance.multibillingcharge'),
        ),
        migrations.AddField(
            model_name='chargechoice',
            name='oneoff',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='events.eventarbitrary'),
        ),
        migrations.AddField(
            model_name='chargechoice',
            name='rental',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='+', to='events.rental'),
        ),
        migrations.AddField(
            model_name='chargechoice',
            name='kind',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='analytics.chargekind'),
        ),
        migrations.AddField(
            model_name='chargerule',
            name='kind',
            field=models.ForeignKey(blank=True, help_text='The kind it decides, if it does.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rules', to='analytics.chargekind'),
        ),
        migrations.AddField(
            model_name='chargesplit',
            name='choice',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='splits', to='analytics.chargechoice'),
        ),
        migrations.AddField(
            model_name='equipmenttype',
            name='goes_with',
            field=models.ManyToManyField(blank=True, help_text="Named in one charge with this, these don't make it mixed: lighting with its own power cable is lighting.", related_name='+', to='analytics.equipmenttype'),
        ),
        migrations.AddField(
            model_name='chargesplit',
            name='equipment',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='analytics.equipmenttype', verbose_name='equipment type'),
        ),
        migrations.AddField(
            model_name='chargerule',
            name='equipment',
            field=models.ForeignKey(blank=True, help_text='The equipment type it decides, if it does.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rules', to='analytics.equipmenttype'),
        ),
        migrations.AddField(
            model_name='chargechoice',
            name='equipment',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='analytics.equipmenttype', verbose_name='equipment type'),
        ),
        migrations.AddField(
            model_name='keptreport',
            name='kept_by',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='chargechoice',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('multibill__isnull', True), ('oneoff__isnull', True), ('rental__isnull', False)), models.Q(('multibill__isnull', True), ('oneoff__isnull', False), ('rental__isnull', True)), models.Q(('multibill__isnull', False), ('oneoff__isnull', True), ('rental__isnull', True)), _connector='OR'), name='analytics_choice_on_one_charge'),
        ),
    ]
