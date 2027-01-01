"""
Template filters and tags shared by the finance pages.

Two rules hold across everything in here. First, a filter is handed
whatever the template happens to have (``None``, an empty string, a value
straight off a form) so every one of them coerces defensively and returns
something printable rather than raising: a page that renders a dash is much
better than a page that 500s over one bad cell. Second, anything that emits
markup goes through ``format_html`` unless every substituted value is a
number this module produced itself.
"""
import os
import re
from decimal import Decimal, InvalidOperation

from django import template
from django.conf import settings
from django.contrib.humanize.templatetags.humanize import intcomma
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.template.base import Node, TextNode, render_value_in_context
from django.template.defaultfilters import date as date_filter
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.text import get_text_list

from data.templatetags.lnldb_tags import or_dash
from finance.models import clamped_percent, dollars, fiscal_year_bounds, partition_codes

register = template.Library()


@register.simple_tag
def guarded_accounts():
    """ The Projection accounts whose money needs a reason to count as Event Production, as "315-AG". """
    return get_text_list([code['code'] for code in partition_codes()
                          if code['is_projection'] and code['crossing_requires_reason']], 'or')


@register.simple_tag
def asset(path):
    """
    A static URL with a cache-buster that actually changes when the file does.

    Without one, a browser that has already fetched queue.js keeps using its
    copy, and the symptom is a button that silently does nothing.

    In development the stamp is the file's modification time. In production
    the name itself changes with the file (``data.storage.HashedStaticStorage``),
    so it needs no stamp; until ``collectstatic`` has given it one, the release
    SHA stands in, and no filesystem call is made per request.
    """
    url = staticfiles_storage.url(path)
    if not url.endswith('/' + path):
        return url
    stamp = _asset_stamp(path)
    return '%s?v=%s' % (url, stamp) if stamp else url


def _asset_stamp(path):
    """
    The cache-busting stamp for one static file.

    Returns an empty string when there is nothing useful to stamp with, in
    which case :func:`asset` emits a bare URL. A missing file is not an error
    here: ``collectstatic`` may not have run yet, and refusing to render the
    page over it would help nobody.
    """
    if not settings.DEBUG:
        return getattr(settings, 'GIT_RELEASE', '') or ''
    try:
        found = finders.find(path)
        return str(int(os.path.getmtime(found))) if found else ''
    except OSError:
        return ''


#: A line break in a template, with the spaces round it.
LINE_BREAK = re.compile(r'[ \t]*\n\s*')


class Lean(Node):
    """ What ``{% lean %}`` wraps, drawn as it is. The work was done when the template was read. """

    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        return self.nodelist.render(context)


@register.tag
def lean(parser, token):
    """
    ``{% lean %}...{% endlean %}``: the rows of a long table, sent without the
    template's indentation.

    A row is written a cell a line and indented seven deep, so three fifths of
    a long list was spaces: the Events tab with every year came to 6.4 MB.
    Each line break in the template's own text, with the spaces round it,
    becomes one line break. A browser reads any run of spaces and line breaks
    as one space, so the page is the same. It is done once, when the template
    is read, and costs a request nothing. What a variable prints is not
    touched, nor what an included template draws.

    Not for a ``<pre>``, a ``<textarea>`` or a ``<script>`` written out in the
    template, where line breaks and spaces count, nor round an attribute's
    value that runs over a line.
    """
    nodelist = parser.parse(('endlean',))
    parser.delete_first_token()
    for node in nodelist.get_nodes_by_type(TextNode):
        node.s = LINE_BREAK.sub('\n', node.s)
    return Lean(nodelist)


@register.filter
def money(value, show_sign=False):
    """
    Accounting-style currency, as :func:`finance.models.dollars` writes it.
    Negatives render in parentheses, which is what the Treasurer expects to
    see next to a Workday export; zero is ``$0``, and ``None`` (not known
    yet) is ``?``. Plain text, so it is safe inside an attribute or an email.

    A figure that does not apply to its row is not a value at all, so the
    template writes the gray dash for it (``.lnl-na``).
    """
    if value is None or value == '':
        return '?'
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    if show_sign and amount > 0:
        return '+' + dollars(amount)
    return dollars(amount)


