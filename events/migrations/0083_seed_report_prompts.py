"""Seeds the suggestions listed above the crew chief report box (``ReportPrompt``) with the ones the writing page showed
until now, and lets officers edit them in the admin."""
from django.db import migrations

PROMPTS = (
    'How was it set up, and roughly with what?',
    'What changed at the last minute, and what went wrong?',
    'Was it the size it was booked as?',
)
CODENAMES = ('add_reportprompt', 'change_reportprompt', 'delete_reportprompt')


def _permissions(apps):
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='reportprompt')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename=codename,
                                             defaults={'name': 'Can %s report prompt' % codename.split('_')[0]})[0]
            for codename in CODENAMES]


def seed(apps, schema_editor):
    ReportPrompt = apps.get_model('events', 'ReportPrompt')
    if not ReportPrompt.objects.exists():
        for order, text in enumerate(PROMPTS, start=1):
            ReportPrompt.objects.create(text=text, order=order * 10)
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def unseed(apps, schema_editor):
    apps.get_model('events', 'ReportPrompt').objects.filter(text__in=PROMPTS).delete()
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0082_reportprompt'),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
