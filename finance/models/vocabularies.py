"""
The few choices that stay in code, what sort of client an event counts as,
and the lookup tables the admin edits: spend categories, spending targets,
fund sources and Workday's funds, revenue sources, partition codes, service
colors, CSV column aliases and the suggestion rules.
"""
import re
from collections import namedtuple
from decimal import Decimal

import reversion
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Prefetch
from django.utils.text import slugify

from finance.models.basics import (
    DEFAULT_PARTITION_WORKTAG,
    _cached,
    current_fiscal_year,
    dollars,
    normalize_term,
    org_code_matches,
)


# ---------------------------------------------------------------------------
# Enumerations
#
# Only five things stay hard-coded here, and all five are code rather than
# data:
#
# * TransactionStatus is a state machine. ``settle()``, ``clean()`` and a
#   database CheckConstraint all branch on these two values, so adding a third
#   from the admin would change nothing without code to go with it.
# * ClientType is *derived* from the linked event (client_type_answer): its
#   own tick and category, its client's category, then the Workday fund. It is
#   never stored or chosen on an entry. Which group a client counts as is data:
#   the client categories and the Workday funds.
# * FundBehaviour is what the year-end close and the balance page branch on.
#   The funds themselves are rows anyone can add; how money in one behaves at
#   June 30 is one of three things SGA does, and a fourth would need code.
# * FundingKind and DrawsOn are the two ways SGA grants money line by line,
#   and which of them a fund's spending names. The forms, the SGA Funding
#   pages and line_charge_problem() branch on them, so a third would need
#   code.
#
# Everything a Treasurer might reasonably want to add or rename (spend
# categories, fund sources, revenue sources, auto-suggest rules, the partition
# codes) lives in the editable tables further down.
# ---------------------------------------------------------------------------

class TransactionStatus(models.TextChoices):
    """
    Whether an entry is money that has moved or money only encumbered.

    Pending covers encumbrances and slices of a split that is not finished
    yet; Settled means the entry is final. A bank line counts as reconciled
    only once every slice on it is Settled and they add up exactly.
    """
    PENDING = 'pending', 'Pending'
    SETTLED = 'settled', 'Settled'


class ClientType(models.TextChoices):
    """
    What sort of client an event was for, worked out by :func:`client_type_answer`
    and never typed on an entry. An outside client is a department here.
    """
    STUDENT_ORG = 'student_org', 'Student Organization'
    DEPARTMENT = 'department', 'Department'
    INTERNAL = 'internal', "LNL's own"
    UNKNOWN = 'unknown', 'Unknown'


class FundBehaviour(models.TextChoices):
    """
    What happens to money in a fund, and when it arrives.

    SGA pays clubs three ways, and they disagree about both questions:

    * **Carries forward**: LNL's own money (Legacy) and Projection's yearly
      mandatory transfer into 315-AG. Whatever is left on June 30 is next
      year's opening balance.
    * **Returns to SGA**: the annual budget. Deposited before any of it is
      spent; whatever is unspent at year end goes back, so a positive balance
      on June 30 is owed rather than owned, and an overspend has to be covered
      from money that carries.
    * **Reimbursed after spending**: funding requests. LNL spends first and
      SGA pays back what was actually spent, never the award. The balance runs
      negative between the two, and that negative is money owed *to* LNL.
    """
    CARRIES = 'carries', 'Carries forward'
    RETURNS = 'returns', 'Unspent returns to SGA at year end'
    REIMBURSED = 'reimbursed', 'Reimbursed by SGA after spending'


class FundingKind(models.TextChoices):
    """
    The two ways SGA grants money line by line, both kept as a
    :class:`FundingRequest`.

    * **A funding request**: one purpose, numbered like A.27.16, paid back
      after the spending.
    * **A budget**: the whole fiscal year, one per year, deposited at the
      start of it. Each line has a four-digit number of its own, and each line
      is Event Production or Projection on its own.

    Everything else (lines, burndowns, encumbrances, refunds, closing) is
    the same for both, which is why a budget is a kind of request rather than
    a model of its own.
    """
    REQUEST = 'request', 'Funding request'
    BUDGET = 'budget', 'Budget'


class DrawsOn(models.TextChoices):
    """
    Whose lines spending from a fund has to name: a funding request's, a
    budget's, or nobody's. See :attr:`FundSource.draws_on`. The values are
    :class:`FundingKind`'s, so a fund draws on a line when its ``draws_on`` is
    the line's request's ``kind``.
    """
    NOTHING = '', 'Nothing'
    REQUEST = 'request', 'Funding requests'
    BUDGET = 'budget', 'Budgets'


#: What one line of each kind is called, in errors and labels.
LINE_WORDS = {DrawsOn.REQUEST: 'funding request line', DrawsOn.BUDGET: 'budget line'}


