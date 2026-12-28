"""Template tags used across the site: dates and date ranges, the gray dash, a person's name as a link, the
pager, tables of lines (``formset_table``), a form's sections and its way back, and small formatting helpers. Load with ``{% load lnldb_tags %}``."""
import datetime
import os
import re

from django import template
from django.urls import NoReverseMatch, reverse
from django.utils.formats import date_format, time_format
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.timezone import is_aware, localdate, localtime
from django.conf import settings

from helpers.challenges import MEMBER_ROLES, with_role

register = template.Library()


#: The site's date formats (lnldb/formats/en/formats.py), with the day of the week where it matters.
WHEN_FORMAT = 'D, M j, Y · g:i\u00a0A'
TIME_FORMAT = 'g:i\u00a0A'  # the space before AM or PM never breaks
DAY_FORMAT = 'D, M j, Y'


def _local(value):
    """A timezone-aware datetime in local time; anything else unchanged."""
    return localtime(value) if isinstance(value, datetime.datetime) and is_aware(value) else value


def _year(fmt, short, *values):
    """``fmt``, without its year when ``short`` and every value is in this year: what emails and Slack write."""
    return fmt.replace(', Y', '') if short and all(value.year == localdate().year for value in values) else fmt


@register.filter()
def deferred(media):
    """ A form's scripts and styles (``{{ form.media|deferred }}``), with each script waiting its turn after the shared
    ones instead of holding up the page (partials/_vendor_assets.html). The pickers' own are left out: ``base.html``
    has loaded them, and a second copy sets every picker up twice. """
    tags = [tag for tag in str(media).splitlines() if '/ajax_select/' not in tag]
    return mark_safe('\n'.join(tags).replace('<script src=', '<script defer src='))


@register.filter()
def when(value, short=False):
    """ A moment something is on: "Sun, Jun 9, 2019 · 1:00 PM". A date alone gets the day form; anything
    else (a generic table cell's name or number) passes through unchanged. ``short`` leaves out this year. """
    if value is None or value == '':
        return ''
    if not isinstance(value, datetime.date):
        return value
    if not isinstance(value, datetime.datetime):
        return date_format(value, _year(DAY_FORMAT, short, value))
    value = _local(value)
    return date_format(value, _year(WHEN_FORMAT, short, value))


@register.filter()
def short_when(value):
    """``when`` for an email or a Slack message: "Sun, Jun 9 · 1:00 PM", with the year only when it isn't this one."""
    return when(value, short=True)


@register.filter()
def day(value, short=False):
    """ The day something is on: "Sun, Jun 9, 2019". ``short`` leaves out this year. """
    if not value:
        return ''
    value = _local(value)
    return date_format(value, _year(DAY_FORMAT, short, value))


@register.filter()
def short_day(value):
    """``day`` for an email or a Slack message: "Sun, Jun 9", with the year only when it isn't this one."""
    return day(value, short=True)


def format_range(start, end, short=False):
    """ "Sun, Jun 9, 2019 · 1:00 PM – 2:00 PM", or both days in full when it runs overnight. ``short`` leaves out
    this year, as ``short_when``. """
    if not start:
        return ''
    start = _local(start)
    if not end:
        return date_format(start, _year(WHEN_FORMAT, short, start))
    end = _local(end)
    fmt = _year(WHEN_FORMAT, short, start, end)
    if start.date() == end.date():
        return '%s – %s' % (date_format(start, fmt), time_format(end, TIME_FORMAT))
    return '%s – %s' % (date_format(start, fmt), date_format(end, fmt))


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
        return time_format(start, TIME_FORMAT)
    end = _local(datetime_end)
    shown = time_format(end, TIME_FORMAT) if end.date() == start.date() else date_format(end, WHEN_FORMAT)
    return '%s – %s' % (time_format(start, TIME_FORMAT), shown)


@register.filter()
def phone(value):
    """ A phone number, or the dash when it has no digits: an old input mask saved a lone "(" for some clients. """
    return value if value and any(c.isdigit() for c in str(value)) else or_dash(None)


@register.filter()
def or_dash(value):
    """ The value, or the gray dash for nothing here (None or an empty string; 0 is a value). """
    if value is None or value == '':
        return mark_safe('<span class="lnl-na" title="None">&mdash;</span>')
    return value


def _opens_profile(request, person):
    """ Whether the profile of ``person`` opens for whoever is signed in (``accounts.perms.may_open_profile``, the
    profile page's own rule). Who is a member is asked once for the page and each answer is kept, so a long crew list
    asks the database no more than a short one. """
    from accounts.perms import may_open_profile
    viewer = getattr(request, 'user', None)
    if viewer is None or not viewer.is_authenticated:
        return False
    if viewer == person or viewer.has_perm('accounts.view_user'):
        return True  # answered before asking who is a member
    if not hasattr(request, '_lnl_profiles'):
        members = set(type(person).objects.filter(with_role(*MEMBER_ROLES)).values_list('pk', flat=True))
        request._lnl_profiles = (members, {})
    members, answers = request._lnl_profiles
    if person.pk not in answers:
        answers[person.pk] = may_open_profile(viewer, person, is_member=person.pk in members)
    return answers[person.pk]


