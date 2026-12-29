"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('pages', '0006_onboardingrecord_onboardingscreen'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='page',
            name='imgs',
        ),
        migrations.RemoveField(
            model_name='onboardingrecord',
            name='screens',
        ),
        migrations.RemoveField(
            model_name='onboardingrecord',
            name='user',
        ),
        migrations.RemoveField(
            model_name='onboardingscreen',
            name='groups',
        ),
        migrations.RemoveField(
            model_name='onboardingscreen',
            name='users',
        ),
        migrations.DeleteModel(
            name='CarouselImg',
        ),
        migrations.DeleteModel(
            name='Page',
        ),
        migrations.DeleteModel(
            name='OnboardingRecord',
        ),
        migrations.DeleteModel(
            name='OnboardingScreen',
        ),
    ]
