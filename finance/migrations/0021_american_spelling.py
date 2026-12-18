"""American spelling in finance's model words: "Chart color", "Service color" and "organization code". The
fields and tables keep their names. Only the words change, nothing in the tables."""

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0020_help_text_wording_3'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='servicecolor',
            options={'ordering': ('category__name',), 'verbose_name': 'Service Color'},
        ),
        migrations.AlterField(
            model_name='partitioncode',
            name='code',
            field=models.CharField(help_text='The organization code as Workday writes it, e.g. 226-AG. A trailing description in the export is ignored when matching.', max_length=32, unique=True),
        ),
        migrations.AlterField(
            model_name='servicecolor',
            name='color',
            field=models.CharField(help_text='Hex, e.g. #4E79A7.', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9A-Fa-f]{6}$', 'Use a hex color such as #4E79A7.')], verbose_name='Chart color'),
        ),
        migrations.AlterField(
            model_name='spendcategory',
            name='color',
            field=models.CharField(default='#BAB0AC', help_text='Used for this category everywhere it appears in a chart.', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9A-Fa-f]{6}$', 'Use a six-digit hex color such as #4E79A7.')], verbose_name='Chart color'),
        ),
    ]
