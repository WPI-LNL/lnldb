"""Adds the table of finance's reports kept as they stood (``KeptReport``)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0028_names_in_sentence_case'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='KeptReport',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('slug', models.SlugField(help_text='Which report it is.', max_length=40)),
                ('title', models.CharField(max_length=120)),
                ('period', models.CharField(help_text='What it covers, in words.', max_length=120)),
                ('address', models.CharField(blank=True, help_text='The choices it was made with.', max_length=500)),
                ('filename', models.CharField(max_length=160)),
                ('figures', models.TextField(help_text="The report's tables, as CSV.")),
                ('note', models.CharField(blank=True, help_text='What it was kept for.', max_length=120)),
                ('kept_on', models.DateTimeField(auto_now_add=True)),
                ('kept_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-kept_on', '-pk'),
                'abstract': False,
            },
        ),
    ]