def _unknown(why):
    """ The ``?`` of a figure not known yet, which says why on hover. """
    return format_html('<span class="fin-unknown" title="{}">?</span>', why)


@register.filter
def figure(value):
    """
    :func:`money` for a cell of a table: the ``?`` of a figure not known yet
    is marked up, so it stands out and says why on hover.
    """
    if value is None or value == '':
        return _unknown('Not known yet')
    return money(value)


@register.simple_tag(takes_context=True)
def report_cell(context, value, column):
    """
    One cell of a report's table, drawn by the kind of its column. A figure not
    known yet is ``?`` and one that does not apply to its row a gray dash. In
    Python rather than a template of its own because a report draws hundreds.
    """
    if getattr(value, 'is_unknown', False):
        return figure(None)
    if value is None or value == '':
        return mark_safe('<span class="lnl-na" title="Does not apply here">—</span>')
    if column.kind == 'money':
        return money(value, column.signed)
    if column.kind == 'date':
        return date_filter(value, 'M j, Y')
    text = render_value_in_context(intcomma(value) if column.kind == 'number' else value, context)
    if column.kind == 'percent':
        return format_html('{}%', text)
    return format_html('+{}', text) if column.signed and value > 0 else text


@register.filter
def invoice_money(value):
    """
    Currency as an invoice to a client writes it: $1,234.50, or -$50.00 for a
    credit or discount, as the 2025 invoice writes an event's discounts. The
    parentheses of :func:`money` are for the Treasurer, not the client.
    """
    if value is None or value == '':
        return ''
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    return '%s$%s' % ('-' if amount < 0 else '', intcomma('%.2f' % abs(amount)))


@register.filter
def money_class(value):
    """ CSS class matching the sign, for consistent red/green across pages. """
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return ''
    if amount > 0:
        return 'text-success'
    if amount < 0:
        return 'text-danger'
    return 'text-body-secondary'


@register.filter
def abs_value(value):
    """
    Magnitude without the sign, for rows that show direction some other way.

    Non-numeric input is passed straight back so the template still shows
    whatever it had.
    """
    try:
        return abs(Decimal(value))
    except (InvalidOperation, TypeError, ValueError):
        return value


@register.filter
def negate(value):
    """
    The figure with its sign turned over, for an amount kept as a positive
    figure of money going out (spent, encumbered) that a column adding up
    to a balance shows in parentheses. ``None`` stays ``None``.
    """
    try:
        return -Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value


@register.filter
def percent_of(part, whole):
    """ Clamped 0-100 integer percentage, safe when the denominator is zero. """
    try:
        part, whole = Decimal(part), Decimal(whole)
    except (InvalidOperation, TypeError, ValueError):
        return 0
    return clamped_percent(part, whole)


def _count(number, one, many):
    return '%s %s' % (number, one if number == 1 else many)


@register.simple_tag
def year_dates(fiscal_year):
    """ The days a page's year covers, for the line under the tabs. A year still running stops today and says so. """
    if not fiscal_year:
        return 'All years'
    first, last = fiscal_year_bounds(fiscal_year)
    today = timezone.localdate()
    running = first <= today <= last
    return '%s \u2013 %s%s' % (date_filter(first, 'M j, Y'), date_filter(today if running else last, 'M j, Y'),
                              ' (so far)' if running else '')


