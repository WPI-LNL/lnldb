"""
Cents, the Workday text helpers, the finance settings row, cached table
reads, and the fiscal year.
"""
import datetime
import hashlib
import re
import time
from decimal import ROUND_HALF_UP, Decimal

import reversion
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import DatabaseError, models
from django.db.models import Q, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.utils import timezone
from django.utils.formats import date_format

from data.dates import day_end, midnight


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------

#: Every monetary figure in this app is cents, and nothing else.
CENTS = Decimal('0.01')
ZERO = Decimal('0.00')


def money(value):
    """
    A Decimal rounded to whole cents, half away from zero.

    Everything here is stored as ``DecimalField(decimal_places=2)``, so it is
    tempting to assume what comes back is already cents. It is not: SQLite
    quantizes a plain column read but *not* an aggregate, so ``Sum('amount')``
    returns fifteen significant digits and the trailing float noise with them:
    ``Decimal('-1234.56000000000')`` for a column that only ever held
    ``-1234.56``. Subtracting two of those yields ``Decimal('0E-11')``, which
    is zero, prints as ``0E-11``, and reads to a Treasurer as a bug.

    So every total crosses back into cents here, at the point it leaves the
    database. Doing it in the display layer instead would leave the raw value
    in JSON payloads, form initial data and error messages, which is exactly
    where it was showing up.

    ``None`` and unparseable values become ``$0.00``: a total with nothing in
    it is zero, and callers were already spelling that ``or Decimal('0.00')``.
    """
    if value is None or value == '':
        return ZERO
    if not isinstance(value, Decimal):
        try:
            value = Decimal(str(value))
        except (ArithmeticError, TypeError, ValueError):
            return ZERO
    if not value.is_finite():
        return ZERO
    return value.quantize(CENTS, rounding=ROUND_HALF_UP)


def date_words(value):
    """ A date as finance writes it in pages and messages: ``Sep 4, 2025``. """
    return date_format(value, 'M j, Y')


def dollars(value):
    """
    A figure as every finance page and message writes it: ``$1,234.56``,
    ``($1,234.56)`` below zero, and ``$0`` for nothing, so a zero is never
    mistaken for a figure not worked out. ``None`` is a figure not known yet,
    written ``?``.
    """
    if value is None or value == '':
        return '?'
    amount = money(value)
    if not amount:
        return '$0'
    body = '{:,.2f}'.format(abs(amount))
    return ('($%s)' if amount < 0 else '$%s') % body


def summed_money(column):
    """
    ``Sum(column)`` in whole cents, and ``$0.00`` over no rows, for the SQL side.

    The same float noise :func:`money` strips from a total read into Python
    breaks a total *compared in SQL*: SQLite adds -4400.40 and -2200.32 to
    -6600.719999999999, which is not the -6600.72 the bank line holds, so a
    split that balanced on the page never left the queue. Rounded here, the
    database compares cents with cents. MySQL's DECIMAL sums exactly already.
    """
    return Coalesce(Round(Sum(column), 2), Value(ZERO),
                    output_field=models.DecimalField(max_digits=12, decimal_places=2))


def annotated_or(row, name, ask):
    """
    The figure a queryset annotated ``row`` with as ``name``, else ``ask()``.
    A list annotates every row at once, because an aggregate can't be
    prefetched; a row loaded on its own asks for its figure when it is read.
    """
    value = getattr(row, name, None)
    return ask() if value is None else value


def clamped_percent(part, whole):
    """ ``part`` as a whole percentage of ``whole``, held to 0-100 for a bar, and 0 when ``whole`` is nothing. """
    if not whole:
        return 0
    return max(0, min(100, int(round(part / whole * 100))))


# ---------------------------------------------------------------------------
# Fiscal year helpers
#
# WPI's fiscal year runs July 1 -> June 30. FY26 == 2025-07-01 .. 2026-06-30,
# i.e. the fiscal year is named for the calendar year it *ends* in. Which month
# it starts in is a FinanceSettings field, not a constant; see below.
# ---------------------------------------------------------------------------

# The account codes that say which side of the partition a line starts on are
# rows in the PartitionCode table, editable from the admin, because Workday can
# change both the codes and the worktag they live in. Migration 0002 seeds 226-AG
# and 315-AG from its own list. DEFAULT_PARTITION_WORKTAG is where to look for the
# code while the table is empty.
#
# A code is a starting position, not a lock: see PartitionCode. A 315-AG line
# filed as Event Production needs a written reason; any other crossing only
# shows a warning. Lines carrying neither code start on Event Production.
DEFAULT_PARTITION_WORKTAG = 'student_organization'

