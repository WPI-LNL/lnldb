"""
What is in a books file: each CSV's name, its columns, and the model field each column comes from.

This is the books file's own description, kept apart from the models so the file stays the same when the code changes.
A renamed field or model changes its line here and nothing in the file. A new field is a new column (an older file
without it loads with the field's default), or goes in ``LEFT_OUT`` with its reason;
``finance/tests/test_books_export.py`` fails until it is one or the other. A removed field stays as a retired column
(``Sheet.retired``), so an old file that has one still reads. A change of meaning raises ``VERSION`` and adds an upgrade
step for the import (``docs/plans/finance-books-transfer.md``, "Staying readable as the code changes").

How a link is written depends on what it points at (``Col.how``):

- ``row``: another row in the file, by its ``id`` column.
- ``key``: reference data, by its slug or code, so a file reads ``legacy`` where the database has a number.
- ``event`` and ``client``: an id, with the name beside it in ``events.csv`` or ``clients.csv`` so the import can check
  it is the same one.
- ``user``: a username, listed in ``people.csv``. Nothing else about a person is in the file.
- ``file``: a stored file's name, kept under ``files/`` in the zip at that name.
- ``category``: one of the events app's service categories, by its name.
- ``record``: the record an override is on, by the name of the file its row is in.
"""
import datetime
import hashlib
import json
from decimal import Decimal

from django.db import models

from finance import models as finance

#: Raised when what a cell means changes, with an upgrade step for older files. A file from a newer version is refused.
VERSION = 1


class Col:
    """One column: its name in the file, the model field it comes from, and how a link is written (see the module)."""

    def __init__(self, name, field=None, how='value', to=None, about=''):
        self.name = name
        self.field = field or name
        self.how = how
        self.to = to
        self.about = about


class Sheet:
    """
    One CSV in the file: its rows and columns, the model they come from, and what links to it.

    ``key`` names the column other files link to this one by, for reference data matched by slug or code; every other
    sheet is linked to by ``id``. ``model`` is None for the sheets the export writes itself (the events, clients and
    people the books mention, what billing wrote on events, and the history).
    """

    def __init__(self, name, model, cols, about, key=None, order=('pk',), sums=(), retired=()):
        self.name = name
        self.model = model
        self.cols = cols
        self.about = about
        self.key = key
        self.order = order
        self.sums = sums
        self.retired = retired

    @property
    def columns(self):
        return [col.name for col in self.cols]


def _id():
    return Col('id', about="This row's number, which other files use to point at it.")


def _old_id():
    """For reference data, linked to by its slug or code: its number where it was exported, only so the history's
    stored rows can be pointed at the right row here."""
    return Col('id', about="Its number in the lnldb that exported it. Only the history uses it; links use the "
                           "slug or code.")


MultiBillEvents = finance.MultiBilling.events.through
BillEmailPeople = finance.BillingEmail.email_to_users.through
BillEmailClients = finance.BillingEmail.email_to_orgs.through
MultiBillEmailPeople = finance.MultiBillingEmail.email_to_users.through
MultiBillEmailClients = finance.MultiBillingEmail.email_to_orgs.through

