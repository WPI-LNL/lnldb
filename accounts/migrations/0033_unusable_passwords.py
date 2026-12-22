"""Accounts with no password get an unusable one, as every account made without a password does: these people log in
with WPI. An account someone has a password for is left alone. Going back leaves them, since they mean the same."""
from django.contrib.auth.hashers import make_password
from django.db import migrations


def forward(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for pk in list(User.objects.filter(password='').values_list('pk', flat=True)):
        User.objects.filter(pk=pk).update(password=make_password(None))


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0032_radio_logs_go_with_radio'),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
