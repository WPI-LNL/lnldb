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


def pager_context(request, page, window=2):
    """
    What the page links under a long list need: first and last, the pages either
    side of this one, previous and next, and the rest of the querystring for the
    "Go to page" box. Every link keeps the list's other parameters (search,
    sort, filters) and swaps only ``page``. Shared by every paginated list, so
    they all page the same way (#978).
    """
    from django.http import QueryDict
    params = request.GET.copy() if request is not None else QueryDict(mutable=True)
    params.pop('page', None)
    rest = params.urlencode()

    def url(number):
        return '?page=%d%s' % (number, '&' + rest if rest else '')

    last = page.paginator.num_pages
    shown = sorted({1, last} | set(range(max(1, page.number - window), min(last, page.number + window) + 1)))
    links = []
    for number in shown:
        # A gap of one page is drawn as that page; anything wider as a dash.
        if links and number - links[-1]['number'] == 2:
            links.append({'number': number - 1, 'url': url(number - 1)})
        elif links and number - links[-1]['number'] > 2:
            links.append({'number': None})
        links.append({'number': number, 'url': url(number), 'current': number == page.number})
    return {
        'page': page,
        'links': links,
        'previous_url': url(page.previous_page_number()) if page.has_previous() else None,
        'next_url': url(page.next_page_number()) if page.has_next() else None,
        'hidden': [(key, value) for key in params for value in params.getlist(key)],
    }


@register.inclusion_tag('partials/_pager.html', takes_context=True)
def pager(context, page, window=2):
    """ ``{% pager page %}``: the page links and "Go to page" box under a long list. Nothing for one page. """
    return pager_context(context.get('request'), page, window)


def record_url(obj):
    """ The page of a saved record, when it has one. Events and people have pages but no get_absolute_url. """
    if obj is None or not getattr(obj, 'pk', None):
        return None
    from django.urls import reverse
    from django.contrib.auth import get_user_model
    from events.models import BaseEvent
    if isinstance(obj, BaseEvent):
        return reverse('events:detail', args=[obj.pk])
    if isinstance(obj, get_user_model()):
        return reverse('accounts:detail', args=[obj.pk])
    if hasattr(obj, 'get_absolute_url'):
        try:
            return obj.get_absolute_url()
        except Exception:
            return None
    return None


@register.simple_tag(takes_context=True)
def form_back(context, form=None):
    """
    Where "Cancel" on a form page goes (#329): the ``back_url`` the view gave, else
    the page of the record being edited, else nowhere (a new record has no page
    yet, and guessing from the browser's history sends people round in circles).
    """
    if context.get('back_url'):
        return context['back_url']
    for name in ('event', 'object', 'instance'):
        url = record_url(context.get(name))
        if url:
            return url
    form = form if form is not None else context.get('form')
    url = record_url(getattr(form, 'instance', None))
    if url:
        return url
    # A new record has no page yet: back to the list it belongs to (the open tab).
    tab = current_tab(context)
    return tab.url if tab else ''


def current_tab(context):
    shell = context.get('shell')
    try:
        tabs = shell['tabs'] if shell else []
    except (KeyError, TypeError):
        return None
    return next((t for t in tabs if t.active), None)


@register.inclusion_tag('partials/_back_to_tab.html', takes_context=True)
def back_to_tab(context):
    """ ``{% back_to_tab %}``: "← Members" above a record's title, back to the list it sits under. """
    return {'tab': current_tab(context)}
