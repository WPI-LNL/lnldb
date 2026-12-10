"""Custom pages written in the admin, and the onboarding screens new members see."""
from django.db import models
from django.conf import settings
from django.contrib.auth.models import Group


class Page(models.Model):
    """A page written in the admin and served at ``/<slug>/`` (the last URL pattern, so it never hides another
    page). The body is HTML."""
    title = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    description = models.TextField(blank=True, help_text="This page description may appear in search engine results "
                                                         "and along with any links to this page.")

    body = models.TextField(help_text="Accepts raw text and/or HTML input")
    body_in_jumbo = models.BooleanField(default=False)
    noindex = models.BooleanField(default=False, verbose_name="Hide from search engines")
    sitemap = models.BooleanField(default=False, verbose_name="Include in Sitemap")
    sitemap_category = models.CharField(max_length=32, blank=True, null=True)

    css = models.TextField(blank=True, verbose_name="CSS")

    imgs = models.ManyToManyField('CarouselImg', blank=True)

    def __str__(self):
        return self.title


class CarouselImg(models.Model):
    """A picture in a custom page's carousel, optionally linking to another page."""
    internal_name = models.CharField(max_length=64)
    img = models.ImageField(upload_to='carousel')
    href = models.ForeignKey('Page', on_delete=models.SET_NULL, null=True, blank=True)
    caption_title = models.CharField(max_length=64, null=True, blank=True)
    caption_desc = models.CharField(max_length=128, null=True, blank=True)

    def __str__(self):
        return self.internal_name


class OnboardingScreen(models.Model):
    """A screen shown once to chosen people or groups after they log in, before Home. ``events.views.indices.admin``
    sends people through the ones they haven't seen."""
    title = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    icon = models.CharField(max_length=300, blank=True, null=True,
                            help_text='Icon or image HTML. Icons come from Bootstrap Icons, '
                                      'e.g. an i element with class "bi bi-slack lnl-icon-7x"')
    content = models.TextField()
    users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, help_text='Select users to display this to')
    groups = models.ManyToManyField(Group, blank=True, help_text='Select groups of users to display this to.')
    inverted = models.BooleanField(default=False, verbose_name='Dark Theme')
    action_title = models.CharField(max_length=32, verbose_name='Action Button - Text', blank=True, null=True,
                                    help_text='If left blank this button will not be displayed')
    action_href = models.URLField(max_length=128, verbose_name='Action Button - href', blank=True, null=True,
                                  help_text='URL to go to when clicked. If not supplied button will not be displayed.')
    action_color = models.CharField(max_length=16, verbose_name='Action Button - Color', blank=True, null=True)
    new_window = models.BooleanField(default=False, verbose_name='Action Button - Open in New Window')
    next_btn = models.CharField(max_length=32, verbose_name='Next Button - Text', blank=True, null=True,
                                help_text='Defaults to "Next"')

    def __str__(self):
        return self.title


class OnboardingRecord(models.Model):
    """Which onboarding screens a person has seen."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    screens = models.ManyToManyField(OnboardingScreen, related_name='records', blank=True)

    def __str__(self):
        return self.user.name