def line_charge_problem(fund, line, paying_back=False):
    """
    Why spending from ``fund`` can't be charged to ``line``, or ``None``.

    A fund that draws on funding requests is charged to a funding request's
    lines and nothing else; one that draws on budgets, to a budget's lines; any
    other fund to no line at all. ``line`` may be ``None``: then the question
    is whether the fund needed one. ``paying_back`` is money SGA took back,
    which names the request or budget instead of a line.

    The same words on every form and in the model, so a refusal reads the same
    wherever it comes from.
    """
    draws = fund.draws_on if fund is not None else DrawsOn.NOTHING
    if line is None:
        if draws and not paying_back:
            if draws == DrawsOn.BUDGET:
                return ("%s money normally names the budget line it comes out of." % fund)
            return ("%s money normally names the funding request line it comes out of."
                    % fund)
        return None
    kind = line.funding_request.kind
    if draws == kind:
        return None
    word = LINE_WORDS.get(kind, 'line')
    if not draws:
        return ("%s is a %s, and only a fund that draws on %s can be charged to one%s. "
                "Change the fund, or clear this." % (
                    line.label, word, DrawsOn(kind).label.lower(),
                    ", and %s does not" % fund if fund else ""))
    return ("%s is a %s, but %s is charged to %ss. Pick a %s, or change the fund."
            % (line.label, word, fund, LINE_WORDS[draws], LINE_WORDS[draws]))


def event_passthrough_category():
    """
    The :class:`SpendCategory` for costs billed straight to an event, if one is
    flagged. ``None`` means the Treasurer picks a category as usual.
    """
    return _cached(
        'event_passthrough',
        lambda: SpendCategory.objects.filter(is_event_passthrough=True, is_active=True).first(),
        None)


def spend_categories_by_name():
    """
    ``{normalized name: <SpendCategory>}`` for every category still offered.

    LNL writes the category into the Workday memo by hand: "Velcro restock,
    consumables, (A.27.16)", so the queue has to be able to turn the word
    somebody typed back into the row it names. Keyed on a normalized form so
    "Equipment - Non Capital", "equipment non capital" and "EquipmentNonCapital"
    all arrive at the same place, and on the slug as well, because that is what
    the URL filters use and what a Treasurer sees beside the name in the admin.
    """
    def build():
        out = {}
        for row in SpendCategory.objects.active():
            for key in (normalize_term(row.name), normalize_term(row.slug)):
                # First row to claim a key keeps it: sort order decides, so a
                # collision resolves the same way twice running.
                if key and key not in out:
                    out[key] = row
        return out
    return _cached('category_names', build, {})


def spend_category_named(text):
    """ The :class:`SpendCategory` a piece of text names outright, or ``None``. """
    return spend_categories_by_name().get(normalize_term(text))


def default_fund_source():
    """
    The fund to fill an expense in with when nothing identifies one, or ``None``.

    Which fund that is belongs in the admin rather than here: it is LNL's
    bookkeeping convention, and the club that inherits this code may not share
    it. See :attr:`FundSource.is_default` for why one exists at all.
    """
    return _cached(
        'default_fund',
        lambda: FundSource.objects.active().filter(is_default=True).first(),
        None)


def workday_funds():
    """ ``{810: <WorkdayFund>}``, every fund there is, retired ones too, in the order the forms offer them. """
    return _cached('workday_funds', lambda: {fund.number: fund for fund in WorkdayFund.objects.all()}, {})


def is_student_org_fund(number):
    """
    Whether a Workday fund marks a client as a student organization (810-FD
    does) when its category doesn't say (:func:`client_type_answer`). A retired
    fund still answers for the records that have it.
    """
    fund = workday_funds().get(number)
    return fund is not None and fund.is_student_org


def workday_fund_name(number):
    """ A stored fund number in words, "Gift (220-FD)", or as Workday writes it when it is no row's. """
    if number is None:
        return ''
    return str(workday_funds().get(number) or '%s-FD' % number)


def workday_fund_choices(*kept):
    """ The funds a form offers: the active ones, and each of ``kept``, which the record on the form has already. """
    funds = workday_funds()
    return [(number, str(fund)) for number, fund in funds.items() if fund.is_active or number in kept] + [
        (number, workday_fund_name(number)) for number in dict.fromkeys(kept)
        if number is not None and number not in funds]


def client_of(event):
    """
    The organization a show is billed to, or ``None``.

    ``billing_org`` is the answer when somebody set it; otherwise the first
    client attached to the event stands in for it.
    """
    if event is None:
        return None
    if event.billing_org_id is not None:
        return event.billing_org
    # A long list loads every event's clients at once, as a plain list
    # (see :func:`held`) or as Django prefetches them. Read them where they
    # were put: asking event.org builds a manager for each event, which for a
    # few thousand events took longer than the queries.
    clients = event.__dict__.get('held_org')
    if clients is None:
        clients = getattr(event, '_prefetched_objects_cache', {}).get('org')
    if clients is not None:
        return next(iter(clients), None)
    return event.org.first()


