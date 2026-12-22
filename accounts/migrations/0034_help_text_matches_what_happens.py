"""Two help texts that said the wrong thing: the carrier is unused now that nothing sends texts, and the box about your
own changes skips their notices when ticked. Only the words change, nothing in the tables."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0033_unusable_passwords'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='carrier',
            field=models.CharField(blank=True, choices=[('', 'Opt-out'), ('txt.att.net', 'AT&T'), ('myboostmobile.com', 'Boost Mobile'), ('mms.cricketwireless.net', 'Cricket'), ('msg.fi.google.com', 'Google Fi'), ('mymetropcs.com', 'Metro PCS'), ('mmst5.tracfone.com', 'Simple Mobile'), ('messaging.sprintpcs.com', 'Sprint'), ('tmomail.net', 'T-Mobile'), ('vtext.com', 'Verizon'), ('vmobl.com', 'Virgin Mobile'), ('vmobile.ca', 'Virgin Mobile Canada'), ('vtext.com', 'Xfinity Mobile')], default='', help_text='Unused: nothing sends texts any more.', max_length=25, null=True, verbose_name='Cellular Carrier'),
        ),
        migrations.AlterField(
            model_name='userpreferences',
            name='ignore_user_action',
            field=models.BooleanField(default=False, help_text='Tick to skip notices about changes you make yourself.'),
        ),
    ]
