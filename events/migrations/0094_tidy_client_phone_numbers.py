"""Clients' US phone numbers written one way, (508) 555-0100, as saving a client now does (``data/phones.py``).
Anything else, such as an extension or a leftover "(", is left as it was. Going back leaves them tidied: only the
punctuation changed."""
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
    Organization = apps.get_model('events', 'Organization')
    for pk, phone in Organization.objects.exclude(phone='').values_list('pk', 'phone'):
        if tidy(phone) != phone:
            Organization.objects.filter(pk=pk).update(phone=tidy(phone))


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0093_merge_films_and_help_text'),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