def as_lists(*relations):
    """
    Prefetches that put each of an event's ``relations`` on it as a plain list
    named ``held_`` and the relation, for :func:`held` to read. Django's own
    prefetch builds a manager and a queryset for every event and relation,
    most of them empty, which for a long list of events took longer than the
    queries. Anything that still asks the relation itself gets the right rows,
    at a query each.
    """
    return [Prefetch(relation, to_attr='held_%s' % relation) for relation in relations]


def held(event, relation):
    """ An event's rows of ``relation``: the list :func:`as_lists` loaded, else the relation's own, prefetched or asked. """
    rows = event.__dict__.get('held_%s' % relation)
    return rows if rows is not None else list(getattr(event, relation).all())


#: What sort of client an event is for: the ``group`` finance sums by (a
#: :class:`ClientType`), whether it is an outside client, which finance counts
#: with the departments, and in words where the answer came from.
ClientAnswer = namedtuple('ClientAnswer', 'group external source')


def _counts_as(category_id):
    """ What a client category says its clients' events count as, or ``''``. """
    from events.models import ClientCategory

    if category_id is None:
        return ''
    held = _cached('client_categories', lambda: dict(ClientCategory.objects.values_list('pk', 'counts_as')), {})
    if category_id not in held:  # made since, by another worker
        return ClientCategory.objects.filter(pk=category_id).values_list('counts_as', flat=True).first() or ''
    return held[category_id]


def _category_answer(category_id, source):
    """ What a client category answers, or ``None`` when it leaves it to the Workday fund. """
    counts_as = _counts_as(category_id)
    if not counts_as:
        return None
    external = counts_as == 'external'  # ClientCategory.CountsAs.EXTERNAL, the one ClientType has no word for
    return ClientAnswer(ClientType.DEPARTMENT if external else ClientType(counts_as), external, source)


def _org_answer(org, event_fund=None):
    """ What a client is: its category's word, else the event's own fund, else the client's. """
    answer = _category_answer(getattr(org, 'category_id', None), "the client's category")
    if answer is not None:
        return answer
    if event_fund is not None:
        return ClientAnswer(_client_type_of_fund(event_fund), False, "the event's Workday fund")
    fund = getattr(org, 'workday_fund', None)
    return ClientAnswer(_client_type_of_fund(fund), False,
                        "the client's Workday fund" if fund is not None else 'nothing on file')


def client_type_answer(event):
    """
    What sort of client an event is for, as a :data:`ClientAnswer`. In order:

    1. An event ticked LNL's own is LNL's own, whatever client it is on, so one
       of LNL's films on a student org's client never counts as a $0 student
       org show.
    2. A category set on the event itself, with a reason, for the one show that
       isn't what its client is.
    3. The payer's category, when the category says what it counts as. It comes
       before any fund on purpose: a client can have the student org fund on
       file and still be a department, and its fund is copied onto its events.
    4. The event's own Workday fund: the student org fund is a student
       organization, any other a department.
    5. The payer's Workday fund, the same way.
    6. Otherwise unknown, not guessed into a group: a department miscounted as
       a student org would distort the split on the dashboard.

    The payer is :func:`client_of`.
    """
    if event is None:
        return ClientAnswer(ClientType.UNKNOWN, False, 'nothing on file')
    if event.lnl_own:
        return ClientAnswer(ClientType.INTERNAL, False, "ticked LNL's own")
    return (_category_answer(getattr(event, 'category_override_id', None), 'set on this event')
            or _org_answer(client_of(event), getattr(event, 'workday_fund', None)))


def client_type_for(event):
    """
    Classify an event's payer: a student org, a department (outside clients
    among them), LNL itself or unknown. The rule is
    :func:`client_type_answer`'s.

    Deliberately a free function rather than a method. The same question is
    asked from two directions (of a slice, through
    :attr:`ParsedTransaction.client_type`, and of a bare event, by the
    dashboard calculators), and the dashboard and the ledger must never
    disagree about who paid for something.
    """
    return client_type_answer(event).group


def client_type_for_multibill(bill):
    """
    Classify a multi-bill's payer, as :func:`client_type_for` classifies an
    event's: by its *Bill to*'s category, else that client's Workday fund, or,
    with no *Bill to*, as its first event's client.
    """
    if bill is None:
        return ClientType.UNKNOWN
    if bill.org_id is None:
        events = sorted(bill.events.all(), key=lambda event: event.pk)
        return client_type_for(events[0]) if events else ClientType.UNKNOWN
    return _org_answer(bill.org).group


def changes_client_type(org, fund):
    """
    Whether putting ``fund`` on file for ``org`` would turn a student org into
    a department, or the other way round.

    With no category to say, the fund on file is what classifies the client's
    events that have none of their own (:func:`client_type_answer`), so one
    show paid from another department's fund must not reclassify the rest of
    them. A client whose category does say can have any fund.
    """
    held = getattr(org, 'workday_fund', None)
    return (held is not None and fund is not None and not _counts_as(getattr(org, 'category_id', None))
            and _client_type_of_fund(held) != _client_type_of_fund(fund))