@register.simple_tag(takes_context=True)
def person_link(context, person, opens=None):
    """ A person's name, linked to their profile only for someone the profile opens for, and plain otherwise, so
    nobody is shown a link that refuses them. A long list passes ``opens``, the keys its view asked for all at once
    (``accounts.perms.open_profiles``), and then this asks the database nothing. """
    if not person:
        return or_dash(None)
    if not (person.pk in opens if opens is not None else _opens_profile(context.get('request'), person)):
        return format_html('{}', person)
    return format_html('<a href="{}">{}</a>', reverse('accounts:detail', args=[person.pk]), person)


@register.simple_tag
def club_details():
    """The club's addresses, phone and links (``data.ClubDetails``): ``{% club_details as club %}``, then
    ``{{ club.email }}``."""
    from data.models import ClubDetails
    return ClubDetails.load()


@register.simple_tag
def webmaster_email():
    """The Webmaster's address, for a page or an email that says who to write to."""
    return club_details().webmaster_email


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


@register.filter
@template.defaultfilters.stringfilter
def lnl_caps(text):
    """Write "lnl" as "LNL" wherever it appears."""
    return re.sub(r'lnl', 'LNL', text, flags=re.IGNORECASE)


def pager_context(request, page, window=2, param='page', params=None, at=''):
    """
    What the page links under a long list need: first and last, the pages either
    side of this one, previous and next, and the rest of the querystring for the
    "Go to page" box. Every link keeps the list's other parameters (search,
    sort, filters; or ``params``, a QueryDict) and swaps only the page, which
    ``param`` names. ``at`` is the id on the page every link comes back to, for a
    list that isn't at the top. Shared by every paginated list, so they all page
    the same way (#978).
    """
    from django.http import QueryDict
    if params is None:
        params = request.GET.copy() if request is not None else QueryDict(mutable=True)
    params.pop(param, None)
    rest = params.urlencode()

    def url(number):
        return '?%s=%d%s%s' % (param, number, '&' + rest if rest else '', '#' + at if at else '')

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
        'param': param,
        'at': at,
        'links': links,
        'previous_url': url(page.previous_page_number()) if page.has_previous() else None,
        'next_url': url(page.next_page_number()) if page.has_next() else None,
        'hidden': [(key, value) for key in params for value in params.getlist(key)],
    }


@register.inclusion_tag('partials/_pager.html', takes_context=True)
def pager(context, page, window=2, param='page', at=''):
    """ ``{% pager page %}``: the page links and "Go to page" box under a long list. Nothing for one page. On a page with
    several lists each has its own ``param`` in the address and comes back to its own place, the id ``at``:
    ``{% pager hours param='hours' at='worked' %}``. """
    return pager_context(context.get('request'), page, window, param, at=at)


@register.inclusion_tag('partials/_pager.html')
def admin_pager(cl):
    """ The same pager under a list of the Django admin, whose page is ``p`` in the address (``cl``, its ChangeList). """
    from django.contrib.admin.views.main import PAGE_VAR
    from django.http import QueryDict
    params = QueryDict(cl.get_query_string()[1:], mutable=True)
    pager = pager_context(None, cl.paginator.page(cl.page_num), param=PAGE_VAR, params=params)
    return {**pager, 'jump_form': 'admin-pager-jump'}


def line_cell(bound, label):
    """
    One control of a table of lines, in Bootstrap's look for its kind, red when it has an error, and named by its column
    for screen readers. A yes or no is a switch. Several boxes to tick fold into one line that says what is ticked ("3 of
    7", or the field's ``none_text`` and ``all_text``, default "None" and "All", kept up to date by ``formset_rows.js``)
    and opens a menu of them like the Columns menu. The menu floats over the table, so opening it never moves a column.
    """
    from django import forms
    from django.forms.boundfield import BoundWidget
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
        chosen, total = len(bound.value() or []), len(widget.choices)
        none, everything = getattr(field, 'none_text', 'None'), getattr(field, 'all_text', 'All')
        summary = none if not chosen else everything if chosen == total else '%d of %d' % (chosen, total)
        ticks = format_html_join('', '<label class="dropdown-item lnl-choices-item">{} {}</label>', (
            (BoundWidget(tick.parent_widget, dict(tick.data, attrs={**tick.data['attrs'], 'class': 'form-check-input'}),
                         tick.renderer).tag(wrap_label=False), tick.choice_label) for tick in bound.subwidgets))
        # Fixed, so the menu escapes the table's scrolling box instead of being cut off by it.
        return format_html('<div class="dropdown lnl-choices" data-none="{}" data-all="{}">'
                           '<button type="button" class="form-select{}" data-bs-toggle="dropdown" '
                           'data-bs-auto-close="outside" data-bs-popper-config=\'{{"strategy":"fixed"}}\' '
                           'aria-expanded="false"><span class="visually-hidden">{}: </span>'
                           '<span class="lnl-choices-sum">{}</span></button>'
                           '<div class="dropdown-menu lnl-choices-menu">{}</div></div>',
                           none, everything, ' is-invalid' if bound.errors else '', label, summary, ticks)
    if isinstance(widget, forms.FileInput):
        return file_box(bound, attrs)
    return bound.as_widget(attrs=attrs)


