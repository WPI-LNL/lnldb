"""People's US phone numbers written one way, (508) 555-0100, as saving a person now does (``data/phones.py``).
Anything else, such as an extension or a number from abroad, is left as it was. Going back leaves them tidied: only
the punctuation changed."""
import re

from django.db import migrations

# A copy of data.phones.tidy as it was when this was written, so a later change to it can't change what this does.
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


def forward(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for pk, phone in User.objects.exclude(phone__isnull=True).exclude(phone='').values_list('pk', 'phone'):
        if tidy(phone) != phone:
            User.objects.filter(pk=pk).update(phone=tidy(phone))


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0022_help_text_wording'),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