def _client_type_of_fund(fund):
    """ A student org for a fund marked as student organizations', a department for any other, unknown for none. """
    if fund is None:
        return ClientType.UNKNOWN
    return ClientType.STUDENT_ORG if is_student_org_fund(fund) else ClientType.DEPARTMENT


def _services_of(event):
    """ The service categories (Lighting, Sound, ...) an event booked. """
    from events.models import rows_of

    # Event2019 keeps services in ServiceInstance rows...
    instances = getattr(event, 'serviceinstance_set', None)
    if instances is not None:
        names = [row.service.category.name for row in rows_of(instances, 'service__category')]
        if names:
            return sorted(set(n for n in names if n))
    # ...while the legacy Event model has direct FKs.
    return [name for level, name in service_level_names().items() if getattr(event, level, None) is not None]


def service_level_names():
    """
    What each service level of a 2012 event is called: ``{its field: the name
    of the category with that purpose}``, so a renamed category isn't two
    slices of a chart. The first in order names it when there are several.
    """
    def build():
        from events.models import Category
        named = {}
        for purpose, name in Category.objects.values_list('purpose', 'name'):
            named.setdefault(purpose, name)
        return {level: named.get(level, label) for level, label in Category.Purpose.choices
                if level in ('lighting', 'sound', 'projection')}
    return _cached('service_levels', build, {})


# ---------------------------------------------------------------------------
# Editable vocabularies
#
# They share a shape (a human name, a stable slug, a display order and an
# active flag) so the admin, the forms and the URL filters can treat them
# identically.
#
# The slug is what appears in querystrings (``?category=consumables``) and what
# code refers to when it needs a specific row. Renaming a category is therefore
# free; changing its slug is the breaking move, so the admin marks it as such.
# ---------------------------------------------------------------------------

class VocabularyQuerySet(models.QuerySet):
    """ Adds :meth:`active` to every editable lookup table. """

    def active(self):
        """
        Only the terms still being offered for new records.

        Retired terms stay attached to the rows that already use them, which
        is the whole point of retiring rather than deleting: last year's
        ledger still has to read correctly.
        """
        return self.filter(is_active=True)


class Vocabulary(models.Model):
    """ Shared behavior for the small editable lookup tables. """
    name = models.CharField(max_length=96, unique=True)
    slug = models.SlugField(
        max_length=48, unique=True,
        help_text='Used in links and by the importer. Changing it breaks saved links and bookmarks.')
    sort_order = models.PositiveIntegerField(
        default=0, help_text="Lower numbers appear first in dropdowns.")
    is_active = models.BooleanField(
        default=True,
        help_text='Untick to retire an option. Records that have it keep it; it stops being offered for new ones.')

    objects = VocabularyQuerySet.as_manager()

    class Meta:
        abstract = True
        ordering = ('sort_order', 'name')

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        """ Derive the slug from the name the first time, then leave it alone. """
        if not self.slug:
            self.slug = slugify(self.name)[:48]
        return super().save(*args, **kwargs)


@reversion.register(follow=['suggestion_rules'])
class SpendCategory(Vocabulary):
    """ What LNL spent money on: the categories on the dashboard pie. """
    color = models.CharField(
        max_length=7, default='#BAB0AC', verbose_name="Chart color",
        validators=[RegexValidator(r'^#[0-9A-Fa-f]{6}$',
                                   "Use a six-digit hex color such as #4E79A7.")],
        help_text="Used for this category everywhere it appears in a chart.")
    description = models.TextField(blank=True)
    is_event_passthrough = models.BooleanField(
        default=False, verbose_name="Use for costs billed to an event",
        help_text='The category an expense gets when it names its event, such as a sub-rental hired for one show and '
                  'passed through. Filled in automatically.')

    class Meta(Vocabulary.Meta):
        abstract = False
        verbose_name = "LNL spend category"
        verbose_name_plural = "LNL spend categories"


@reversion.register()
class SpendingTarget(models.Model):
    """
    What exec means to spend on one category in one fiscal year, typed in the
    admin. A goal to compare spending with, on analytics' *Money* tab: it
    forecasts nothing, holds no money back and stops nobody spending.
    """
    fiscal_year = models.PositiveIntegerField(
        default=current_fiscal_year, validators=[MinValueValidator(2000), MaxValueValidator(2100)],
        help_text="Four digits, by the year it ends in: 2027 for FY27.")
    spend_category = models.ForeignKey(SpendCategory, on_delete=models.PROTECT, related_name='targets')
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.00'))])
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ('-fiscal_year', 'spend_category')
        constraints = [models.UniqueConstraint(fields=['fiscal_year', 'spend_category'], name='one_target_a_year',
                                               violation_error_message="That category has a target for that year already.")]

    def __str__(self):
        return "FY%02d %s: %s" % (self.fiscal_year % 100, self.spend_category, dollars(self.amount))


