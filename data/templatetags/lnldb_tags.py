import re

from django import template
from django.utils.timezone import localtime
from django.conf import settings

try:
    basestring
except NameError:
    basestring = str  # py3
register = template.Library()


@register.filter()
def daterange(datetime_start, datetime_end):
    out_str = ""
    datetime_start = localtime(datetime_start)
    out_str += datetime_start.strftime("%a %m/%d/%y %I:%M %p - ")
    datetime_end = localtime(datetime_end)
    if datetime_start.date() == datetime_end.date():
        out_str += datetime_end.strftime("%I:%M %p")
    else:
        out_str += datetime_end.strftime("%a %m/%d/%y %I:%M %p")
    return out_str


@register.filter()
def is_list(string):
    return hasattr(string, '__iter__') and not isinstance(string, basestring)


@register.simple_tag(takes_context=True)
def get_base_url(context):
    if 'request' in context:
        request = context['request']
        return "%s://%s" % (request.scheme, request.get_host())
    # try to guess if the server has https
    is_secure = settings.SECURE_SSL_REDIRECT or settings.SESSION_COOKIE_SECURE\
            or settings.SECURE_HSTS_SECONDS
    scheme = 'https' if is_secure else 'http'
    return '%s://%s' % (scheme, settings.ALLOWED_HOSTS[0])


@register.filter()
def minutes_seconds(millis):
    minutes = int(millis / 60000)
    seconds = (millis / 1000) - (minutes * 60)
    return "%i:%02d" % (minutes, seconds)

@register.filter
@template.defaultfilters.stringfilter
def lnl_caps(text):
    return re.sub(r'lnl', 'LNL', text, flags=re.IGNORECASE)


# Semantic UI colour names, still stored on onboarding screens and passed by views, to Bootstrap 5 buttons.
_BUTTON_COLOURS = {
    'primary': 'btn-primary', 'blue': 'btn-primary', 'teal': 'btn-info', 'green': 'btn-success',
    'olive': 'btn-success', 'yellow': 'btn-warning', 'orange': 'btn-warning', 'red': 'btn-danger',
    'secondary': 'btn-secondary', 'grey': 'btn-secondary', 'gray': 'btn-secondary', 'black': 'btn-dark',
}


@register.filter()
def lnl_button_class(colour):
    """A colour name ("yellow", "green", or a Bootstrap name like "success") as a Bootstrap 5 button class."""
    colour = (colour or '').strip().lower()
    if colour in _BUTTON_COLOURS:
        return _BUTTON_COLOURS[colour]
    if colour in ('success', 'danger', 'warning', 'info', 'light', 'dark'):
        return 'btn-' + colour
    return 'btn-primary'
