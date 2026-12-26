"""A project tag in use can't be deleted, where deleting one took it off the entries that had it. The rest is names in the
admin. Nothing in the database changes."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0024_help_text_wording_6'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='billing',
            options={'ordering': ('-date_billed', 'date_paid'), 'verbose_name': 'bill'},
        ),
        migrations.AlterModelOptions(
            name='bookstransfer',
            options={'ordering': ('-at', '-pk'), 'permissions': (('transfer_books', 'Export the books file, or import one (with superuser)'),), 'verbose_name': 'Books transfer', 'verbose_name_plural': 'Books exports and imports'},
        ),
        migrations.AlterField(
            model_name='parsedtransaction',
            name='project_tag',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='transactions', to='finance.projecttag'),
        ),
    ]