@reversion.register()
class FundSource(Vocabulary):
    """ Which fund paid for something. """
    description = models.TextField(blank=True)
    workday_fund_codes = models.CharField(
        max_length=192, blank=True, verbose_name="Workday fund codes",
        help_text="Comma-separated Fund codes from the export that mean this fund and "
                  "only this fund. A line whose Fund matches is filled in automatically, "
                  "so only list a code that names this fund alone. The code on "
                  "all of LNL's spending says nothing about whose money it was. "
                  "Leave blank and this fund is never chosen for you.")
    draws_on = models.CharField(
        max_length=16, choices=DrawsOn.choices, blank=True, default=DrawsOn.NOTHING,
        verbose_name="Charged to lines of",
        help_text="Money SGA grants line by line has to come off one of those lines, or the balance drifts. Spending "
                  "from a fund set to funding requests should name a funding request line, and from one set to budgets "
                  "a budget line; from any other fund it names neither. Anything else can be saved with a reason. "
                  "SGA's own payments in and out name the request or budget they're for.")
    is_default = models.BooleanField(
        default=False, verbose_name="Fill this in when nothing else says",
        help_text="The fund an expense is filled in with when neither the memo nor the "
                  "Fund worktag identifies one. The queue marks it as a default, so it gets "
                  "checked. Tick it on exactly one fund.")
    behaviour = models.CharField(
        max_length=16, choices=FundBehaviour.choices, default=FundBehaviour.CARRIES,
        verbose_name="At year end",
        help_text="What happens to this money on June 30. Legacy and the Projection mandatory "
                  "transfer carry forward; the SGA budget's unspent balance goes back to SGA; "
                  "a funding request is reimbursed after the spending, so its balance runs "
                  "negative until SGA pays.")
    account = models.ForeignKey(
        'PartitionCode', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='funds', verbose_name="Held in",
        help_text="The Workday account this money sits in. The carry-forward fund held in an "
                  "account is that account's own money: a line nothing else identifies is "
                  "settled to it, and it absorbs the account's opening balance.")
    workday_tracking_values = models.CharField(
        max_length=255, blank=True, verbose_name="Workday Tracking values",
        help_text="Comma-separated values of the Tracking worktag that mean this fund, e.g. "
                  "\"SGA Funding Request\". Exports from FY27 on carry it, and a line whose "
                  "Tracking matches has this fund filled in.")

    class Meta(Vocabulary.Meta):
        abstract = False
        verbose_name = "fund source"

    @property
    def requires_funding_request(self):
        """ Whether spending from this fund has to name a funding request's line. """
        return self.draws_on == DrawsOn.REQUEST

    @property
    def draws_on_budget(self):
        """ Whether spending from this fund has to name a budget's line. """
        return self.draws_on == DrawsOn.BUDGET

    @property
    def returns_to_sga(self):
        """ Whether an unspent balance at year end is owed back to SGA. """
        return self.behaviour == FundBehaviour.RETURNS

    @property
    def is_reimbursed(self):
        """ Whether SGA pays this money back after LNL has spent it. """
        return self.behaviour == FundBehaviour.REIMBURSED


@reversion.register()
class WorkdayFund(models.Model):
    """
    A fund in Workday that a client or an event can pay from ("Gift (220-FD)"),
    as the worktag forms list them.

    Not a :class:`FundSource`, which is where LNL's own money is charged.
    Events, clients and bills keep the number, not a link to the row, so a
    record reads the same in Workday, in the books file and here. A retired
    fund leaves the forms and still names the records that have it.
    """
    number = models.PositiveIntegerField(
        unique=True, help_text="Workday's number for it: 810 for 810-FD. It can't change once a client, an event or a "
                               "bill has it. If Workday renumbers a fund, add the new number and retire this one.")
    name = models.CharField(max_length=64, help_text="What the forms call it. The number is added after it.")
    is_student_org = models.BooleanField(
        default=False, verbose_name="Student organizations' fund",
        help_text="A client paying from it counts as a student organization, and one paying from any other fund as a "
                  "department. Only used when the client's category doesn't say what its events count as. Past years "
                  "are counted again too.")
    sort_order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first in dropdowns.")
    is_active = models.BooleanField(
        default=True,
        help_text="Untick to retire a fund. Records that have it keep it; it stops being offered for new ones.")

    objects = VocabularyQuerySet.as_manager()

    class Meta:
        ordering = ('sort_order', 'number')
        verbose_name = "Workday fund"

    def __str__(self):
        return '%s (%s-FD)' % (self.name, self.number)


def workday_fund_map():
    """
    ``{'220-FD': <FundSource>}``, which bucket each Workday Fund code means.

    Which code maps where is WPI's business, not ours, so it is typed into the
    admin rather than compiled in. Consulted once per queue row, hence cached.

    Only codes that identify one bucket on their own belong here. 810-FD is the
    agency fund the whole account sits in, so it appears on every LNL line and
    is deliberately mapped nowhere; see :func:`suggestions.suggest_fund_source`.
    """
    def build():
        out = {}
        for source in FundSource.objects.active().exclude(workday_fund_codes=''):
            for code in source.workday_fund_codes.split(','):
                code = code.strip().upper()
                # First fund to claim a code keeps it, so a typo in a later row
                # cannot silently re-point an established mapping.
                if code and code not in out:
                    out[code] = source
        return out
    return _cached('fund_codes', build, {})


