"""The two analytics permissions, held by a model with no table."""

from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Access',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
            options={
                'permissions': (('view_analytics', 'See event analytics'), ('edit_analytics', 'Classify clients, charges and rental equipment')),
                'managed': False,
                'default_permissions': (),
            },
        ),
    ]
