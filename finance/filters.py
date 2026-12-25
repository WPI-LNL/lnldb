"""
Shared plumbing for the persistent top bar (fiscal year + Event | Projection).

Every downstream view reads its filter state through :func:`get_filter_state`,
so the two controls behave identically on every finance page and survive
navigation via querystring.

:func:`back_to` is here too: where a finance page goes after a save.
"""
from django.db.models import Q

from finance.models import current_fiscal_year, fiscal_year_bounds, fiscal_year_choices, partition_codes
from helpers.util import own_page

PARTITION_ALL = 'all'
PARTITION_EVENT = 'event'
PARTITION_PROJECTION = 'projection'
VALID_PARTITIONS = (PARTITION_ALL, PARTITION_EVENT, PARTITION_PROJECTION)

# Explicit sentinel for "no fiscal-year filter". Needed because an absent
# parameter means "fall back to the session", not "show every year".
ALL_YEARS = 'all'


class FilterState:
    """ The resolved state of the global filter bar for one request. """

    def __init__(self, fiscal_year, partition):
        """ Normalize a partition we do not recognize down to "all". """
        self.fiscal_year = fiscal_year
        self.partition = partition if partition in VALID_PARTITIONS else PARTITION_ALL

    @property
    def projection_flag(self):
        """ ``True`` = projection only, ``False`` = event only, ``None`` = both. """
        if self.partition == PARTITION_PROJECTION:
            return True
        if self.partition == PARTITION_EVENT:
            return False
        return None

    @property
    def bounds(self):
        """ The ``(start, end)`` dates of the selected year, or ``(None, None)``. """
        return fiscal_year_bounds(self.fiscal_year) if self.fiscal_year else (None, None)

    # Both filters are always written out in full, including when they hold
    # their default value. Omitting a default made "reset to All" look
    # identical to "expressed no opinion", so the remembered session value won
    # and the All / All-years buttons could never be selected.
    @property
    def querystring(self):
        """ Re-emit the current filter so links preserve it. """
        return 'fy=%s&partition=%s' % (self.fiscal_year or ALL_YEARS,
                                       self.partition or PARTITION_ALL)

    #: The only things ``url_with`` can override. Named so that passing
    #: anything else is caught rather than ignored.
    OVERRIDABLE = ('fiscal_year', 'partition')

    def url_with(self, **overrides):
        """
        Build a querystring with some filter values replaced.

        Unknown names raise rather than being dropped. Every caller is a
        template tag, where a quietly ignored keyword produces a link that
        looks right, goes somewhere, and changes nothing: the hardest kind of
        bug to notice, because the page it lands on is a real page.
        """
        unknown = set(overrides) - set(self.OVERRIDABLE)
        if unknown:
            raise TypeError(
                "url_with() got unexpected filter name(s): %s. Valid names are %s."
                % (", ".join(sorted(unknown)), ", ".join(self.OVERRIDABLE)))
        fy = overrides.get('fiscal_year', self.fiscal_year)
        partition = overrides.get('partition', self.partition)
        return '?fy=%s&partition=%s' % (fy or ALL_YEARS, partition or PARTITION_ALL)

    def apply(self, queryset, date_field='effective_date'):
        """ Narrow a ParsedTransaction queryset to the current filter. """
        if self.fiscal_year:
            start, end = self.bounds
            queryset = queryset.filter(**{'%s__range' % date_field: (start, end)})
        flag = self.projection_flag
        if flag is not None:
            queryset = queryset.filter(is_projection=flag)
        return queryset

    def apply_to_workday(self, queryset):
        """
        Narrow a WorkdayTransaction queryset.

        A bank line has no side of its own: only the account it came out of,
        which is what the queue is asking about, since nothing there has been
        filed yet. The codes and the worktag they live in come from the
        :class:`finance.models.PartitionCode` table.
        """
        if self.fiscal_year:
            start, end = self.bounds
            queryset = queryset.filter(accounting_date__range=(start, end))

        flag = self.projection_flag
        if flag is None:
            return queryset

        matches = Q(pk__in=[])
        for entry in partition_codes():
            if entry['is_projection']:
                matches |= Q(**{'worktags_json__%s__istartswith' % entry['worktag']:
                                entry['code']})
        # "Event Production" deliberately means "not Projection" rather than
        # "carries the 226-AG code": a line with a blank or unfamiliar org code
        # would otherwise appear in neither view and go quietly unreconciled.
        #
        # Excluded by primary key rather than by negating the lookup, because a
        # JSON key lookup that finds no key is NULL rather than False, and
        # exclude() drops those rows too, which would hide exactly the
        # untagged lines this branch exists to keep.
        if flag:
            return queryset.filter(matches)
        return queryset.exclude(pk__in=queryset.model.objects.filter(matches).values('pk'))


def plausible_year(year):
    """
    Whether ``year`` could be a fiscal year. Anything else is a slip in the
    address, and one too large for a date would otherwise be a server error.
    """
    return 1900 <= year <= 2999


def back_to(request, default):
    """ Where to go after a save: the page that asked, if it is one of ours. """
    return own_page(request, request.POST.get('next') or request.GET.get('next'), default)


def _remember(request, key, value):
    """
    Keep a choice in the session, only when it has changed. Every finance link
    carries both choices, so setting them each time saved the session, a write
    to the database, on every page.
    """
    if request.session.get(key) != value:
        request.session[key] = value


def get_filter_state(request):
    """
    Resolve the filter bar from the querystring, remembering the last choice in
    the session so the partition survives a jump between pages.
    """
    raw_fy = (request.GET.get('fy') or '').strip()
    if raw_fy == ALL_YEARS:
        fiscal_year = None
        _remember(request, 'finance_fy', ALL_YEARS)
    # Four digits at most: Python refuses to read a number thousands of digits long.
    elif len(raw_fy) <= 4 and raw_fy.isdecimal() and plausible_year(int(raw_fy)):
        fiscal_year = int(raw_fy)
        _remember(request, 'finance_fy', fiscal_year)
    else:
        remembered = request.session.get('finance_fy')
        if remembered == ALL_YEARS:
            fiscal_year = None
        elif isinstance(remembered, int) and plausible_year(remembered):
            fiscal_year = remembered
        else:
            fiscal_year = current_fiscal_year()

    partition = request.GET.get('partition')
    if partition in VALID_PARTITIONS:
        _remember(request, 'finance_partition', partition)
    else:
        partition = request.session.get('finance_partition', PARTITION_ALL)

    return FilterState(fiscal_year, partition)


def filter_context(request):
    """ Context every finance page needs for the top bar. """
    state = get_filter_state(request)
    return {
        'filter_state': state,
        'fiscal_year_options': fiscal_year_choices(),
        'current_fiscal_year': current_fiscal_year(),
        'partition_options': (
            (PARTITION_ALL, 'All'),
            (PARTITION_EVENT, 'Event Production'),
            (PARTITION_PROJECTION, 'Projection'),
        ),
    }
