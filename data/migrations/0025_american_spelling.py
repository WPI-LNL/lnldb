"""American spelling in the quick link's help text ("color"). The field keeps its stored name, colour. Only
the words change, nothing in the table."""

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0024_secretary_sections_to_role'),
    ]

    operations = [
        migrations.AlterField(
            model_name='quicklink',
            name='colour',
            field=models.CharField(default='#31708f', help_text="The color of the link's icon.", max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'Give a color as # and six hex digits, like #31708f.')]),
        ),
    ]