def fund_source_for_workday_fund(value):
    """
    The fund bucket a Workday Fund worktag names, or ``None``.

    Workday writes the code with its description attached ("810-FD Agency"), so
    a configured code matches at the start of the value, as a partition's does
    (:func:`org_code_matches`): 220 is not the fund in "9220 Other".
    """
    for code, source in workday_fund_map().items():
        if org_code_matches(value, code):
            return source
    return None


def fund_tracking_map():
    """
    ``{normalized Tracking value: <FundSource>}``, from each fund's list.

    Workday's Tracking worktag says which pot a line was charged to in words
    rather than codes ("SGA Funding Request", "Student Org Legacy Funds") so
    it is matched on :func:`normalize_term`, which forgives the spacing and
    punctuation those words arrive with.
    """
    def build():
        out = {}
        for source in FundSource.objects.active().exclude(workday_tracking_values=''):
            for value in source.workday_tracking_values.split(','):
                key = normalize_term(value)
                # First fund to claim a value keeps it, as with fund codes.
                if key and key not in out:
                    out[key] = source
        return out
    return _cached('fund_tracking', build, {})


def fund_source_for_tracking(value):
    """ The fund a Workday Tracking worktag names outright, or ``None``. """
    return fund_tracking_map().get(normalize_term(value))


def account_own_funds():
    """
    ``{'226-AG': <FundSource>}``: the money each account holds as its own.

    An account's own fund is the carry-forward fund held in it: Legacy in
    226-AG, the mandatory transfer in 315-AG. It is what an account's opening
    balance belongs to when nothing says otherwise, and what a line carrying no
    other clue is filed to. Two carry-forward funds in one account is allowed;
    the one ticked as the default wins, then the one listed first.
    """
    def build():
        out = {}
        funds = (FundSource.objects.active()
                 .filter(behaviour=FundBehaviour.CARRIES, account__isnull=False)
                 .select_related('account')
                 .order_by('-is_default', 'sort_order', 'name'))
        for source in funds:
            out.setdefault(source.account.code, source)
        return out
    return _cached('own_funds', build, {})


def own_fund_for_account(code):
    """ The fund that is account ``code``'s own money, or ``None``. """
    if not code:
        return None
    return account_own_funds().get(code)


@reversion.register()
class RevenueSource(Vocabulary):
    """
    Where non-event revenue came from: SGA's three kinds of payment, a donation, gear sold, cash.

    Most of these say which fund the money goes into as well, because SGA pays
    each kind of money into its own pot: a budget deposit is the budget, a
    reimbursement repays the funding-request fund that spent it, and the
    mandatory transfer is Projection's own money. :attr:`credits_fund` records
    that, so picking the source fills the fund in, and another fund is stopped by
    a check that can be saved past with a reason.
    A source that names no fund (a donation, an asset sale) is the account's
    own money like any other income.
    """
    description = models.TextField(blank=True)
    credits_fund = models.ForeignKey(
        FundSource, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='revenue_sources', verbose_name="Goes into",
        help_text="The fund this kind of income normally adds to. Picking the source fills it in, "
                  "and putting the money anywhere else needs a reason. When the fund draws on "
                  "funding requests, the income should name the request it reimburses. Leave "
                  "blank for income that is simply the account's own money.")

    class Meta(Vocabulary.Meta):
        abstract = False
        verbose_name = "non-event revenue source"

    @property
    def repays_funding_requests(self):
        """ Whether this is SGA paying back what a funding request spent. """
        return self.credits_fund is not None and self.credits_fund.requires_funding_request


def revenue_sources_by_fund():
    """
    ``{fund pk: [<RevenueSource>, ...]}`` for every active source that names a fund.

    Read once per queue row (a line whose fund Workday names is offered the
    one kind of income that goes there) so it is cached like the fund maps.
    """
    def build():
        out = {}
        for source in (RevenueSource.objects.active().filter(credits_fund__isnull=False)
                       .select_related('credits_fund')):
            out.setdefault(source.credits_fund_id, []).append(source)
        return out
    return _cached('revenue_by_fund', build, {})


def reimbursement_source():
    """
    The revenue source for SGA repaying a funding request, or ``None``.

    The first active source whose fund draws on funding requests. There is one
    in the seed data; a Treasurer who retires it gets nothing filled in rather
    than something wrong.
    """
    for sources in revenue_sources_by_fund().values():
        for source in sources:
            if source.repays_funding_requests:
                return source
    return None


def deposit_source():
    """
    The revenue source for SGA depositing a budget, or ``None``: the first
    active source whose fund draws on budgets.
    """
    for sources in revenue_sources_by_fund().values():
        for source in sources:
            if source.credits_fund.draws_on_budget:
                return source
    return None


def source_given_back(kind):
    """
    The income that money going back to SGA undoes, for a :class:`FundingKind`:
    a budget's deposit, or a funding request's reimbursement. ``None`` when
    that source has been retired.
    """
    return deposit_source() if kind == FundingKind.BUDGET else reimbursement_source()


