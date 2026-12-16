"""Template tags used across the site: dates and date ranges, the pager, button colours, the current tab, and
small formatting helpers. Load with ``{% load lnldb_tags %}``."""
import datetime
import re

from django import template
from django.utils.formats import date_format, time_format
from django.utils.safestring import mark_safe
from django.utils.timezone import is_aware, localtime
from django.conf import settings

try:
    basestring
except NameError:
    basestring = str
register = template.Library()


#: The site's date formats (lnldb/formats/en/formats.py), with the day of the week where it matters.
WHEN_FORMAT = 'D, M j, Y · g:i A'
DAY_FORMAT = 'D, M j, Y'


def _local(value):
    """A timezone-aware datetime in local time; anything else unchanged."""
    return localtime(value) if isinstance(value, datetime.datetime) and is_aware(value) else value


@register.filter()
def when(value):
    """ A moment something is on: "Sun, Jun 9, 2019 · 1:00 PM". A date alone gets the day form; anything
    else (a generic table cell's name or number) passes through unchanged. """
    if value is None or value == '':
        return ''
    if not isinstance(value, datetime.date):
        return value
    if not isinstance(value, datetime.datetime):
        return date_format(value, DAY_FORMAT)
    return date_format(_local(value), WHEN_FORMAT)


@register.filter()
def day(value):
    """ The day something is on: "Sun, Jun 9, 2019". """
    if not value:
        return ''
    return date_format(_local(value), DAY_FORMAT)


def format_range(start, end):
    """ "Sun, Jun 9, 2019 · 1:00 PM – 2:00 PM", or both days in full when it runs overnight. """
    if not start:
        return ''
    start = _local(start)
    if not end:
        return date_format(start, WHEN_FORMAT)
    end = _local(end)
    if start.date() == end.date():
        return '%s – %s' % (date_format(start, WHEN_FORMAT), time_format(end, 'g:i A'))
    return '%s – %s' % (date_format(start, WHEN_FORMAT), date_format(end, WHEN_FORMAT))


@register.filter()
def daterange(datetime_start, datetime_end):
    """``format_range`` as a filter: ``{{ start|daterange:end }}``."""
    return format_range(datetime_start, datetime_end)


@register.filter()
def timerange(datetime_start, datetime_end):
    """``{{ start|timerange:end }}``: "1:00 PM – 2:00 PM", for a list that already names the day; an end on another day
    says that day ("9:00 PM – Sat, Aug 15, 2026 · 2:00 AM")."""
    if not datetime_start:
        return ''
    start = _local(datetime_start)
    if not datetime_end:
        return time_format(start, 'g:i A')
    end = _local(datetime_end)
    shown = time_format(end, 'g:i A') if end.date() == start.date() else date_format(end, WHEN_FORMAT)
    return '%s – %s' % (time_format(start, 'g:i A'), shown)


