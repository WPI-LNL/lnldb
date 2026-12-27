"""Plain names for a PIT level's boxes and a film's *Advertised*. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0020_pitlevel_purpose'),
    ]

    operations = [
        migrations.AlterField(
            model_name='filmshowing',
            name='advertised',
            field=models.BooleanField(default=True, help_text='Show it on the public films page. Only its Public nights are listed, so a members-only screening stays off either way.', verbose_name='Advertised'),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='name_long',
            field=models.CharField(max_length=16, verbose_name='Name'),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='name_short',
            field=models.CharField(max_length=3, verbose_name='Short name'),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='ordering',
            field=models.IntegerField(default=0, verbose_name='Order'),
        ),
    ]
