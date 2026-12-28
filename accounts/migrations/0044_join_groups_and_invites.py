"""
Join the two lines of accounts migrations made at the same time: what officers may do with groups, and the crews'
calendar invites. It changes nothing.
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0042_officers_see_groups'),
        ('accounts', '0043_drop_unused_preferences'),
    ]

    operations = [
    ]