SHEETS = [
    # Settings and reference data. Matched in the target by slug or code, so these come first.
    Sheet('settings.csv', finance.FinanceSettings, [
        _id(), Col('fiscal_year_start_month'), Col('fiscal_years_back'),
        Col('fiscal_years_forward'), Col('digest_client_days'), Col('digest_approval_days'),
        Col('encumbrance_close_percent'), Col('encumbrance_stretch_percent'),
    ], "Finance's settings (one row).", retired=('student_org_workday_fund',)),
    Sheet('workday_funds.csv', finance.WorkdayFund, [
        Col('number'), Col('name'), Col('is_student_org'), Col('sort_order'), Col('is_active'), _old_id(),
    ], "The Workday funds clients pay from. Events, clients and bills name one by its number.", key='number',
        order=('number',)),
    Sheet('accounts.csv', finance.PartitionCode, [
        Col('code'), Col('is_projection'), Col('crossing_requires_reason'), Col('worktag'), Col('notes'), _old_id(),
    ], "Workday accounts (partition codes), such as 226-AG.", key='code', order=('code',)),
    Sheet('spend_categories.csv', finance.SpendCategory, [
        Col('slug'), Col('name'), Col('sort_order'), Col('is_active'), Col('color'), Col('description'), _old_id(),
        Col('is_event_passthrough'),
    ], "Spend categories.", key='slug', order=('slug',)),
    Sheet('funds.csv', finance.FundSource, [
        Col('slug'), Col('name'), Col('sort_order'), Col('is_active'), Col('description'), Col('workday_fund_codes'),
        _old_id(),
        Col('draws_on'), Col('is_default'), Col('behaviour'), Col('account', how='key', to='accounts.csv'),
        Col('workday_tracking_values'),
    ], "Funds: where money is charged to.", key='slug', order=('slug',)),
    Sheet('revenue_sources.csv', finance.RevenueSource, [
        Col('slug'), Col('name'), Col('sort_order'), Col('is_active'), Col('description'),
        Col('credits_fund', how='key', to='funds.csv'), _old_id(),
    ], "Kinds of income that is not for an event.", key='slug', order=('slug',)),
    Sheet('service_colours.csv', finance.ServiceColor, [
        Col('category', how='category', about="The events app's service category, by name."), Col('color'), _old_id(),
    ], "The color each service category has on finance's charts.", key='category', order=('category__name',)),
    Sheet('column_aliases.csv', finance.ColumnAlias, [
        Col('alias'), Col('canonical'), Col('notes'), _old_id(),
    ], "Other names a Workday export's columns go by.", key='alias', order=('alias',)),
    Sheet('suggestion_rules.csv', finance.SuggestionRule, [
        _id(), Col('match_field'), Col('match_mode'), Col('pattern'),
        Col('spend_category', how='key', to='spend_categories.csv'), Col('confidence'), Col('priority'),
        Col('is_active'), Col('notes'),
    ], "The rules that suggest a spend category in the queue."),
    Sheet('spending_targets.csv', finance.SpendingTarget, [
        _id(), Col('fiscal_year'), Col('spend_category', how='key', to='spend_categories.csv'), Col('amount'), Col('note'),
    ], "What exec meant to spend on each category in a year."),
    Sheet('projects.csv', finance.ProjectTag, [
        _id(), Col('name'), Col('parent', how='row', to='projects.csv'), Col('description'), Col('is_projection'),
        Col('archived'), Col('created_on'),
    ], "Projects, each under its parent. A parent comes before its children.", order=('tree_id', 'lft')),

    # Funding requests and budgets.
    Sheet('funding_requests.csv', finance.FundingRequest, [
        _id(), Col('kind'), Col('name'), Col('reference'), Col('fiscal_year'), Col('date_submitted'),
        Col('date_approved'), Col('is_projection'), Col('closed'), Col('notes'), Col('owed_at_books_start'),
        Col('created_on'),
    ], "SGA funding requests and budgets."),
    Sheet('budget_categories.csv', finance.BudgetCategory, [
        _id(), Col('funding_request', how='row', to='funding_requests.csv'), Col('name'), Col('sort_order'),
    ], "The headings a budget's lines are grouped under."),
    Sheet('funding_request_lines.csv', finance.FRLineItem, [
        _id(), Col('funding_request', how='row', to='funding_requests.csv'), Col('number'), Col('name'),
        Col('description'), Col('amount_requested'), Col('amount_awarded'),
        Col('spend_category', 'lnl_spend_category', how='key', to='spend_categories.csv'), Col('sort_order'),
        Col('is_projection'), Col('budget_category', 'category', how='row', to='budget_categories.csv'),
        Col('undergraduates'),
    ], "The lines of each funding request and budget.", sums=('amount_requested', 'amount_awarded')),

    # The ledger.
    Sheet('workday_lines.csv', finance.WorkdayTransaction, [
        _id(), Col('operational_transaction'), Col('accounting_date'), Col('net_amount'), Col('supplier'),
        Col('employee'), Col('memo'), Col('worktags', 'worktags_json'),
        Col('fingerprint', 'row_fingerprint'), Col('fingerprint_ordinal'), Col('imported_on'),
        Col('imported_by', how='user'), Col('source_file'),
    ], "Lines imported from Workday, as Workday had them.", sums=('net_amount',)),
    Sheet('purchase_orders.csv', finance.PurchaseOrder, [
        _id(), Col('number'), Col('supplier'), Col('requester'), Col('document_date'), Col('status'), Col('total'),
        Col('first_seen_on'), Col('last_seen_on'), Col('last_seen_by', how='user'), Col('source_file'),
    ], "Purchase orders, from Workday's PO report.", sums=('total',)),
    Sheet('purchase_order_lines.csv', finance.PurchaseOrderLine, [
        _id(), Col('purchase_order', how='row', to='purchase_orders.csv'), Col('line_number'), Col('item'),
        Col('memo'), Col('workday_spend_category'), Col('extended'), Col('freight'), Col('tax'), Col('other'),
        Col('obligation'), Col('invoiced'), Col('workday_remaining'),
        Col('last_obligation', about="What was ordered before a cut in Workday that hasn't been made to the encumbrance. "
                                     "Empty when there is none."),
        Col('receipt_status'), Col('payment_status'), Col('invoices'), Col('worktags'),
    ], "The lines of each purchase order.", sums=('obligation', 'invoiced')),
    Sheet('encumbrances.csv', finance.Encumbrance, [
        _id(), Col('description'), Col('receipt_file', how='file'), Col('created_on'),
        Col('created_by', how='user'), Col('purchase_order', how='row', to='purchase_orders.csv'),
    ], "Encumbrances. Their amounts are the pending entries that point at them."),
    Sheet('entries.csv', finance.ParsedTransaction, [
        _id(), Col('workday_line', 'parent_transaction', how='row', to='workday_lines.csv',
                   about="The Workday line it settles. Empty for a pending entry (an encumbrance's)."),
        Col('amount'), Col('status'), Col('is_projection'), Col('effective_date'), Col('description'),
        Col('audit_explanation'), Col('receipt_file', how='file'), Col('event', 'linked_event', how='event'),
        Col('multibill', 'linked_multibill', how='row', to='multibills.csv'),
        Col('revenue_source', 'non_event_revenue_type', how='key', to='revenue_sources.csv'),
        Col('fund', 'fund_source', how='key', to='funds.csv'),
        Col('spend_category', 'lnl_spend_category', how='key', to='spend_categories.csv'),
        Col('funding_request_line', 'fr_line_target', how='row', to='funding_request_lines.csv'),
        Col('funding_request', how='row', to='funding_requests.csv'),
        Col('refund_of', how='row', to='entries.csv'), Col('project', 'project_tag', how='row', to='projects.csv'),
        Col('encumbrance', how='row', to='encumbrances.csv'),
        Col('purchase_order_line', 'po_line', how='row', to='purchase_order_lines.csv'),
        Col('held_before_match'), Col('returned_to_encumbrance'), Col('created_on'), Col('updated_on'),
        Col('created_by', how='user'),
    ], "Entries: what each Workday line was settled into. Money going out is below zero.", sums=('amount',)),
    Sheet('checkpoints.csv', finance.BalanceCheckpoint, [
        _id(), Col('account', how='key', to='accounts.csv'), Col('as_of'), Col('balance'), Col('note'),
        Col('entered_by', how='user'), Col('entered_on'),
    ], "Balances as Workday showed them on a day.", sums=('balance',)),
    Sheet('year_closes.csv', finance.FiscalYearClose, [
        _id(), Col('fiscal_year'), Col('closed_on'), Col('closed_by', how='user'),
        Col('snapshot', about="The figures at the close, by account code and fund name (no row numbers)."),
        Col('notes'),
    ], "Fiscal years closed."),
    Sheet('transfers.csv', finance.FundTransfer, [
        _id(), Col('account', how='key', to='accounts.csv'), Col('date'), Col('amount'),
        Col('from_fund', how='key', to='funds.csv'), Col('to_fund', how='key', to='funds.csv'), Col('kind'),
        Col('description'), Col('year_close', 'fiscal_year_close', how='row', to='year_closes.csv'),
        Col('created_by', how='user'), Col('created_on'),
    ], "Transfers between funds.", sums=('amount',)),

    # Bills.
    Sheet('bills.csv', finance.Billing, [
        _id(), Col('event', how='event'), Col('date_billed'), Col('amount'), Col('date_paid'), Col('paid_note'),
        Col('sent_on'), Col('sent_note'), Col('worktag_charged'), Col('fund_charged'), Col('worktag_entered_on'),
        Col('isd_number'), Col('isd_amount'), Col('isd_entered_on'), Col('isd_entered_by', how='user'),
    ], "Bills for one event. A second bill for an event is a correction.", sums=('amount',)),
    Sheet('multibills.csv', finance.MultiBilling, [
        _id(), Col('name'), Col('description'), Col('client', 'org', how='client'), Col('attach_event_invoices'),
        Col('date_billed'), Col('amount'), Col('date_paid'), Col('paid_note'), Col('sent_on'), Col('sent_note'),
        Col('worktag_charged'), Col('fund_charged'), Col('worktag_entered_on'), Col('isd_number'),
        Col('isd_amount'), Col('isd_entered_on'), Col('isd_entered_by', how='user'),
    ], "Multi-bills: one bill for several events.", sums=('amount',)),
    Sheet('multibill_events.csv', MultiBillEvents, [
        Col('multibill', 'multibilling', how='row', to='multibills.csv'), Col('event', 'baseevent', how='event'),
    ], "Which events each multi-bill covers.", order=('multibilling_id', 'baseevent_id')),
    Sheet('multibill_charges.csv', finance.MultiBillingCharge, [
        _id(), Col('multibill', 'multibilling', how='row', to='multibills.csv'), Col('kind'), Col('description'),
        Col('quantity'), Col('unit_price'), Col('rental_fee_percent'), Col('percent'),
    ], "The charges on a multi-bill besides its events."),
    Sheet('bill_emails.csv', finance.BillingEmail, [
        _id(), Col('bill', 'billing', how='row', to='bills.csv'), Col('subject'), Col('message'), Col('sent_at'),
    ], "Emails that sent a bill."),
    Sheet('bill_email_people.csv', BillEmailPeople, [
        Col('bill_email', 'billingemail', how='row', to='bill_emails.csv'), Col('person', 'user', how='user'),
    ], "Who each bill's email went to.", order=('billingemail_id', 'user_id')),
    Sheet('bill_email_clients.csv', BillEmailClients, [
        Col('bill_email', 'billingemail', how='row', to='bill_emails.csv'),
        Col('client', 'organization', how='client'),
    ], "Which clients each bill's email went to.", order=('billingemail_id', 'organization_id')),
    Sheet('multibill_emails.csv', finance.MultiBillingEmail, [
        _id(), Col('multibill', 'multibilling', how='row', to='multibills.csv'), Col('subject'), Col('message'),
        Col('sent_at'), Col('invoice', how='file', about="The invoice as it was sent, kept with the email."),
    ], "Emails that sent a multi-bill."),
    Sheet('multibill_email_people.csv', MultiBillEmailPeople, [
        Col('multibill_email', 'multibillingemail', how='row', to='multibill_emails.csv'),
        Col('person', 'user', how='user'),
    ], "Who each multi-bill's email went to.", order=('multibillingemail_id', 'user_id')),
    Sheet('multibill_email_clients.csv', MultiBillEmailClients, [
        Col('multibill_email', 'multibillingemail', how='row', to='multibill_emails.csv'),
        Col('client', 'organization', how='client'),
    ], "Which clients each multi-bill's email went to.", order=('multibillingemail_id', 'organization_id')),
    Sheet('no_bill_needed.csv', finance.NoBillNeeded, [
        _id(), Col('event', how='event'), Col('reason'), Col('note'), Col('decided_by', how='user'),
        Col('decided_on'), Col('automatic'),
    ], "Events marked No bill needed."),
    Sheet('overrides.csv', finance.RuleOverride, [
        _id(), Col('record_file', 'content_type', how='record',
                   about="Which file the record is in (or app.model for one outside the books)."),
        Col('record_id', 'object_id', about="The record's id in that file."), Col('rule'), Col('message'),
        Col('fingerprint'), Col('reason'), Col('created_by', how='user'), Col('created_on'), Col('cleared_on'),
    ], "Checks saved past, with the reason given."),

    # What the books mention from the rest of lnldb, and what billing wrote on events. Written by the export itself.
    Sheet('event_billing.csv', None, [
        Col('event', how='event'),
        Col('status', about="The event's status (Closed, Billed and so on), by its code."),
        Col('closed_on', about="When it was last closed, from its status log."),
        Col('closed_by', how='user', about="Who closed it."),
        Col('worktag', about="The client's worktag, as billing confirmed it."),
        Col('workday_fund', about="The client's Workday fund, as billing confirmed it."),
        Col('workday_form_comments', about="What the client wrote on the Workday form."),
        Col('workday_entered_by', how='user', about="Who filled in the Workday form."),
        Col('entered_into_workday', about="The Treasurer has entered the ISD in Workday."),
        Col('lnl_own', about="LNL's own event: nobody is billed."),
        Col('is_sga_funded', about="Fully funded by SGA."),
        Col('prices_frozen_on', about="When its prices were frozen, by a quote sent or a bill."),
        Col('frozen_rental_fee_percent', about="The rental fee frozen with the prices."),
    ], "For each event the books mention, what billing reads and writes on it."),
    Sheet('event_frozen_prices.csv', None, [
        Col('event', how='event'),
        Col('kind', about="service, extra, fee or discount."),
        Col('line_id', about="The line's number in lnldb."),
        Col('what', about="The service, extra, fee or discount, by name."),
        Col('quantity', about="How many, for an extra."),
        Col('frozen', about="The frozen unit price, or for a fee or discount its frozen percentage."),
        Col('categories', about="The categories frozen with it, their names by their numbers in lnldb: a service's or "
                                "extra's own, or those a fee or discount covers. Empty when none were."),
    ], "The frozen prices of each event in event_billing.csv whose prices are frozen."),
    Sheet('events.csv', None, [
        Col('id', about="The event's number in lnldb."),
        Col('name'), Col('start', about="When it starts, in UTC."),
        Col('payer', how='client', about="Who pays, by its id in clients.csv."),
        Col('target_id', about="Empty. Fill in the event's number in the database being imported into, when the "
                               "import cannot find it."),
    ], "Every event the books mention, so the import can check each link points at the same event."),
    Sheet('clients.csv', None, [
        Col('id', about="The client's number in lnldb."), Col('name'),
        Col('target_id', about="Empty, as in events.csv."),
    ], "Every client the books mention."),
    Sheet('people.csv', None, [
        Col('username'),
        Col('id', about="Their number in the lnldb that exported it. Only the history uses it."),
    ], "Every person the books or their history mention, by username."),

    # The history: each finance record's past versions, as django-reversion stored them.
    Sheet('revisions.csv', None, [
        Col('id', about="The revision's number, which history.csv uses."),
        Col('at', about="When the change was saved, in UTC."),
        Col('by', how='user', about="Who saved it."),
        Col('comment', about="What the change said about itself."),
    ], "Each saved change to the books: one or more records at once. Empty if the history was left out."),
    Sheet('history.csv', None, [
        Col('revision', how='row', to='revisions.csv'),
        Col('record_file', about="Which file the record is in."),
        Col('record_id', about="The record's id in that file."),
        Col('read_as', about="How the record read then."),
        Col('format', about="How the stored row is written (json)."),
        Col('data', about="The record as it was then, exactly as stored: row numbers in it are this lnldb's own, "
                          "and the import points them at the rows it made."),
    ], "Each record's past versions, oldest first, one row per record per revision."),
]

