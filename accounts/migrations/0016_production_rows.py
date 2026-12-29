"""Production's people and officer positions moved into the new columns, before 0017 drops the old ones. A new
database has no rows here, so this does nothing there. Each step is from the migration that first did it before the
collapse (``docs/plans/dev-data.md``):

- US phone numbers written one way, (508) 555-0100, as saving a person does now (0023);
- each interim and incoming officer position linked to the one it stands in for, by title: "Interim X" and "X-Elect"
  stand in for "X" (0024);
- everyone who already has an MDC counts as having agreed to the repeater guidelines on paper (0030);
- accounts with no password get an unusable one, as accounts made without a password do: they log in with WPI (0033);
- meeting kinds ticked while the meeting invites switch was off are cleared, since they sent nothing (0043).

Going back changes no row.
"""
import re

from django.contrib.auth.hashers import make_password
from django.db import migrations

#: A copy of data.phones.tidy as it was, so a later change to it can't change what this does.
PLAIN = re.compile(r'\s*(\+\s*1)?[\d\s().-]+')


def tidy(text):
    if not text or not PLAIN.fullmatch(text):
        return text
    digits = re.sub(r'\D', '', text)
    if len(digits) == 11 and digits[0] == '1':
        digits = digits[1:]
    if len(digits) != 10:
        return text
    return '(%s) %s-%s' % (digits[:3], digits[3:6], digits[6:])


def covered(title):
    """The title of the position ``title`` stands in for, or None."""
    if title.startswith('Interim '):
        return title[len('Interim '):]
    if title.endswith('-Elect'):
        return title[:-len('-Elect')]
    return None


def phones(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for pk, phone in User.objects.exclude(phone__isnull=True).exclude(phone='').values_list('pk', 'phone'):
        if tidy(phone) != phone:
            User.objects.filter(pk=pk).update(phone=tidy(phone))


def agreed_on_paper(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.exclude(mdc__isnull=True).exclude(mdc='').filter(repeater_agreement='') \
        .update(repeater_agreement='paper')


def passwords(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for pk in list(User.objects.filter(password='').values_list('pk', flat=True)):
        User.objects.filter(pk=pk).update(password=make_password(None))


def dormant_meeting_kinds(apps, schema_editor):
    Prefs = apps.get_model('accounts', 'UserPreferences')
    Prefs.meeting_invite_subscriptions.through.objects.filter(userpreferences__meeting_invites=False).delete()


def stand_ins(apps, schema_editor):
    Officer = apps.get_model('accounts', 'Officer')
    by_title = {o.title: o for o in Officer.objects.all()}
    for officer in Officer.objects.filter(stands_in_for__isnull=True):
        target = by_title.get(covered(officer.title))
        if target is not None and target.pk != officer.pk:
            officer.stands_in_for = target
            officer.save(update_fields=['stands_in_for'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0015_new_tables_and_columns'),
    ]

    operations = [migrations.RunPython(step, migrations.RunPython.noop) for step in (
        phones, stand_ins, agreed_on_paper, passwords, dormant_meeting_kinds)]
