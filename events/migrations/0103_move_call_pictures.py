"""A card's picture moves to its event or group (the newest card's, when several cards share one), and the Officer group
gets the permission to make slide decks. Going back puts each event's or group's picture on its newest card that has
none, and takes the permission back."""
from django.db import migrations


def forward(apps, schema_editor):
    option = apps.get_model('events', 'CallOption')
    event, group = apps.get_model('events', 'Event2019'), apps.get_model('events', 'EventGroup')
    for card in option.objects.exclude(picture='').order_by('added_on', 'pk'):  # the newest last, so it wins
        if card.event_id:
            event.objects.filter(pk=card.event_id).update(picture=card.picture.name)
        elif card.group_id:
            group.objects.filter(pk=card.group_id).update(picture=card.picture.name)
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='slidedeck')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='make_slide_decks', defaults={'name': 'Make the GBM slide decks'})
    officer.permissions.add(permission)


def backward(apps, schema_editor):
    option = apps.get_model('events', 'CallOption')
    event, group = apps.get_model('events', 'Event2019'), apps.get_model('events', 'EventGroup')
    for item in event.objects.exclude(picture=''):
        option.objects.filter(pk=option.objects.filter(event_id=item.pk).order_by('-added_on', '-pk')
                              .values('pk')[:1]).update(picture=item.picture.name)
    for item in group.objects.exclude(picture=''):
        option.objects.filter(pk=option.objects.filter(group_id=item.pk).order_by('-added_on', '-pk')
                              .values('pk')[:1]).update(picture=item.picture.name)
    permission = apps.get_model('auth', 'Permission').objects.filter(
        content_type__app_label='events', content_type__model='slidedeck', codename='make_slide_decks').first()
    if permission is not None:
        permission.group_set.clear()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0102_slide_decks_and_pictures'),
    ]

    operations = [migrations.RunPython(forward, backward)]