@reversion.register()
class PartitionCode(models.Model):
    """
    The organization codes that say which side of the Event Production /
    Projection partition a Workday line belongs to *by default*.

    They are a table because a ledger renumber or a new sub-organization should
    not need a deploy.

    A code is where a line starts, not a lock. Which account paid for
    something and which activity it was for are different questions. LNL buys
    Projection equipment out of the main 226-AG account whenever SGA funds it
    through a funding request, because the reimbursement comes back into 226-AG;
    the money is 226-AG money and the expense is a Projection expense, both at
    once.

    The two directions are not alike. 315-AG is funded by SGA directly for
    Projection, so money on it leaving the Projection side is the direction that
    would breach the isolation the university cares about; that crossing has to
    be explained in writing. The other direction is ordinary business and only
    gets a warning.
    """
    code = models.CharField(
        max_length=32, unique=True,
        help_text="The organization code as Workday writes it, e.g. 226-AG. "
                  "A trailing description in the export is ignored when matching.")
    is_projection = models.BooleanField(
        default=False, verbose_name="Projection side",
        help_text="Checked: money on this code is Projection spending unless told "
                  "otherwise. Unchecked: Event Production unless told otherwise. An entry "
                  "can still be counted on the other side; the field below says when "
                  "that needs a reason.")
    crossing_requires_reason = models.BooleanField(
        default=False, verbose_name="Counting it on the other side needs an explanation",
        help_text="Off: moving money off this side is allowed and only shows a warning. "
                  "That is right for the main account, where a Projection purchase paid out "
                  "of it and reimbursed by SGA is normal. On: it is still allowed, but the "
                  "entry cannot be saved without saying why. Turn this on for the account "
                  "SGA funds for Projection directly.")
    worktag = models.CharField(
        max_length=48, default='student_organization',
        help_text="Which Workday worktag carries this code. Real exports put it in "
                  "Student Organization, not Ledger Account.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('code',)
        verbose_name = "partition code"

    def __str__(self):
        return "%s → %s%s" % (
            self.code, 'Projection' if self.is_projection else 'Event Production',
            ' (crossing needs a reason)' if self.crossing_requires_reason else '')


def partition_codes():
    """
    The partition codes as plain dicts, cached.

    They are consulted on every save and once per row on the queue, so the
    handful of codes is held in memory rather than queried each time.
    """
    return _cached(
        'codes',
        lambda: [{'code': p.code, 'is_projection': p.is_projection, 'worktag': p.worktag,
                  'crossing_requires_reason': p.crossing_requires_reason}
                 for p in PartitionCode.objects.all()],
        [])


def partition_worktag_keys():
    """ Which worktags to look in, in the order the codes name them. """
    keys = []
    for entry in partition_codes():
        if entry['worktag'] not in keys:
            keys.append(entry['worktag'])
    return keys or [DEFAULT_PARTITION_WORKTAG]


class ServiceColor(models.Model):
    """
    The color a service category is drawn in. Unused: the chart that read it
    left the dashboard for analytics, which has colors of its own.
    """
    category = models.OneToOneField('events.Category', on_delete=models.CASCADE,
                                    related_name='finance_color')
    color = models.CharField(
        max_length=7, verbose_name="Chart color",
        validators=[RegexValidator(r'^#[0-9A-Fa-f]{6}$', "Use a hex color such as #4E79A7.")],
        help_text="Hex, e.g. #4E79A7.")

    class Meta:
        ordering = ('category__name',)
        verbose_name = "service color"

    def __str__(self):
        return "%s → %s" % (self.category, self.color)


def service_colors():
    """
    ``{category name: hex}``, of the categories that have a color. Unused, as
    :class:`ServiceColor` is.
    """
    return _cached('service_colors', lambda: {
        row.category.name: row.color for row in ServiceColor.objects.select_related('category')}, {})


@reversion.register()
class ColumnAlias(models.Model):
    """
    An extra spelling of a Workday CSV column.

    :data:`finance.importers.COLUMN_ALIASES` holds the spellings we have
    actually seen, and stays in code because the canonical names on the left of
    it are referenced throughout the importer. When Workday relabels a
    column, the fix is a row here rather than a deploy.
    """
    canonical = models.CharField(
        max_length=64, verbose_name="Importer field",
        help_text="The name the importer knows the column by. Pick one.")
    alias = models.CharField(
        max_length=128, unique=True, verbose_name="Header in the export",
        help_text="The column heading as Workday now writes it. Case, punctuation and "
                  "extra spaces are ignored when matching.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('canonical', 'alias')
        verbose_name = "CSV column alias"
        verbose_name_plural = "CSV column aliases"

    def __str__(self):
        return "%s → %s" % (self.alias, self.canonical)


def column_aliases():
    """ ``{normalized alias: canonical}`` from the table, cached. """
    return _cached(
        'column_aliases',
        lambda: {re.sub(r'[^a-z0-9]+', ' ', row.alias.lower()).strip(): row.canonical
                 for row in ColumnAlias.objects.all()},
        {})


@reversion.register()
class SuggestionRule(models.Model):
    """
    One "if the Workday line looks like this, suggest that category" rule.

    A rule reads the ledger account, Workday's own spend category, the
    supplier's or employee's name, or a word in the memo (``FIELD_CHOICES``).
    Those are WPI's chart of accounts and LNL's vendors, which change without
    any code changing, so the rules are rows rather than code.

    Rules are tried in ``priority`` order and the first match wins, which is why
    a specific rule ("chain motor") must outrank a general one ("repair").
    """
    LEDGER_ACCOUNT = 'ledger_account'
    SPEND_CATEGORY = 'spend_category'
    SUPPLIER = 'supplier'
    MEMO = 'memo'

    FIELD_CHOICES = (
        (LEDGER_ACCOUNT, 'Workday ledger account'),
        (SPEND_CATEGORY, "Workday's own spend category"),
        (SUPPLIER, 'Supplier or employee name'),
        (MEMO, 'Memo text'),
    )

    # How the pattern is compared. Said on each rule, because it is what tells
    # "the finest code Workday gives us" from "a word that happens to appear in
    # some prose", and so whether a match can be trusted enough to fill a box
    # in rather than merely offer a chip to click.
    EXACT = 'exact'
    STARTS = 'starts'
    CONTAINS = 'contains'
    WORD = 'word'

    MODE_CHOICES = (
        (EXACT, 'Is exactly: the whole value, such as "Rent - Equipment"'),
        (STARTS, 'Starts with (such as the account number 71100)'),
        (CONTAINS, 'Contains: a guess about wording'),
        (WORD, 'Contains the whole word: a guess about wording'),
    )

    # A code Workday assigned is a fact about the line; a word found inside
    # prose is an inference about it. Only the first is filled in for the
    # Treasurer; the second is offered for them to accept.
    LOOKUP_MODES = (EXACT, STARTS)

    CONFIDENCE_CHOICES = (
        ('high', 'High: pre-select it'),
        ('medium', 'Medium'),
        ('low', 'Low: offer it as a guess'),
    )

    match_field = models.CharField(
        max_length=24, choices=FIELD_CHOICES, default=SPEND_CATEGORY,
        help_text="Which part of the imported line to look at.")
    match_mode = models.CharField(
        max_length=12, choices=MODE_CHOICES, default=EXACT, verbose_name="Match how",
        help_text="Exact and starts-with count as lookups: what they find is filled into "
                  "the queue's form, because the export itself said it. Contains "
                  "counts as a guess and is only ever offered as a chip to click.")
    pattern = models.CharField(
        max_length=128,
        help_text="Text to look for. Case-insensitive; surrounding spaces are ignored.")
    spend_category = models.ForeignKey(
        SpendCategory, on_delete=models.CASCADE, related_name='suggestion_rules',
        help_text="The category to suggest when this rule matches.")
    confidence = models.CharField(max_length=8, choices=CONFIDENCE_CHOICES, default='high')
    priority = models.PositiveIntegerField(
        default=100,
        help_text="Lower numbers are checked first. Put specific rules above general ones.")
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=192, blank=True)

    objects = VocabularyQuerySet.as_manager()

    class Meta:
        ordering = ('priority', 'pk')
        verbose_name = "spend category suggestion rule"

    def __str__(self):
        return "%s %s %r → %s" % (
            self.get_match_field_display(),
            self.get_match_mode_display().split(' ')[0].lower(),
            self.pattern, self.spend_category)

    @property
    def is_lookup(self):
        """
        Whether a match is evidence rather than inference.

        An exact or starts-with hit on a code means the export itself said so,
        and that is what earns the right to fill the form in. A "contains" hit
        is a guess about English, so it stays a suggestion to click.
        """
        return self.match_mode in self.LOOKUP_MODES

    def subject(self, transaction):
        """ The text on ``transaction`` that this rule examines. """
        if self.match_field == self.LEDGER_ACCOUNT:
            return transaction.ledger_account or ''
        if self.match_field == self.SPEND_CATEGORY:
            return transaction.worktag('spend_category') or ''
        if self.match_field == self.SUPPLIER:
            return transaction.payee or ''
        return transaction.memo or ''

    def matches(self, transaction):
        """ True when this rule applies to the given :class:`WorkdayTransaction`. """
        pattern = (self.pattern or '').strip().lower()
        if not pattern:
            return False
        subject = self.subject(transaction).strip().lower()
        if not subject:
            return False

        if self.match_mode == self.EXACT:
            return subject == pattern
        if self.match_mode == self.STARTS:
            return subject.startswith(pattern)
        if self.match_mode == self.WORD:
            # The word or its plural, so "gel" doesn't fire on "Angela" or "gelatin". Not \b, which needs a letter or a
            # digit at the pattern's end.
            return re.search(r'(?<!\w)%s(?:s|es)?(?!\w)' % re.escape(pattern), subject) is not None
        return pattern in subject
