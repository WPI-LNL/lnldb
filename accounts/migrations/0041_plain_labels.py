"""Plain names in sentence case for a person's boxes, *Declined* for a radio that was turned down, and the site's own words for
an event's parts in someone's preferences. Nothing changes in the database."""
import django.db.models.deletion
import multiselectfield.db.fields
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0040_user_preferences_name'),
    ]

    operations = [
        migrations.AlterField(
            model_name='officer',
            name='img',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='officer_img', to='accounts.profilephoto', verbose_name='Photo'),
        ),
        migrations.AlterField(
            model_name='officer',
            name='title',
            field=models.CharField(max_length=60, verbose_name='Position'),
        ),
        migrations.AlterField(
            model_name='radio',
            name='status',
            field=models.CharField(choices=[('asked', 'Waiting for approval'), ('active', 'In use'), ('turned-down', 'Declined'), ('retired', 'Retired')], default='active', max_length=12),
        ),
        migrations.AlterField(
            model_name='radiochange',
            name='kind',
            field=models.CharField(choices=[('added', 'Added'), ('approved', 'Approved'), ('turned-down', 'Declined'), ('retired', 'Retired'), ('transfer-asked', 'Asked to transfer'), ('transferred', 'Transferred'), ('transfer-turned-down', 'Declined transfer')], max_length=24),
        ),
        migrations.AlterField(
            model_name='user',
            name='addr',
            field=models.TextField(blank=True, null=True, verbose_name='Address or office location'),
        ),
        migrations.AlterField(
            model_name='user',
            name='away_exp',
            field=models.DateField(blank=True, null=True, verbose_name='Away until'),
        ),
        migrations.AlterField(
            model_name='user',
            name='carrier',
            field=models.CharField(blank=True, choices=[('', 'Opt-out'), ('txt.att.net', 'AT&T'), ('myboostmobile.com', 'Boost Mobile'), ('mms.cricketwireless.net', 'Cricket'), ('msg.fi.google.com', 'Google Fi'), ('mymetropcs.com', 'Metro PCS'), ('mmst5.tracfone.com', 'Simple Mobile'), ('messaging.sprintpcs.com', 'Sprint'), ('tmomail.net', 'T-Mobile'), ('vtext.com', 'Verizon'), ('vmobl.com', 'Virgin Mobile'), ('vmobile.ca', 'Virgin Mobile Canada'), ('vtext.com', 'Xfinity Mobile')], default='', help_text='Unused: nothing sends texts any more.', max_length=25, null=True, verbose_name='Cellular carrier'),
        ),
        migrations.AlterField(
            model_name='user',
            name='onboarded',
            field=models.BooleanField(default=False, verbose_name='Onboarding complete'),
        ),
        migrations.AlterField(
            model_name='user',
            name='phone',
            field=models.CharField(blank=True, max_length=24, null=True, verbose_name='Phone number'),
        ),
        migrations.AlterField(
            model_name='user',
            name='wpibox',
            field=models.IntegerField(blank=True, null=True, verbose_name='WPI box number'),
        ),
        migrations.AlterField(
            model_name='userpreferences',
            name='event_edited_field_subscriptions',
            field=multiselectfield.db.fields.MultiSelectField(choices=[('event_name', 'Event name'), ('event_status', 'Status'), ('description', 'Description'), ('location', 'Location'), ('contact', 'Requester'), ('lnl_contact', 'LNL contact'), ('billing_org', 'Payer'), ('datetime_setup_complete', 'Setup complete by'), ('datetime_start', 'Starts'), ('datetime_end', 'Ends'), ('internal_notes', 'Internal notes'), ('billed_in_bulk', 'Billed in bulk'), ('org', 'Client'), ('services', 'Services')], default=['location', 'datetime_setup_complete', 'datetime_start', 'datetime_end'], max_length=171),
        ),
    ]
