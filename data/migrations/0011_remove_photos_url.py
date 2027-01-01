"""Club details lose the Event photos link, which only the crew chief's More menu in My events used."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0010_new_tables'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='clubdetails',
            name='photos_url',
        ),
    ]
