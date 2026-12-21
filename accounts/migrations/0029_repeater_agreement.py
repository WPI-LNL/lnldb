"""Whether each person agreed to the LNL Repeater Guidelines, and when (docs/plans/radios.md, R10). 0030 marks the
members who already have an MDC."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0028_radio_permissions'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='repeater_agreed_on',
            field=models.DateField(blank=True, null=True, verbose_name='Agreed to the repeater guidelines on'),
        ),
        migrations.AddField(
            model_name='user',
            name='repeater_agreement',
            field=models.CharField(blank=True, choices=[('', 'Not asked'), ('not-now', 'Not now'), ('agreed', 'Agreed'), ('paper', 'Agreed on paper')], default='', help_text='Agreed on paper is for the paper forms signed before this was asked here.', max_length=10, verbose_name='Repeater guidelines'),
        ),
    ]