@register.inclusion_tag('partials/_month_grid.html')
def month_grid(days, notes=None, most=3):
    """
    ``{% month_grid days notes %}``: a small calendar of each month the dates in ``days`` fall in, Sunday first, with
    those days marked and today outlined. ``notes`` maps a date to what is on it, said on hover and to screen readers.
    Drawn on the server, so it prints and needs no script. More than ``most`` months draws nothing: a list says it better.
    """
    import calendar
    from django.utils import timezone
    days, notes = set(days or ()), notes or {}
    if not days:
        return {'months': []}
    first, last = min(days), max(days)
    count = (last.year - first.year) * 12 + last.month - first.month + 1
    if count > most:
        return {'months': []}
    today = timezone.localdate()
    weeks = calendar.Calendar(firstweekday=6)
    months = []
    year, month = first.year, first.month
    for _ in range(count):
        months.append({
            'title': date_format(datetime.date(year, month, 1), 'F Y'),
            'weeks': [[{'date': d, 'on': d in days, 'today': d == today, 'note': notes.get(d, '')} if d.month == month
                       else None for d in week] for week in weeks.monthdatescalendar(year, month)],
        })
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return {'months': months, 'weekdays': [(name, name[:2]) for name in
                                           ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')]}


@register.filter()
def phone(value):
    """ A phone number, or the dash when it has no digits: an old input mask saved a lone "(" for some clients. """
    return value if value and any(c.isdigit() for c in str(value)) else or_dash(None)


@register.filter()
def or_dash(value):
    """ The value, or the grey dash for nothing here (None or an empty string; 0 is a value). """
    if value is None or value == '':
        return mark_safe('<span class="lnl-na" title="None">&mdash;</span>')
    return value


@register.filter()
def is_list(string):
    """True for a list or other iterable that isn't a string."""
    return hasattr(string, '__iter__') and not isinstance(string, basestring)


@register.simple_tag(takes_context=True)
def get_base_url(context):
    """The site's address, from the request, or from settings when there is none (in emails)."""
    if 'request' in context:
        request = context['request']
        return "%s://%s" % (request.scheme, request.get_host())
    # No request: assume https if any of the https settings is on.
    is_secure = settings.SECURE_SSL_REDIRECT or settings.SESSION_COOKIE_SECURE\
            or settings.SECURE_HSTS_SECONDS
    scheme = 'https' if is_secure else 'http'
    return '%s://%s' % (scheme, settings.ALLOWED_HOSTS[0])


@register.filter()
def minutes_seconds(millis):
    """Milliseconds as minutes and seconds, ``3:07``."""
    minutes = int(millis / 60000)
    seconds = (millis / 1000) - (minutes * 60)
    return "%i:%02d" % (minutes, seconds)

@register.filter
@template.defaultfilters.stringfilter
def lnl_caps(text):
    """Write "lnl" as "LNL" wherever it appears."""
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


def line_cell(bound, label):
    """
    One control of a table of lines, in Bootstrap's look for its kind, red when it has an error, and named by its column
    for screen readers. A yes or no is a switch. Several boxes to tick fold into one line that opens to them: "3 of 7",
    or the field's ``none_text`` and ``all_text`` (default "None" and "All"), which ``formset_rows.js`` keeps up to date.
    """
    from django import forms
    from django.utils.html import format_html
    widget = bound.field.widget
    if isinstance(widget, forms.RadioSelect):  # and CheckboxSelectMultiple: Django puts the class on its wrapper too
        kind = ''
    elif isinstance(widget, forms.CheckboxInput):
        kind = 'form-check-input'
    elif isinstance(widget, forms.Select):
        kind = 'form-select'
    else:
        kind = 'form-control'
    css = ' '.join(filter(None, [widget.attrs.get('class'), kind, 'is-invalid' if bound.errors else '']))
    attrs = {'class': css} if css else {}
    if not isinstance(widget, (forms.MultiWidget, forms.RadioSelect)):
        attrs['aria-label'] = label
    if isinstance(widget, forms.CheckboxInput):
        attrs['role'] = 'switch'
        return format_html('<div class="form-check form-switch">{}</div>', bound.as_widget(attrs=attrs))
    if isinstance(widget, forms.CheckboxSelectMultiple):
        field = bound.field
        chosen, total = len(bound.value() or []), len(field.choices)
        none, everything = getattr(field, 'none_text', 'None'), getattr(field, 'all_text', 'All')
        summary = none if not chosen else everything if chosen == total else '%d of %d' % (chosen, total)
        return format_html('<details class="lnl-choices" data-none="{}" data-all="{}"{}><summary class="form-select">'
                           '<span class="visually-hidden">{}: </span><span class="lnl-choices-sum">{}</span></summary>{}'
                           '</details>', none, everything, ' open' if bound.errors else '', label, summary,
                           bound.as_widget(attrs=attrs))
    return bound.as_widget(attrs=attrs)


@register.inclusion_tag('partials/_formset_table.html')
def formset_table(formset, add_label='Add a line', **columns):
    """
    ``{% formset_table formset name="Name" cost="Cost" %}``: a formset as a table of lines, each with an X that removes
    it, and a button under the table that adds one. ``columns`` names the fields to draw, in order, and their headings;
    with none, every visible field is drawn under its own label. A field left out is posted blank, so leave out only
    what the form can do without. Each control is drawn by ``line_cell``. ``static/js/formset_rows.js`` runs the X and
    the button. A formset of saved lines opens with no blank ones (``data.forms.SavedLinesFirst``).
    """
    empty = formset.empty_form
    if not columns:
        columns = {field.name: field.label for field in empty.visible_fields() if field.name != 'DELETE'}

    def row(form):
        errors = [('', error) for error in form.non_field_errors()]
        errors += [(columns[name], error) for name in columns for error in form[name].errors]
        errors += [(field.label, error) for field in form.hidden_fields() for error in field.errors]
        return {'form': form, 'cells': [line_cell(form[name], columns[name]) for name in columns], 'errors': errors}

    return {
        'formset': formset,
        'labels': list(columns.values()),
        'rows': [row(form) for form in formset],
        'empty_row': {'form': empty, 'cells': [line_cell(empty[name], columns[name]) for name in columns], 'errors': []},
        'rows_selector': '#%s-rows' % formset.prefix,
        'empty_selector': '#%s-empty' % formset.prefix,
        'add_label': add_label,
    }


@register.filter
def form_sections(form):
    """
    ``{% with sections=form|form_sections %}``: the parts of a form laid out in ``data.forms.Section``, for the list
    beside it (``partials/_form_nav.html``): each one's ``key``, ``title`` and how many of its boxes need fixing
    (``errors``). A section the form has no fields left for is left out; a form not in sections gives an empty list.
    """
    from data.forms import Section
    found = []

    def walk(layout_object):
        for item in getattr(layout_object, 'fields', None) or []:
            if isinstance(item, Section):
                if item.present(form):
                    found.append({'key': item.css_id, 'title': item.name,
                                  'errors': sum(1 for name in set(item.names()) if name in form.errors)})
            elif not isinstance(item, str):
                walk(item)
    walk(getattr(getattr(form, 'helper', None), 'layout', None))
    return found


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
    """The tab of the area's tab row that the page is on (from the layout's ``shell``), or None."""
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
