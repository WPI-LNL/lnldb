"""Marks the discounts that events earned by what they booked, so they go when it changes, and gives the Officer group the
permission to send quotes and estimates."""
from django.db import migrations


def mark_automatic(apps, schema_editor):
    """A discount an event has and has earned came from the automatic rule. One it hasn't earned was ticked by hand, or
    is left over from a service since removed: those stay for an officer to look at."""
    EventDiscount = apps.get_model('events', 'EventDiscount')
    ServiceInstance = apps.get_model('events', 'ServiceInstance')
    for discount in apps.get_model('events', 'Discount').objects.all():
        needs = set(discount.required_categories.values_list('pk', flat=True))
        if not needs:
            continue
        booked = {}
        for event, category in ServiceInstance.objects.filter(
                event__in=EventDiscount.objects.filter(discount=discount).values('event')).order_by().values_list(
                'event', 'service__category'):
            booked.setdefault(event, set()).add(category)
        earned = [event for event, categories in booked.items() if needs <= categories]
        for start in range(0, len(earned), 500):
            EventDiscount.objects.filter(discount=discount, event__in=earned[start:start + 500]).update(automatic=True)


def let_officers_send(apps, schema_editor):
    """Give the Officer group the new permission, as 0025 does."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='send_event_documents',
        defaults={'name': 'Send quotes and estimates, and record that a quote was accepted'})
    officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0041_frozen_percentages'),
    ]

    operations = [
        migrations.RunPython(mark_automatic, migrations.RunPython.noop),
        migrations.RunPython(let_officers_send, migrations.RunPython.noop),
    ]