# Joins Journal Line Memo and Header Memo into WorkdayTransaction.memo, and
# splits them back apart for rows imported before the two were kept separately.
MEMO_SEPARATOR = ' — '


# The worktags that take part in a bank line's identity, alongside the date,
# amount, payee, memo and Operational Transaction. Deliberately a fixed list
# rather than "every worktag": if Workday adds a column to the export, existing
# lines must keep the fingerprints they already have, or a re-import would look
# like a file full of new transactions.
#
# journal_line_memo is excluded because it is already inside `memo`; counting it
# twice would give rows imported before it was stored separately a different
# fingerprint from identical rows imported after.
FINGERPRINT_WORKTAGS = (
    'journal', 'fund', 'cost_center', 'ledger_account', 'spend_category',
    'revenue_category', 'activity', 'student_organization', 'program',
)


def normalize_term(text):
    """
    Squash a name down to what is worth comparing: lower-case letters and
    digits, nothing else.

    LNL's category names carry punctuation and spacing that nobody reproduces
    when typing them into a Workday memo: "Equipment - Non Capital" is
    written "equipment non capital", "Equipment-NonCapital" and
    "equipment_noncapital" by three different people in the same week. All four
    mean the row, so all four have to reach it.
    """
    return re.sub(r'[^a-z0-9]+', '', (text or '').lower())


def worktag_value(worktags, key, default=''):
    """ Case/format tolerant lookup into a ``worktags_json`` dict. """
    if not worktags:
        return default
    if key in worktags:
        return worktags[key] or default
    target = key.replace('_', ' ').replace('-', ' ').lower()
    for stored, value in worktags.items():
        if stored.replace('_', ' ').replace('-', ' ').lower() == target:
            return value or default
    return default


def identity_text(value):
    """
    Normalize one identity component: blank-insensitive, case-insensitive.

    Public because the importer compares the same fields the same way when
    looking for near-duplicates; see
    :func:`finance.importers._near_duplicate_key`. Two normalizations that
    disagreed would let a line be "the same" to one and "different" to the
    other, which is precisely the disagreement that double-counts a charge.
    """
    if value is None:
        return ''
    return re.sub(r'\s+', ' ', str(value)).strip().lower()


def workday_fingerprint(accounting_date, net_amount, operational_transaction,
                        supplier, employee, memo, worktags):
    """
    A content hash of everything Workday tells us about one journal line.

    Operational Transaction is *not* unique in a real export (a single
    supplier invoice routinely covers a dozen lines) so it cannot be the
    duplicate guard on its own. Two lines are the same line only if every
    exported field agrees, and even then they may be two separate
    charges (two identical Spotify subscriptions in one month). The importer
    resolves that ambiguity with :attr:`WorkdayTransaction.fingerprint_ordinal`;
    this function's only job is to say what "the same line" means.

    Kept as a free function rather than a method because a data migration
    works on historical models, which carry no custom methods. Any migration
    that has to recompute fingerprints must import this one implementation:
    two copies that drifted would silently split a row's history in half.
    """
    parts = [
        accounting_date.isoformat() if hasattr(accounting_date, 'isoformat') else accounting_date,
        # Quantized so '19.99' and '19.990' cannot disagree.
        str(Decimal(net_amount or 0).quantize(Decimal('0.01'))),
        operational_transaction, supplier, employee, memo,
    ]
    parts.extend(worktag_value(worktags, key) for key in FINGERPRINT_WORKTAGS)
    # Unit separator: a control character no Workday field can contain, so
    # ('ab', 'c') and ('a', 'bc') cannot collide.
    joined = '\x1f'.join(identity_text(part) for part in parts)
    return hashlib.sha256(joined.encode('utf-8')).hexdigest()


def org_code_matches(value, code):
    """
    True when a Workday worktag value denotes ``code``.

    The value arrives either bare ("315-AG") or with a trailing description
    ("226-AG Lens & Light Club"), so a prefix match is needed, but a plain
    ``startswith`` would also match a hypothetical "315-AGX", hence the
    separator check.
    """
    value = (value or '').strip().upper()
    if not value:
        return False
    target = (code or '').strip().upper()
    if not target:
        return False
    if value == target:
        return True
    return any(value.startswith(target + sep) for sep in (' ', ':', '-', '\t'))