@register.simple_tag
def approved(item):
    """
    What SGA approved, for one line or for a whole request, budget or group
    of lines: saying plainly which of two different things a missing figure
    is. A line with no approved amount is still with SGA: ``?`` and *Pending
    SGA Approval*. A line approved at $0 is one SGA denied: ``$0`` and
    *Denied*. A total adds up the lines SGA has decided and says how many are
    still pending; it is ``?`` only when every line is.
    """
    pending = mark_safe('<span class="lnl-tag lnl-tag-warn">Pending SGA Approval</span>')
    if hasattr(item, 'line_count'):
        if not item.approved_known:
            return format_html('{} {}', _unknown("Every line is pending SGA approval"), pending)
        if item.waiting_count:
            return format_html('{}<div class="fin-approval-note">{} pending SGA approval</div>',
                               money(item.total_awarded),
                               _count(item.waiting_count, 'line', 'lines'))
        return money(item.total_awarded)
    value = getattr(item, 'amount_awarded', None)
    if value is None:
        return format_html('{} {}', _unknown("SGA hasn't approved an amount for this line yet"), pending)
    if not Decimal(value):
        return format_html('$0 <span class="lnl-tag" title="{}">Denied</span>',
                           "SGA denied this line")
    return money(value)


@register.simple_tag
def requested(item):
    """
    What LNL asked SGA for, for one line or a total, as :func:`approved` says
    what SGA gave. A line with nothing entered is ``?``; a total counts the
    lines that have no requested amount, and is ``?`` only when none has one.
    """
    if hasattr(item, 'line_count'):
        if not item.requested_known:
            return _unknown("No line says what was requested")
        if item.requested_missing_count:
            return format_html('{}<div class="fin-approval-note">{} without one</div>',
                               money(item.total_requested),
                               _count(item.requested_missing_count, 'line', 'lines'))
        return money(item.total_requested)
    value = getattr(item, 'amount_requested', None)
    if value is None:
        return _unknown("What was requested isn't entered")
    return money(value)


@register.simple_tag
def burndown_bar(spent, awarded):
    """
    Spent and left, in the colors of the dashboard's money out and money in,
    with an overspend rendered as a full darker red bar plus an explicit overage
    figure: a bar that silently clamps at 100% would hide the one case the
    Treasurer most needs to see. Nothing approved and nothing spent, as on a
    line SGA denied, has nothing to show, so no bar.
    """
    try:
        spent, awarded = Decimal(spent), Decimal(awarded)
    except (InvalidOperation, TypeError, ValueError):
        return ''

    if awarded <= 0:
        if spent <= 0:
            return ''
        return mark_safe('<div class="progress fin-burndown"><div class="progress-bar '
                         'is-over" style="width:100%"></div></div>')

    if spent > awarded:
        over = spent - awarded
        return format_html(
            '<div class="progress fin-burndown" title="Overspent by {}">'
            '<div class="progress-bar is-over" style="width:100%">'
            'Over by {}</div></div>', dollars(over), dollars(over))

    spent_pct = percent_of(spent, awarded)
    return format_html(
        '<div class="progress fin-burndown" title="{} of {} spent">'
        '<div class="progress-bar is-spent" style="width:{}%"></div>'
        '<div class="progress-bar is-left" style="width:{}%"></div></div>',
        dollars(spent), dollars(awarded), spent_pct, 100 - spent_pct)


@register.simple_tag(takes_context=True)
def filter_url(context, **overrides):
    """
    The filter bar's querystring (``?fy=...&partition=...``) with some values
    swapped. Only those two survive: see
    :meth:`finance.filters.FilterState.url_with`.
    """
    state = context.get('filter_state')
    if state is None:
        return '?'
    return state.url_with(**overrides)


def _sorted_by(context):
    """
    The column the page is sorted on and which way. The view's own reading
    when the page has one (see ``finance.views.ledger.ledger_sort``), which
    turns an address it can't sort by into the date, so the arrow and the
    next click describe the rows on screen and not what the address asked for.
    A report sorted on nothing says so with an empty ``sort``
    (``finance.reports.Report.sorted_by``), and then no column has the arrow.
    """
    request = context['request']
    if 'sort' in context:
        return context['sort'], context.get('dir') or 'desc'
    return request.GET.get('sort', 'date'), request.GET.get('dir', 'desc')