BY_NAME = {sheet.name: sheet for sheet in SHEETS}
BY_MODEL = {sheet.model: sheet for sheet in SHEETS if sheet.model is not None}

#: Fields that are in no column, each with why. A new field goes in a sheet or here.
LEFT_OUT = {
    ('ProjectTag', 'lft'): "the project tree's own bookkeeping, rebuilt on import",
    ('ProjectTag', 'rght'): "the project tree's own bookkeeping, rebuilt on import",
    ('ProjectTag', 'tree_id'): "the project tree's own bookkeeping, rebuilt on import",
    ('ProjectTag', 'level'): "the project tree's own bookkeeping, rebuilt on import",
    ('BooksTransfer', '*'): "the log of exports and imports belongs to each database",
    ('KeptReport', '*'): "copies of what the reports said, which no figure is worked out from",
}

#: The files in the zip besides the sheets.
README, MANIFEST, TOTALS, FILES = 'README.txt', 'manifest.json', 'totals.csv', 'files/'
TOTALS_COLUMNS = ['figure', 'of', 'value']

#: The figures in totals.csv that add the entries up three ways (``of`` is a fund's slug, a funding request line's id
#: in the file, or a fiscal year), and the start of the one for a year's Balances (``balances FY2027``).
BY_FUND, BY_LINE, BY_YEAR = 'entries by fund', 'entries by funding request line', 'entries by fiscal year'
BALANCES = 'balances FY'