MONTH_CHOICES = tuple(
    (n, datetime.date(2000, n, 1).strftime('%B')) for n in range(1, 13))


@reversion.register()
class FinanceSettings(models.Model):
    """
    The handful of finance settings that are institutional policy rather than
    program logic. One row, edited from the admin, so a new fiscal year or a
    Workday renumber needs no deploy.
    """
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        choices=MONTH_CHOICES, default=7, verbose_name="Fiscal year starts in",
        help_text="WPI's runs July–June, so FY26 is Jul 2025 – Jun 2026 and is named for the year it ends in. "
                  "Changing this moves every transaction ever recorded into different fiscal years, so change it "
                  "only if WPI moves its year.")
    fiscal_years_back = models.PositiveSmallIntegerField(
        default=6, verbose_name="Past years in the picker",
        help_text="How many previous fiscal years the filter bar offers.")
    fiscal_years_forward = models.PositiveSmallIntegerField(
        default=1, verbose_name="Future years in the picker",
        help_text="How many upcoming fiscal years to offer, for encumbrances and awards "
                  "booked ahead of time.")
    digest_client_days = models.PositiveSmallIntegerField(
        default=14, verbose_name="Billing digest: waiting on client after (days)",
        help_text="The weekly billing digest lists a bill the client has not answered this many days "
                  "after it was last sent, by email or otherwise, so you can send it again.")
    digest_approval_days = models.PositiveSmallIntegerField(
        default=21, verbose_name="Billing digest: waiting on approval after (days)",
        help_text="The weekly billing digest lists an ISD still waiting for the client to approve it "
                  "this many days after it was created in Workday.")
    encumbrance_close_percent = models.PositiveSmallIntegerField(
        default=25, validators=[MaxValueValidator(100)], verbose_name="Warn about encumbrances within (%)",
        help_text="A Workday line in the queue warns about an open encumbrance whose amount is this close to its own. "
                  "Raise it to be warned about more of them, and lower it for fewer. It changes only the warning.")
    encumbrance_stretch_percent = models.PositiveSmallIntegerField(
        default=10, validators=[MaxValueValidator(100)], verbose_name="Stretch an encumbrance by up to (%)",
        help_text="How much more than its encumbrance a charge may be, as a percent of the charge, and still be covered "
                  "and close it. Past that, the rest of the line stays in the queue. Encumbrances within it are also "
                  "suggested first. Matches already made stay as they are.")

    class Meta:
        verbose_name = "finance configuration"
        verbose_name_plural = "finance configuration"

    def __str__(self):
        return "Finance configuration"

    def save(self, *args, **kwargs):
        """ Force this onto row 1, whatever the caller thought it was doing. """
        # One row, always. A second would make "the configuration" ambiguous.
        self.pk = 1
        # ...so objects.create() on an already-configured site is an edit of
        # that row, not an insert that collides with it.
        kwargs.pop('force_insert', None)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """ Refuse: half the app reads these values on every request. """
        raise ValidationError(
            "The finance configuration cannot be deleted. Edit the values instead.")

    @classmethod
    def load(cls):
        """ The configuration row, created with defaults if it is missing. """
        return cls.objects.get_or_create(pk=1)[0]


# ---------------------------------------------------------------------------
# Cached table reads
#
# A handful of settings and vocabularies are consulted on paths hot enough that
# a query each time would be silly: fiscal_year_for() runs on every row of
# every page. They are read once, kept here, and dropped by a post_save or
# post_delete signal (see finance/apps.py) the moment the admin changes one.
# ---------------------------------------------------------------------------

_CACHE = {}

#: How long, in seconds, a worker trusts its copy of a table. Saving a row
#: clears the copy in the worker that saved it at once; each other worker runs
#: its own copy of this module and hears nothing, so this is how long an admin
#: edit can take to reach all of them.
CACHE_SECONDS = 60


def reset_finance_cache(*keys):
    """ Forget cached table reads. No arguments clears everything. """
    for key in (keys or list(_CACHE)):
        _CACHE.pop(key, None)


