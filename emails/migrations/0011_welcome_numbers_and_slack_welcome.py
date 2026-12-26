"""The welcome letter fills in what makes someone active from the Membership settings, and Slack's welcome message
becomes a letter. Officers may see the letters listed in the admin, each leading to its page on the site.

Only the old sentence changes, wherever a saved welcome letter still has it word for word, so a letter that says it in
other words is left alone. Written out here, not read from emails/letters.py, so a later change there can't change this
migration."""
from django.db import migrations

OLD = ("attend 3 meetings and work 5 events, with at least one sound, one lighting and one projection event among them.")
NEW = "attend {meetings_needed} and work {events_needed}{kinds_needed}."

SLACK = ('slack-welcome', 'Welcome to the LNL Slack!',
         "We use Slack for most day-to-day talk. A few things to get you started:\n\n---\n\n*Default channels*\n\n• #general: LNL news for the whole club.\n\n• #random: anything off-topic.\n\n• #work-announcements: setups and strikes.\n\n---\n\n*Tips*\n\n>*Reply in threads.* It keeps everyone's notifications down.\n\n>Mention someone to get their attention, such as @lnl for the LNL Laptop.\n\n>To reach everyone in a channel, use @here; save @channel for what can't wait.")


def _swap(apps, old, new):
    letters = apps.get_model('emails', 'Letter').objects
    for letter in letters.filter(key='welcome', body__contains=old):
        letters.filter(pk=letter.pk).update(body=letter.body.replace(old, new))


def forward(apps, schema_editor):
    _swap(apps, OLD, NEW)
    key, subject, body = SLACK
    apps.get_model('emails', 'Letter').objects.get_or_create(key=key, defaults={'subject': subject, 'body': body})


def let_officers_look(apps, schema_editor):
    """The permission is made here under the keys post_migrate looks for, since Django makes permissions only after every
    migration has run. A new database has no groups yet, and gets this from fixtures/groups.json."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='emails', model='letter')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='view_letter', defaults={'name': 'Can view letter'})
    officer.permissions.add(permission)


def stop_them(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*officer.permissions.filter(content_type__app_label='emails', codename='view_letter'))


def back(apps, schema_editor):
    _swap(apps, NEW, OLD)
    apps.get_model('emails', 'Letter').objects.filter(key=SLACK[0]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('emails', '0010_seed_more_letters'),
    ]

    operations = [
        migrations.RunPython(forward, back),
        migrations.RunPython(let_officers_look, stop_them),
    ]
