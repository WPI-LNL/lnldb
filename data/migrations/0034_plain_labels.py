"""Plain names and help on redirects. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0033_officers_edit_every_list'),
    ]

    operations = [
        migrations.AlterField(
            model_name='resizedredirect',
            name='name',
            field=models.CharField(blank=True, help_text='What to call it.', max_length=64, null=True),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='new_path',
            field=models.CharField(blank=True, help_text='A path, as above, or a full URL starting with https://.', max_length=200, verbose_name='redirect to'),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='sitemap',
            field=models.BooleanField(default=False, verbose_name='Include in the sitemap'),
        ),
    ]