def _cached(key, build, default):
    """
    ``build()`` once, remembered under ``key``.

    A missing table is not an error: this module is imported before its own
    migrations have run, and ``manage.py migrate`` on an empty database would
    otherwise fail on the first fiscal-year calculation.
    """
    held = _CACHE.get(key)
    now = time.monotonic()
    if held is None or now - held[0] >= CACHE_SECONDS:
        try:
            held = (now, build())
        except DatabaseError:
            return default
        _CACHE[key] = held
    return held[1]


def finance_settings():
    """ The live :class:`FinanceSettings` row, or the defaults if there is none. """
    # The fallback is built only when it is needed. Built as the argument to
    # _cached, it would be a model instance made and thrown away on every call,
    # and fiscal_year_for() calls this for every row of every page.
    config = _cached('config', FinanceSettings.load, None)
    return config if config is not None else FinanceSettings(pk=1)


def fiscal_year_start_month():
    """
    The month a fiscal year begins, 1-12.

    Configurable rather than fixed at July: WPI has moved it before, and
    every date-to-year calculation in the app funnels through here.
    """
    return finance_settings().fiscal_year_start_month


def fiscal_year_for(date):
    """ Return the integer fiscal year containing ``date`` (FY26 -> 2026). """
    if date is None:
        return None
    return date.year + 1 if date.month >= fiscal_year_start_month() else date.year


def fiscal_year_bounds(fiscal_year):
    """ Return ``(first_day, last_day)`` inclusive for the given fiscal year. """
    first_month = fiscal_year_start_month()
    start = datetime.date(fiscal_year - 1, first_month, 1)
    if first_month == 1:
        end = datetime.date(fiscal_year - 1, 12, 31)
    else:
        end = datetime.date(fiscal_year, first_month, 1) - datetime.timedelta(days=1)
    return start, end


def local_day(value):
    """ The local date of a datetime, or a date as it is. """
    if isinstance(value, datetime.datetime):
        return timezone.localdate(value) if timezone.is_aware(value) else value.date()
    return value


def started_between(first=None, last=None, field='datetime_start'):
    """
    The filter for what started from local day ``first`` to ``last`` inclusive.
    Either may be ``None`` for no limit on that side.

    Compares the stored moment with the moments those days begin and end,
    rather than using a ``__date`` lookup. That lookup makes the database
    convert every row's time zone, and MySQL can only do so with its time-zone
    tables loaded. Without them it matches nothing and raises no error.
    """
    limits = Q()
    if first is not None:
        limits &= Q(**{'%s__gte' % field: midnight(first)})
    if last is not None:
        limits &= Q(**{'%s__lt' % field: day_end(last)})
    return limits


def refund_window(fiscal_year):
    """
    ``(first_day, last_day)`` of the purchases a refund dated in
    ``fiscal_year`` can give money back for: that year and the one before,
    since the credit for a June purchase often lands in July.
    """
    return fiscal_year_bounds(fiscal_year - 1)[0], fiscal_year_bounds(fiscal_year)[1]


def current_fiscal_year():
    """ The fiscal year we are in today, in local time. """
    return fiscal_year_for(timezone.localdate())


def books_start_date():
    """
    The first day fund balances are counted from, or ``None`` with no lines yet.

    Always the start of the fiscal year of the earliest imported line, and
    never set by hand: every line imported is in the books and is settled, so
    an install that imported FY26 onwards has books from July 2025, and
    importing an older export moves them back to meet it.
    """
    from finance.models.workday import WorkdayTransaction  # that module imports this one
    earliest = WorkdayTransaction.objects.order_by('accounting_date').values_list(
        'accounting_date', flat=True).first()
    if earliest is None:
        return None
    return fiscal_year_bounds(fiscal_year_for(earliest))[0]


def fiscal_year_choices(back=None, forward=None, also=()):
    """
    Descending list of ``(fy, "FY26 (Jul 2025 - Jun 2026)")`` tuples for
    filters. ``also`` is years to list besides the usual ones.
    """
    config = finance_settings()
    back = config.fiscal_years_back if back is None else back
    forward = config.fiscal_years_forward if forward is None else forward
    now = current_fiscal_year()
    out = []
    for fy in sorted({*range(now - back, now + forward + 1), *also}, reverse=True):
        start, end = fiscal_year_bounds(fy)
        out.append((fy, "FY%s (%s %s – %s %s)" % (
            str(fy)[-2:], start.strftime('%b'), start.year, end.strftime('%b'), end.year)))
    return out