def entry_figures(by_fund, by_line, by_year):
    """The rows of totals.csv that add the entries up, from each sum as ``{of: amount}``. The export writes these and the
    import works them out again from what it loaded."""
    return [(figure, str(of), encode(None, total))
            for figure, sums in ((BY_FUND, by_fund), (BY_LINE, by_line), (BY_YEAR, by_year))
            for of, total in sorted(sums.items())]


def balance_figures(snapshot):
    """One year's Balances (``finance.balances.snapshot``) as ``[(of, value)]`` for totals.csv: each account's cash at
    both ends of the year and what is not filed, then each of its funds."""
    rows = []
    for code, figures in sorted(snapshot['accounts'].items()):
        rows += [('%s %s' % (code, what), figures[what] or '') for what in ('opening_cash', 'cash', 'unfiled')]
        rows += [('%s fund %s' % (code, fund), value or '') for fund, value in sorted(figures['funds'].items())]
    return rows


def file_sha256(fileobj):
    """The SHA-256 of a whole file open for reading, as hex. The file is left at its start."""
    fileobj.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: fileobj.read(1 << 20), b''):
        digest.update(chunk)
    fileobj.seek(0)
    return digest.hexdigest()


def encode(field, value):
    """
    A value as text in a cell: dates as ``YYYY-MM-DD``, times in UTC, money as a plain decimal (``-25.00``), ``true`` and
    ``false``, JSON as compact JSON, and an empty cell for no value. ``field`` is the model field it comes from, or None
    when the caller has none to give (a sum, a value from a model outside the sheet); a decimal then keeps the places it
    has.
    """
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(field, models.JSONField):
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    if isinstance(value, datetime.datetime):
        return value.astimezone(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        places = getattr(field, 'decimal_places', None)
        if places is not None:
            value = value.quantize(Decimal(1).scaleb(-places))
        return format(value, 'f')
    return str(value)


def decode(field, text):
    """What ``encode`` wrote, read back as the field holds it. An empty cell is '' for a text field that can't be null,
    and None for any other field. Raises ``ValueError``, ``KeyError`` or ``ArithmeticError`` for a cell that does not
    read, which includes a number that is not one (``NaN``) or is too large to keep."""
    if text == '':
        return None if field.null or not isinstance(field, (models.CharField, models.TextField)) else ''
    if isinstance(field, models.BooleanField):
        return {'true': True, 'false': False}[text]
    if isinstance(field, models.JSONField):
        return json.loads(text)
    if isinstance(field, models.DateTimeField):
        value = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
        # The file's times are in UTC, so one typed in without a zone is too. Django would take it as local time.
        return value if value.tzinfo is not None else value.replace(tzinfo=datetime.timezone.utc)
    if isinstance(field, models.DateField):
        return datetime.date.fromisoformat(text)
    if isinstance(field, models.DecimalField):
        value = Decimal(text)
        if not value.is_finite():
            raise ValueError(text)
        return value
    if isinstance(field, (models.IntegerField, models.AutoField)):
        value = int(text)
        if abs(value) >= 1 << 63:  # more than any database keeps, and SQLite stops at it
            raise ValueError(text)
        return value
    return text
