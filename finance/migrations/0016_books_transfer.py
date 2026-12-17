"""
The log of books file exports and imports, with its permission, ``transfer_books``. 0017 gives it to the Officer group.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0015_wording'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='BooksTransfer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('direction', models.CharField(choices=[('export', 'Export'), ('import', 'Import')], max_length=6)),
                ('at', models.DateTimeField(auto_now_add=True)),
                ('file_name', models.CharField(max_length=255)),
                ('sha256', models.CharField(max_length=64, verbose_name='SHA-256')),
                ('format_version', models.PositiveSmallIntegerField()),
                ('release', models.CharField(blank=True, help_text='The lnldb commit that ran it.', max_length=64)),
                ('with_files', models.BooleanField(default=True, help_text='Whether receipts and kept invoices were in the file.')),
                ('counts', models.JSONField(blank=True, default=dict, help_text='Rows in each CSV.')),
                ('report', models.JSONField(blank=True, default=dict, help_text='For an import: what the check found.')),
                ('decisions', models.JSONField(blank=True, default=dict, help_text='For an import: what was decided on the check page.')),
                ('by', models.ForeignKey(blank=True, help_text='Empty when it was run from the command line.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Books transfer',
                'ordering': ('-at', '-pk'),
                'permissions': (('transfer_books', 'Export the books file, or import one (with superuser)'),),
            },
        ),
    ]