@register.simple_tag
def file_box(bound, attrs=None):
    """
    A file field's box, the one way every form draws it: ``line_cell`` in a table of lines, and crispy's forms through
    ``site_tmpl/bootstrap5/layout/field_file.html``. Django's own and crispy's say "Currently: ..." and print where the
    file is stored. Here a file already kept is a link above the box, named as it was uploaded (the row's ``file_name``
    when it keeps one, else the stored name without its folders), with a Remove tick when the field may be left empty.
    The tick has the name Django's ``ClearableFileInput`` reads, so the form needs nothing of its own.
    """
    from django import forms
    widget = bound.field.widget
    # Without attrs (a crispy form), Bootstrap's look beside any class the widget has, red when it has an error.
    attrs = dict(attrs or {'class': ' '.join(filter(None, [
        widget.attrs.get('class'), 'form-control', 'is-invalid' if bound.errors else '']))})
    if not isinstance(widget, forms.ClearableFileInput):
        return bound.as_widget(attrs=attrs)  # a plain box, or one that takes several files
    box = forms.FileInput(attrs=widget.attrs).render(
        bound.html_name, None, attrs=bound.build_widget_attrs({**attrs, 'id': bound.auto_id}, widget))
    kept = bound.value()
    if not kept or not getattr(kept, 'url', None):
        return box
    clear = ''
    if not bound.field.required and not bound.field.disabled:
        name = widget.clear_checkbox_name(bound.html_name)
        clear = format_html('<label class="lnl-file-clear"><input type="checkbox" class="form-check-input" '
                            'name="{}" id="{}"> Remove</label>', name, widget.clear_checkbox_id(name))
    return format_html('<div class="lnl-file-kept"><a href="{}">{}</a>{}</div>{}', kept.url, kept_name(kept), clear, box)


@register.filter
def kept_name(kept):
    """What a page calls a kept file: the name it was uploaded under (the row's ``file_name`` when the model keeps one
    beside a random stored name), else its stored name without the folders it is stored in."""
    return getattr(getattr(kept, 'instance', None), 'file_name', None) or os.path.basename(kept.name)


