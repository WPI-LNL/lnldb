"""Club details: one row with the club's addresses, phone and links, which were settings and typed in templates. The row
starts from the settings where this site has them, so an address set for this server stays, and from what the code said
otherwise. Officers may see and change it. Rolling back drops the row, and the settings count again."""
from django.conf import settings
from django.db import migrations, models


#: Fields that were settings, by the setting. A site can still have one in ``local_settings.py`` or its environment.
WERE_SETTINGS = {
    'DEFAULT_TO_ADDR': 'email', 'EMAIL_TARGET_P': 'president_email', 'EMAIL_TARGET_VP': 'vp_email',
    'EMAIL_TARGET_VP_DB': 'vp_list_email', 'EMAIL_TARGET_S': 'secretary_email', 'EMAIL_TARGET_T': 'treasurer_email',
    'WEBMASTER_EMAIL': 'webmaster_email', 'EMAIL_TARGET_W': 'webmaster_email', 'EMAIL_TARGET_HP': 'hp_email',
    'REPEATER_GUIDELINES_URL': 'repeater_guidelines_url',
}


def make_the_row(apps, schema_editor):
    values = {field: getattr(settings, name) for name, field in WERE_SETTINGS.items() if getattr(settings, name, None)}
    apps.get_model('data', 'ClubDetails').objects.get_or_create(pk=1, defaults=values)


def _permissions(apps):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(app_label='data', model='clubdetails')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename='%s_clubdetails' % action,
                                             defaults={'name': 'Can %s club details' % action})[0]
            for action in ('change', 'view')]


def let_officers(apps, schema_editor):
    """A new database has no Officer group yet, and ``fixtures/groups.json`` gives it these."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def take_back(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('data', '0031_radios_section_to_role_block'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClubDetails',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(default='lnl@wpi.edu', help_text='On bills, quotes and workorders, and the Contact us link of every email.', max_length=254, verbose_name='Club')),
                ('president_email', models.EmailField(default='lnl-p@wpi.edu', help_text='Told about keys and temp cards.', max_length=254, verbose_name='President')),
                ('vp_email', models.EmailField(default='lnl-vp@wpi.edu', help_text='Who quotes and emails say to write to about an event.', max_length=254, verbose_name='Vice President')),
                ('vp_list_email', models.EmailField(default='gr-lnl-vp-db@wpi.edu', help_text='Gets what the site says about events: edits, survey answers, what is missing.', max_length=254, verbose_name="Vice President's list")),
                ('secretary_email', models.EmailField(default='lnl-s@wpi.edu', help_text='Gets replies to meeting notices and welcome emails.', max_length=254, verbose_name='Secretary')),
                ('treasurer_email', models.EmailField(default='lnl-t@wpi.edu', help_text='On bills. Gets a copy of each, worktags and the billing digest.', max_length=254, verbose_name='Treasurer')),
                ('webmaster_email', models.EmailField(default='lnl-w@wpi.edu', help_text="Who pages say to write to when something is wrong. Error emails go to the address in the server's settings.", max_length=254, verbose_name='Webmaster')),
                ('hp_email', models.EmailField(default='lnl-hp@wpi.edu', help_text='Told about films and PIT requests.', max_length=254, verbose_name='Head Projectionist')),
                ('news_email', models.EmailField(default='lnl-news@wpi.edu', help_text='Named on Preferences.', max_length=254, verbose_name='LNL News list')),
                ('chiefs_needed_lists', models.CharField(default='gr-lnl-needcc and lnl-active', help_text='The mailing lists Preferences says those alerts go to.', max_length=200, verbose_name='Crew chiefs needed lists')),
                ('phone', models.CharField(blank=True, default='508-831-5595', help_text='On workorders. Blank for none.', max_length=30)),
                ('care_of', models.CharField(blank=True, default='Student Activities Office', help_text="The office on workorders' and old bills' address. Blank for none.", max_length=100)),
                ('street', models.CharField(default='100 Institute Road', max_length=100)),
                ('city', models.CharField(default='Worcester, MA', max_length=100, verbose_name='City and state')),
                ('zip_code', models.CharField(default='01609-2280', help_text='Bills and SGA forms print its first part.', max_length=10, verbose_name='ZIP code')),
                ('repeater_guidelines_url', models.URLField(default='https://wiki.lnl.wpi.edu/policies/radios', help_text='What members agree to before using radios.', max_length=500, verbose_name='Repeater guidelines')),
                ('privacy_url', models.URLField(default='https://lnl.wpi.edu/legal/privacy/', help_text='What new members agree to.', max_length=500, verbose_name='Privacy policy')),
                ('opt_out_url', models.URLField(default='https://lnl.wpi.edu/legal/opt-out', help_text='In meeting notices and on Preferences.', max_length=500, verbose_name='Mailing list opt-out')),
                ('photos_url', models.URLField(default='https://wpi0.sharepoint.com/sites/gr-lnl/Event%20Photos/Forms/Thumbnails.aspx?view=7&q=', help_text="Up to where the event's name goes, which the site adds.", max_length=500, verbose_name='Event photos')),
                ('slack_url', models.URLField(default='https://wpilnl.slack.com', help_text='Where a #channel in a description links.', max_length=500, verbose_name='Slack workspace')),
                ('callers_note', models.TextField(default='Listed Authorized Callers are the only members authorized to request access or green/red-light doors on behalf of LNL by calling dispatch. All requests for access on behalf of LNL by unauthorized individuals should be ignored and LNL should be notified at {email}.', help_text="{email} becomes the club's address.", verbose_name='Above the authorized callers')),
                ('stage_note', models.TextField(default='Listed below are the only members who have the training and authorization to access the Above-Stage area of Alden and perform stage rigging with the supervision of an authorized caller.', help_text="{email} becomes the club's address.", verbose_name='Above those trained for the stage')),
            ],
            options={
                'verbose_name': 'club details',
                'verbose_name_plural': 'club details',
            },
        ),
        migrations.RunPython(make_the_row, migrations.RunPython.noop),
        migrations.RunPython(let_officers, take_back),
    ]
