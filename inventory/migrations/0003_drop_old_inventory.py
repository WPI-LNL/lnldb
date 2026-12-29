"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0002_delete_accessrecord'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='equipmentclass',
            name='category',
        ),
        migrations.RemoveField(
            model_name='equipmentitem',
            name='item_type',
        ),
        migrations.RemoveField(
            model_name='equipmentitem',
            name='case',
        ),
        migrations.RemoveField(
            model_name='equipmentitem',
            name='home',
        ),
        migrations.RemoveField(
            model_name='equipmentmaintentry',
            name='equipment',
        ),
        migrations.RemoveField(
            model_name='equipmentmaintentry',
            name='status',
        ),
        migrations.RemoveField(
            model_name='equipmentmaintentry',
            name='user',
        ),
        migrations.DeleteModel(
            name='EquipmentCategory',
        ),
        migrations.DeleteModel(
            name='EquipmentClass',
        ),
        migrations.DeleteModel(
            name='EquipmentItem',
        ),
        migrations.DeleteModel(
            name='EquipmentStatus',
        ),
        migrations.DeleteModel(
            name='EquipmentMaintEntry',
        ),
    ]
