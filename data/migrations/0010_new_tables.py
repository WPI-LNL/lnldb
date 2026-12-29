"""From master's last migration to today's models."""
import data.models
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0015_new_tables_and_columns'),
        ('accounts', '__first__'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('data', '0009_remove_extension_endpoints'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClubDetails',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(default='lnl@wpi.edu', help_text='On bills and quotes, and the Contact us link of every email.', max_length=254, verbose_name='Club')),
                ('president_email', models.EmailField(default='lnl-p@wpi.edu', help_text='Told about keys and physical temp IDs.', max_length=254, verbose_name='President')),
                ('vp_email', models.EmailField(default='lnl-vp@wpi.edu', help_text='Who quotes and emails say to write to about an event.', max_length=254, verbose_name='Vice President')),
                ('vp_list_email', models.EmailField(default='gr-lnl-vp-db@wpi.edu', help_text='Gets what the site says about events: edits, survey answers, what is missing.', max_length=254, verbose_name="Vice President's list")),
                ('secretary_email', models.EmailField(default='lnl-s@wpi.edu', help_text='Gets replies to meeting notices and welcome emails.', max_length=254, verbose_name='Secretary')),
                ('treasurer_email', models.EmailField(default='lnl-t@wpi.edu', help_text='On bills. Gets a copy of each, worktags and the billing digest.', max_length=254, verbose_name='Treasurer')),
                ('webmaster_email', models.EmailField(default='lnl-w@wpi.edu', help_text="Who pages say to write to when something is wrong. Error emails go to the address in the server's settings.", max_length=254, verbose_name='Webmaster')),
                ('hp_email', models.EmailField(default='lnl-hp@wpi.edu', help_text='Told about films and PIT requests.', max_length=254, verbose_name='Head Projectionist')),
                ('news_email', models.EmailField(default='lnl-news@wpi.edu', help_text='Named on Preferences.', max_length=254, verbose_name='LNL News list')),
                ('chiefs_needed_lists', models.CharField(default='gr-lnl-needcc and lnl-active', help_text='The mailing lists Preferences says those alerts go to.', max_length=200, verbose_name='Crew chiefs needed lists')),
                ('phone', models.CharField(blank=True, default='508-831-5595', help_text='On old bills. Blank for none.', max_length=30)),
                ('care_of', models.CharField(blank=True, default='Student Activities Office', help_text='The office in the address on old bills. Blank for none.', max_length=100)),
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
        migrations.CreateModel(
            name='JobRun',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=64, unique=True)),
                ('started', models.DateTimeField(blank=True, null=True)),
                ('finished', models.DateTimeField(blank=True, null=True)),
                ('failed', models.BooleanField(default=False)),
                ('message', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'scheduled job',
                'ordering': ['name'],
            },
        ),
        migrations.AlterField(
            model_name='notification',
            name='target',
            field=models.CharField(help_text="A page's path, such as /services/lighting.html or /events/, or a folder's name, such as events. All for every page.", max_length=200),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='name',
            field=models.CharField(blank=True, help_text='What to call it.', max_length=64, null=True),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='new_path',
            field=models.CharField(blank=True, help_text='A path, as above, or a full URL starting with https://.', max_length=200, verbose_name='redirect to'),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='old_path',
            field=models.CharField(db_index=True, help_text='A path without the domain name, such as /events/search/.', max_length=190, verbose_name='redirect from'),
        ),
        migrations.AlterField(
            model_name='resizedredirect',
            name='sitemap',
            field=models.BooleanField(default=False, verbose_name='Include in the sitemap'),
        ),
        migrations.CreateModel(
            name='HomeSection',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(choices=[('checkin', 'Check in (while an event is on)'), ('owed', 'To do after your events'), ('next', 'Your next events'), ('meeting', 'Next meeting'), ('chief', 'Needs a chief'), ('approve', 'Waiting for approval'), ('requests', 'Your upcoming requests (clients)'), ('chief-week', 'Missing a chief this week (the VP)'), ('crew', 'Crew wanted (the VP)'), ('access', 'Card access to do (the President)'), ('payers', 'No payer yet (the Treasurer)'), ('unpaid', 'Unpaid bills (the Treasurer)'), ('year', 'This fiscal year (the Treasurer)'), ('film-details', 'Films needing details (the Head Projectionist)'), ('projectionists', 'Projectionists needed (the Head Projectionist)'), ('film-week', 'Film nights this week (the Head Projectionist)'), ('unadvertised', 'Films not advertised yet (the Head Projectionist)'), ('notices', 'Meeting notices to write (the Secretary)'), ('attendance', 'Attendance to record (the Secretary)'), ('minutes', 'Minutes to write (the Secretary)'), ('membership', 'Active status changes (the Secretary)'), ('put-in', 'Temp IDs to put in (the Advisor)'), ('trainings', 'Trainings expiring (the Technical Director)'), ('jobs', 'Scheduled jobs (the Webmaster)'), ('member-details', 'Members missing details (the Webmaster)'), ('radios', 'Radios (the Repeater Manager)'), ('money', 'Billing and money'), ('term', 'This term (your events, hours and meetings)'), ('soon', 'Happening in the next few days')], max_length=20, unique=True, verbose_name='section')),
                ('active', models.BooleanField(default=True, help_text='Untick to take the section off Home for everyone.', verbose_name='shown')),
                ('order', models.PositiveSmallIntegerField(default=0, help_text='Smaller numbers come first within the same column.')),
                ('groups', models.ManyToManyField(blank=True, help_text='Only these groups see the section. Leave empty for everyone the section is for. Either way, a section only shows to people allowed to use the page it links to.', related_name='home_sections', to='auth.group')),
                ('positions', models.ManyToManyField(blank=True, help_text="Makes it these officers' own: only their holders and whoever stands in for them see it, in the role block at the top of Home. Others don't, even if allowed the page. Leave empty for everyone.", related_name='home_sections', to='accounts.officer')),
                ('role_groups', models.ManyToManyField(blank=True, help_text="Makes it these groups' own, for a role that is a group and not an officer position: only their members see it, in a block at the top of Home headed with the group's name. Leave empty for everyone.", related_name='home_role_sections', to='auth.group')),
            ],
            options={
                'ordering': ('order', 'key'),
            },
        ),
        migrations.CreateModel(
            name='Picture',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('file', models.FileField(editable=False, upload_to='markdown/')),
                ('uploaded_on', models.DateTimeField(auto_now_add=True)),
                ('uploaded_by', models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'picture in Markdown',
                'verbose_name_plural': 'pictures in Markdown',
                'ordering': ['-uploaded_on'],
            },
        ),
        migrations.CreateModel(
            name='QuickLink',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=40)),
                ('url', models.CharField(help_text='A full address (https://...) opens in a new tab; a page on the LNLDB (/db/...) opens in place.', max_length=300, validators=[data.models.link_address], verbose_name='address')),
                ('icon', models.CharField(default='link-45deg', help_text='A Bootstrap Icons name, without "bi-": see icons.getbootstrap.com.', max_length=40, validators=[django.core.validators.RegexValidator('^[a-z0-9-]+$', 'Give the icon name only, in small letters, like book or box-seam.')])),
                ('colour', models.CharField(default='#31708f', help_text="The color of the link's icon.", max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'Give a color as # and six hex digits, like #31708f.')])),
                ('order', models.PositiveSmallIntegerField(default=0, help_text='Smaller numbers come first.')),
                ('active', models.BooleanField(default=True, help_text='Untick to hide the link without deleting it.', verbose_name='shown')),
                ('groups', models.ManyToManyField(blank=True, help_text='Who sees the link. Leave empty for every LNL member.', related_name='quick_links', to='auth.group')),
            ],
            options={
                'ordering': ('order', 'name'),
            },
        ),
        migrations.DeleteModel(
            name='Extension',
        ),
    ]