@register.simple_tag(takes_context=True)
def sort_url(context, column):
    """
    The link on a column header of the ledger or a report: the other way round if the column is
    already sorted, otherwise the way that column's first click goes (the
    view's ``sort_starts``; descending if it gave none).
    """
    request = context['request']
    params = request.GET.copy()
    current, direction = _sorted_by(context)
    params['sort'] = column
    if current == column:
        params['dir'] = 'asc' if direction == 'desc' else 'desc'
    else:
        params['dir'] = (context.get('sort_starts') or {}).get(column, 'desc')
    params.pop('page', None)
    return '?' + params.urlencode()


@register.simple_tag(takes_context=True)
def sort_indicator(context, column):
    """ The up/down arrow on whichever column the ledger or a report is sorted on. """
    current, direction = _sorted_by(context)
    if current != column:
        return ''
    arrow = '&#9650;' if direction == 'asc' else '&#9660;'
    return mark_safe('<span class="fin-sort-arrow">%s</span>' % arrow)


#: The site's tag (lnl-theme.css), and its tones.
BADGE_PLAIN = 'lnl-tag'
BADGE_OK = 'lnl-tag lnl-tag-ok'
BADGE_WARN = 'lnl-tag lnl-tag-warn'
BADGE_INFO = 'lnl-tag lnl-tag-info'


@register.filter
def entry_badge(entry):
    """
    Colored label for revenue / expense / refund / encumbrance.

    Encumbrances get their own color as well as their own word: money only
    encumbered should not sit in a column of settled spending looking exactly
    like it.
    """
    mapping = {'revenue': BADGE_OK, 'expense': BADGE_PLAIN, 'refund': BADGE_INFO, 'encumbrance': BADGE_WARN}
    return format_html('<span class="{}">{}</span>',
                       mapping.get(entry.entry_type, BADGE_PLAIN), entry.get_entry_type_display())


#: The site's gray dash for a blank, under the same name, so a finance template need not load both libraries.
register.filter('or_dash', or_dash)


@register.filter
def status_badge(entry):
    """ Settled / pending pill for an entry. """
    if entry.status == 'settled':
        return format_html('<span class="{}">Settled</span>', BADGE_OK)
    return format_html('<span class="{}">Pending</span>', BADGE_WARN)


@register.filter
def indent_px(level):
    """ Convert an MPTT depth into the left padding the tree rows use. """
    try:
        return int(level) * 18
    except (TypeError, ValueError):
        return 0


@register.inclusion_tag('partials/_pager.html', takes_context=True)
def pager(context, page, window=2):
    """
    The page links under a long list: first and last, the pages either side of
    this one, and a box to jump straight to any page. The app's shared pager
    (data.templatetags.lnldb_tags), so finance lists page the same way as every
    other list; kept under this name so finance templates need not load both.
    """
    from data.templatetags.lnldb_tags import pager_context
    return pager_context(context.get('request'), page, window)


@register.inclusion_tag('finance/partials/_billing_next_step.html', takes_context=True)
def billing_next_step(context, event):
    """
    The event page's *Next step* box: the stage the event's bill is at, and a
    button for what comes next. Nothing for an event with no stage: one not
    yet reviewed for billing, which is the VP's, one already closed, or one of
    a kind that is never billed.

    The stage comes from :mod:`finance.billing`, the same place the Billing
    page reads it, so the two cannot disagree. So do what an unpaid bill has
    received and still owes. Above it, for a closed event too, are the checks
    its latest bill was saved past.
    """
    from finance.billing import attach_payments, attach_unconfirmed, item_for_event
    from finance.calculators import latest_bill
    from finance.checks import overrides_for

    item = item_for_event(event)
    if item is not None:
        attach_payments([item])
        attach_unconfirmed([item])
    bill = item.bill if item is not None else latest_bill(event)
    return {'item': item, 'event': event, 'request': context.get('request'),
            'overrides': overrides_for([bill]) if bill is not None else [],
            'csrf_token': context.get('csrf_token')}
