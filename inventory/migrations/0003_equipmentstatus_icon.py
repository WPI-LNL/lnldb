from django.db import migrations, models

# Glyphicons names stored on each status, and the Bootstrap Icons names that replace them.
GLYPHICON_TO_ICON = {
    'ok': 'check-circle',
    'wrench': 'wrench',
    'trash': 'trash',
    'fire': 'fire',
    'remove': 'x-lg',
    'ok-circle': 'check-circle',
    'alert': 'exclamation-triangle',
    'time': 'clock',
}


def to_icons(apps, schema_editor):
    EquipmentStatus = apps.get_model('inventory', 'EquipmentStatus')
    for status in EquipmentStatus.objects.all():
        new = GLYPHICON_TO_ICON.get(status.icon)
        if new and new != status.icon:
            status.icon = new
            status.save(update_fields=['icon'])


def to_glyphicons(apps, schema_editor):
    EquipmentStatus = apps.get_model('inventory', 'EquipmentStatus')
    back = {}
    for old, new in GLYPHICON_TO_ICON.items():
        back.setdefault(new, old)
    for status in EquipmentStatus.objects.all():
        old = back.get(status.icon)
        if old and old != status.icon:
            status.icon = old
            status.save(update_fields=['icon'])


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0002_delete_accessrecord'),
    ]

    operations = [
        migrations.RenameField(
            model_name='equipmentstatus',
            old_name='glyphicon',
            new_name='icon',
        ),
        migrations.AlterField(
            model_name='equipmentstatus',
            name='icon',
            field=models.CharField(help_text='A Bootstrap Icons name, e.g. check-circle or wrench', max_length=32),
        ),
        migrations.RunPython(to_icons, to_glyphicons),
    ]
