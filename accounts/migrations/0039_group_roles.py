"""
Which group the site means by Active, Officer and so on, seeded with the groups that have those names today, as the code
looked for them until now. The two Campus Police lists took any group with the words in its name, so they take each of
those here.

A role whose group isn't there is left out: a new database has no groups yet (``fixtures/groups.json`` brings them with
their roles), and Home and the admin say which are missing.
"""
import django.db.models.deletion
from django.db import migrations, models

ONE_GROUP = {'active': 'Active', 'officer': 'Officer', 'associate': 'Associate', 'away': 'Away', 'inactive': 'Inactive',
             'alumni': 'Alumni', 'repeater-manager': 'Repeater Manager'}
SEVERAL = {'facilities-liaison': 'Facilities Liaison', 'authorized-caller': 'Authorized Caller'}


def by_name(apps, schema_editor):
    """ Give each role to the group with its name. """
    groups = apps.get_model('auth', 'Group').objects
    roles = apps.get_model('accounts', 'GroupRole').objects
    for role, name in ONE_GROUP.items():
        group = groups.filter(name=name).first()
        if group:
            roles.create(role=role, group=group)
    for role, words in SEVERAL.items():
        for group in groups.filter(name__contains=words).order_by('pk'):
            roles.create(role=role, group=group)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('accounts', '0038_settings_keep_what_they_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='GroupRole',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[
                    ('active', 'Active'), ('officer', 'Officer'), ('associate', 'Associate'), ('away', 'Away'),
                    ('inactive', 'Inactive'), ('alumni', 'Alumni'), ('repeater-manager', 'Repeater Manager'),
                    ('facilities-liaison', 'Facilities Liaison'), ('authorized-caller', 'Authorized Caller'),
                ], max_length=30)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='roles',
                                            to='auth.group')),
            ],
            options={
                'ordering': ('pk',),
                'unique_together': {('role', 'group')},
            },
        ),
        # Reversing drops the table with its rows.
        migrations.RunPython(by_name, migrations.RunPython.noop),
    ]
