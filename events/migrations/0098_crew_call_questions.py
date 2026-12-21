"""The standard questions every new call starts with, the VP's four, and the permission to make calls for the Officer
group. Both are rows, so this is apart from 0097, which makes the tables."""
from django.db import migrations

QUESTIONS = [
    ("Which services are you interested in being crew chief for?", 'departments', True),
    ("Which service do you want to be crew chief for the most? Which part of it do you want to focus on, and which parts "
     "are you less comfortable with?", 'long', False),
    ("Is there anyone you are looking to work with, or not work with?", 'long', False),
    ("Any other comments, questions or concerns?", 'long', False),
]


def seed(apps, schema_editor):
    """Add the four standard questions, unless the site already has standard questions, and give the Officer group the
    permission to make calls. A site without that group is left as it is."""
    question = apps.get_model('events', 'CallQuestion')
    if not question.objects.filter(call__isnull=True, option__isnull=True).exists():
        for order, (text, kind, required) in enumerate(QUESTIONS, start=1):
            question.objects.create(text=text, kind=kind, required=required, order=order * 10)
    group = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if group is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='crewcall')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='make_crew_calls',
        defaults={'name': 'Make calls for crew chief interest'})
    group.permissions.add(permission)


def unseed(apps, schema_editor):
    """Take the permission back from every group. 0097 going back drops the questions with their table."""
    permission = apps.get_model('auth', 'Permission').objects.filter(
        content_type__app_label='events', content_type__model='crewcall', codename='make_crew_calls').first()
    if permission is not None:
        permission.group_set.clear()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0097_crew_calls'),
    ]

    operations = [migrations.RunPython(seed, unseed)]
