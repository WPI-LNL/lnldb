"""Give service categories an order and a "required for activation" box, and fill both in for the club's categories.

Lighting, sound and projection are the three the activation rule asks for. ``fixtures/services.json`` sets the same
values for a new install, where this runs before any category exists.
"""
from django.db import migrations, models

ORDER = {'Lighting': 10, 'Sound': 20, 'Projection': 30, 'Rigging': 40, 'Power': 50, 'Misc': 90}
REQUIRED = ('Lighting', 'Sound', 'Projection')


def fill_in(apps, schema_editor):
    Category = apps.get_model('events', 'Category')
    for name, order in ORDER.items():
        Category.objects.filter(name=name).update(order=order)
    Category.objects.filter(name__in=REQUIRED).update(required_for_activation=True)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0022_chief_setup_optional'),
    ]

    operations = [
        migrations.AddField(
            model_name='category',
            name='order',
            field=models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists of categories. Lowest first.'),
        ),
        migrations.AddField(
            model_name='category',
            name='required_for_activation',
            field=models.BooleanField(default=False, help_text='Someone needs hours on at least one event in this category, in the term, to be suggested for activation.'),
        ),
        migrations.AlterModelOptions(
            name='category',
            options={'ordering': ['order', 'name'], 'verbose_name_plural': 'categories'},
        ),
        # Going back drops both columns, so there is nothing to undo.
        migrations.RunPython(fill_in, migrations.RunPython.noop),
    ]