def share_choices(lines, names):
    """Read a table's dropdowns from the database once, not once a line: the lines whose field ``names`` offer the same
    rows, by the same query, get the choices the first of them read."""
    from django.core.exceptions import EmptyResultSet
    from django.forms.models import ModelChoiceIterator
    read = {}
    for form in lines:
        for name in names:
            field = form.fields[name]
            if not isinstance(getattr(field.widget, 'choices', None), ModelChoiceIterator):
                continue
            try:
                key = (name, field.empty_label, vars(field).get('label_from_instance'),
                       field.queryset.query.sql_with_params())
            except EmptyResultSet:  # nothing to offer, which Django knows without asking the database
                continue
            if key not in read:
                read[key] = [choice for choice in field.widget.choices]  # list() would count the rows first
            field.widget.choices = read[key]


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
    share_choices([*formset, empty], columns)

    def row(form):
        # A box's errors are one entry with the id Django points the box at, so a screen reader reads them with it.
        errors = [('', error, '') for error in form.non_field_errors()]
        errors += [(columns[name], ' '.join(form[name].errors), form[name].auto_id + '_error')
                   for name in columns if form[name].errors]
        errors += [(field.label, error, '') for field in form.hidden_fields() for error in field.errors]
        return {'form': form, 'cells': cells(form), 'errors': errors}

    def cells(form):
        # Each box with its column's name, which a phone shows over the box in place of the table's head.
        return [(columns[name], cell(form[name], columns[name])) for name in columns]

    def cell(bound, label):
        # The help has no room to be seen, but Django points the box at it by this id.
        if not bound.help_text:
            return line_cell(bound, label)
        return format_html('{}<span class="visually-hidden" id="{}_helptext">{}</span>', line_cell(bound, label),
                           bound.auto_id, bound.help_text)

    return {
        'formset': formset,
        'labels': list(columns.values()),
        'rows': [row(form) for form in formset],
        'empty_row': {'form': empty, 'cells': cells(empty), 'errors': []},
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


def what_to_fix(parts):
    """What a refused form's red summary (``partials/_form_refused.html``) says, from its ``form_sections``: the
    ``trouble``, which is the parts with something wrong, and how many boxes are ``to_fix``."""
    trouble = [part for part in parts if part['errors']]
    return {'trouble': trouble, 'to_fix': sum(part['errors'] for part in trouble)}


def record_url(obj):
    """ The page of a saved record, when it has one. A person has a page but no get_absolute_url. """
    if obj is None or not getattr(obj, 'pk', None):
        return None
    from django.contrib.auth import get_user_model
    from events.models import BaseEvent
    if isinstance(obj, BaseEvent):
        return reverse('events:detail', args=[obj.pk])
    if isinstance(obj, get_user_model()):
        return reverse('accounts:detail', args=[obj.pk])
    if hasattr(obj, 'get_absolute_url'):
        try:
            return obj.get_absolute_url()
        except NoReverseMatch:
            return None
    return None


#: The names a view may give the record its form page is about, in the order they are looked for.
RECORD_NAMES = ('event', 'object', 'instance')


@register.simple_tag(takes_context=True)
def form_back(context, form=None):
    """
    Where "Cancel" on a form page goes (#329): the ``back_url`` the view gave, else
    the page of the record being edited, else the list the open tab shows (a new
    record has no page yet, and guessing from the browser's history sends people
    round in circles). ``back_tab`` is the tab of the record's page the form belongs to ("crew"), to come back to it.
    Empty only on a page with no tab.
    """
    if context.get('back_url'):
        return context['back_url']
    form = form if form is not None else context.get('form')
    for record in [context.get(name) for name in RECORD_NAMES] + [getattr(form, 'instance', None)]:
        url = record_url(record)
        if url:
            return url + ('#%s' % context['back_tab'] if context.get('back_tab') else '')
    # A new record has no page yet: back to the list it belongs to (the open tab).
    tab = current_tab(context)
    return tab.url if tab else ''


@register.simple_tag(takes_context=True)
def form_back_link(context):
    """
    The header's way back on a form page, as ``(url, label)``: where Cancel goes (``form_back``), named by the view's
    ``back_label``, else the record it is the page of, else the open tab, else a list in the tab's row of views (Keys
    under Access). The tab comes first, so a tab's first list is still called by the tab's name. None when it can't be
    named.
    """
    url = form_back(context)
    if not url:
        return None
    label = context.get('back_label')
    if not label:
        form = context.get('form')
        records = [context.get(name) for name in RECORD_NAMES] + [getattr(form, 'instance', None)]
        page = url.removesuffix('#%s' % context.get('back_tab'))
        label = next((str(r) for r in records if r is not None and record_url(r) == page), None)
    if not label:
        tab = current_tab(context)
        label = tab.label if tab and tab.url == url else None
    if not label:
        label = next((view.label for view in shell_row(context, 'views') if view.url == url), None)
    return (url, label) if label else None


def shell_row(context, name):
    """One row of the layout's ``shell`` (``tabs`` or ``views``), or nothing on a page drawn without it."""
    shell = context.get('shell')
    try:
        return shell[name] if shell else []
    except (KeyError, TypeError):
        return []


def current_tab(context):
    """The tab of the area's tab row that the page is on (from the layout's ``shell``), or None."""
    return next((t for t in shell_row(context, 'tabs') if t.active), None)


class PageButtonsNode(template.Node):
    """See ``page_buttons``."""
    child_nodelists = ('nodelist',)

    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        shell = context.get('shell')
        if shell is None:  # drawn without a request
            shell = context.dicts[0]['shell'] = {}
        shell['page_buttons'] = mark_safe(self.nodelist.render(context).strip())
        return ''


@register.tag
def page_buttons(parser, token):
    """
    ``{% page_buttons %}...{% endpage_buttons %}``: keep what is inside as ``shell.page_buttons`` instead of drawing it.
    A page's buttons go in the tab row on a page a tab opens and in its header on any other, and a block can stand in one
    place only. Only ``base_admin.html`` uses it.
    """
    nodelist = parser.parse(('endpage_buttons',))
    parser.delete_first_token()
    return PageButtonsNode(nodelist)


@register.inclusion_tag('partials/_back_to_tab.html', takes_context=True)
def back_to_tab(context):
    """ ``{% back_to_tab %}``: "← Members" above a record's title, back to the list it sits under. """
    return {'tab': current_tab(context)}
