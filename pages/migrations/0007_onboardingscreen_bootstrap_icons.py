import re

from django.db import migrations, models

# Font Awesome went with the move to Bootstrap 5; onboarding screens store their icon as HTML.
# Font Awesome name -> Bootstrap Icons name. Names not listed keep their name, as a Bootstrap icon.
FA_TO_BI = {
    'slack': 'slack',
    'id-badge': 'person-badge',
    'user-clock': 'clock',
    'clock': 'clock',
    'user': 'person',
    'users': 'people',
    'calendar': 'calendar',
    'calendar-alt': 'calendar-week',
    'envelope': 'envelope',
    'camera': 'camera',
    'check-circle': 'check-circle',
    'exclamation-triangle': 'exclamation-triangle',
    'info-circle': 'info-circle',
    'lightbulb': 'lightbulb',
    'link': 'link-45deg',
    'lock': 'lock',
    'mobile-alt': 'phone',
    'spotify': 'spotify',
    'star': 'star',
}

FA_ICON = re.compile(r'class="(?:fab|far|fas|fa) fa-([\w-]+)(?: fa-(\d)x)?"')
BI_ICON = re.compile(r'class="bi bi-([\w-]+)(?: lnl-icon-(\d)x)?"')


def to_bootstrap_icons(apps, schema_editor):
    OnboardingScreen = apps.get_model('pages', 'OnboardingScreen')
    for screen in OnboardingScreen.objects.exclude(icon__isnull=True).exclude(icon=''):
        def swap(m):
            size = ' lnl-icon-%sx' % m.group(2) if m.group(2) else ''
            return 'class="bi bi-%s%s"' % (FA_TO_BI.get(m.group(1), m.group(1)), size)
        icon = FA_ICON.sub(swap, screen.icon)
        if icon != screen.icon:
            screen.icon = icon
            screen.save(update_fields=['icon'])


def to_font_awesome(apps, schema_editor):
    OnboardingScreen = apps.get_model('pages', 'OnboardingScreen')
    back = {}
    for fa, bi in FA_TO_BI.items():
        back.setdefault(bi, fa)
    brands = {'slack', 'spotify'}
    for screen in OnboardingScreen.objects.exclude(icon__isnull=True).exclude(icon=''):
        def swap(m):
            name = back.get(m.group(1), m.group(1))
            size = ' fa-%sx' % m.group(2) if m.group(2) else ''
            return 'class="%s fa-%s%s"' % ('fab' if name in brands else 'fas', name, size)
        icon = BI_ICON.sub(swap, screen.icon)
        if icon != screen.icon:
            screen.icon = icon
            screen.save(update_fields=['icon'])


class Migration(migrations.Migration):

    dependencies = [
        ('pages', '0006_onboardingrecord_onboardingscreen'),
    ]

    operations = [
        migrations.AlterField(
            model_name='onboardingscreen',
            name='icon',
            field=models.CharField(blank=True, help_text='Icon or image HTML. Icons come from Bootstrap Icons, e.g. an i element with class "bi bi-slack lnl-icon-7x"', max_length=300, null=True),
        ),
        migrations.RunPython(to_bootstrap_icons, to_font_awesome),
    ]
