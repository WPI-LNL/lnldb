"""devdata's books (``data/devdata.py``): a year and a bit of invented Workday lines, read by the importer as an
upload is and settled into entries, a funding request and the year's budget, a purchase order and its encumbrance,
last fiscal year closed, and bills for the sample events. Every amount, supplier and memo is invented.

Two lines are left unsettled, so the queue has work in it."""
import csv
import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType

from finance import balances
from finance.importers import import_workday_export
from finance.models import (BalanceCheckpoint, Billing, BudgetCategory, ColumnAlias, FiscalYearClose, FRLineItem,
                            FundingKind, FundingRequest, FundSource, FundTransfer, MultiBilling, MultiBillingCharge,
                            NoBillNeeded, ParsedTransaction, PartitionCode, ProjectTag, RevenueSource, RuleOverride,
                            SpendCategory, SpendingTarget, TransactionStatus, WorkdayTransaction, current_fiscal_year,
                            fiscal_year_bounds)
from finance.purchase_orders.applying import _po_encumbrance, save_purchase_orders
from finance.purchase_orders.reading import read_purchase_orders

SOURCE = 'devdata-journal.csv'
EVENT_SIDE, PROJECTION_SIDE = '226-AG Lens & Light Club', '315-AG Projection'

#: The journal lines: a key the entry below names it by, days before today, the amount (below zero is money out),
#: the supplier, the memo, Workday's spend category and the account.
LINES = (
    ('budget', 330, '5000.00', '', 'SGA budget deposit', '', EVENT_SIDE),
    ('mandatory', 320, '2000.00', '', 'SGA mandatory transfer', '', PROJECTION_SIDE),
    ('tape', 300, '-245.60', 'Sample Stage Supply', 'Gaff tape and gel restock, consumables', 'Supplies', EVENT_SIDE),
    ('tape-credit', 280, '45.00', 'Sample Stage Supply', 'Gaff tape returned, consumables', 'Supplies', EVENT_SIDE),
    ('mic', 250, '-1200.00', 'Sample Audio Co', 'Wireless mic receiver, equipment', 'Audio Visual Equipment',
     EVENT_SIDE),
    ('license', 200, '-89.99', 'Sample Software Inc', 'Lighting console license, software (4501)', 'Software',
     EVENT_SIDE),
    ('reimbursed', 150, '1200.00', '', 'SGA reimbursement', '', EVENT_SIDE),
    ('food', 120, '-60.00', 'Sample Pizza', 'Training night food, food', 'Food', EVENT_SIDE),
    ('donation', 100, '150.00', '', 'Donation from an alum', '', EVENT_SIDE),
    ('film', 90, '-400.00', 'Sample Film Distributor', 'Showing rights, film rights', 'Audio Visual Equipment',
     PROJECTION_SIDE),
    ('multibill', 80, '300.00', '', 'Sample Theater Guild concert series payment', '', EVENT_SIDE),
    ('paid', 50, '450.00', '', 'Sample Admissions Office open house payment', '', EVENT_SIDE),
    ('haze', 40, '-80.00', 'Sample Rentals', 'Hired haze machine, Sample Charity Gala', 'Rentals', EVENT_SIDE),
    ('repair', 10, '-500.00', 'Sample Lighting Supply', 'LED par repair, repairs', 'Repairs', EVENT_SIDE),
    ('cables', 5, '-120.00', 'Sample Stage Supply', 'XLR cables, consumables', 'Supplies', EVENT_SIDE),
)
UNSETTLED = ('repair', 'cables')

PO_HEADERS = ('Purchase Order', 'PO Line', 'Item Description', 'PO Status', 'Document Date', 'Supplier',
              'Extended Amount', 'Obligation Amount', 'Obligation Amount Remaining', 'Line Memo', 'Spend Category',
              'Total PO Amount')


def journal(made, user):
    """The journal lines, read as an upload of a Workday export is. A second run reads nothing: the dates move with
    today, so the same file would be new lines."""
    if not WorkdayTransaction.objects.filter(source_file=SOURCE).exists():
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(('Accounting Date', 'Credit Minus Debit', 'Operational Transaction', 'Supplier',
                         'Journal Line Memo', 'Spend Category', 'Student Organization'))
        for number, (key, days, amount, supplier, memo, category, account) in enumerate(LINES):
            writer.writerow(((made.today - timedelta(days=days)).strftime('%m/%d/%Y'), amount,
                             journal_number(number), supplier, memo, category, account))
        import_workday_export(io.BytesIO(out.getvalue().encode()), user=user, filename=SOURCE)
    keys = {journal_number(number): line[0] for number, line in enumerate(LINES)}
    return {keys[line.operational_transaction]: line
            for line in WorkdayTransaction.objects.filter(source_file=SOURCE)}


def journal_number(number):
    """Workday's number for a journal line, which the ledger shows as the payee of a line with no supplier."""
    return 'JE-%07d' % (9000001 + number)


def funding(made):
    """The year's budget, with a category and a line, and a funding request with one line."""
    year = current_fiscal_year()
    budget, _ = FundingRequest.objects.get_or_create(
        kind=FundingKind.BUDGET, fiscal_year=year, name='FY%02d Budget' % (year % 100),
        defaults={'date_approved': made.today - timedelta(days=340), 'notes': 'Invented for development.'})
    category, _ = BudgetCategory.objects.get_or_create(funding_request=budget, name='Software')
    budget_line, _ = FRLineItem.objects.get_or_create(funding_request=budget, number='4501', defaults=dict(
        name='Console licenses', amount_requested=Decimal(300), amount_awarded=Decimal(250), category=category,
        lnl_spend_category=SpendCategory.objects.get(slug='software'), undergraduates=40))
    request, _ = FundingRequest.objects.get_or_create(
        reference='A.%02d.01' % (year % 100), defaults=dict(
            kind=FundingKind.REQUEST, fiscal_year=year, name='Sample wireless microphones',
            date_submitted=made.today - timedelta(days=280), date_approved=made.today - timedelta(days=270)))
    request_line, _ = FRLineItem.objects.get_or_create(funding_request=request, name='Wireless mic receiver',
                                                       defaults=dict(amount_requested=Decimal(1200),
                                                                     amount_awarded=Decimal(1200),
                                                                     lnl_spend_category=SpendCategory.objects.get(
                                                                         slug='equipment_noncapital')))
    return budget, budget_line, request, request_line


def settle(lines, made, budget, budget_line, request, request_line, tag):
    """One settled entry for each journal line but the two left for the queue, as a person settling them would."""
    fund = {source.slug: source for source in FundSource.objects.all()}
    source = {revenue.slug: revenue for revenue in RevenueSource.objects.all()}
    category = {spend.slug: spend for spend in SpendCategory.objects.all()}
    bill = Billing.objects.filter(event=made.events['Sample Open House']).first()
    routing = {
        'budget': dict(fund_source=fund['sga_budget'], non_event_revenue_type=source['sga_baseline'],
                       funding_request=budget),
        'mandatory': dict(fund_source=fund['sga_mandatory'], non_event_revenue_type=source['sga_mandatory']),
        'tape': dict(fund_source=fund['legacy'], lnl_spend_category=category['consumables']),
        'mic': dict(fund_source=fund['sga_fr'], fr_line_target=request_line),
        'license': dict(fund_source=fund['sga_budget'], fr_line_target=budget_line),
        'reimbursed': dict(fund_source=fund['sga_fr'], non_event_revenue_type=source['sga_fr_reimbursement'],
                           funding_request=request),
        'food': dict(fund_source=fund['legacy'], lnl_spend_category=category['food']),
        'donation': dict(fund_source=fund['legacy'], non_event_revenue_type=source['donations']),
        'film': dict(fund_source=fund['sga_mandatory'], lnl_spend_category=category['film_rights'], project_tag=tag),
        'multibill': dict(fund_source=fund['legacy'],
                          linked_multibill=MultiBilling.objects.filter(name=MULTIBILL).first()),
        'paid': dict(fund_source=fund['legacy'], linked_event=bill.event if bill else None),
        'haze': dict(fund_source=fund['legacy'], linked_event=made.events['Sample Charity Gala'],
                     lnl_spend_category=category['event_subrental']),
    }
    for key, values in routing.items():
        line = lines[key]
        if not line.slices.exists():
            entry = ParsedTransaction(parent_transaction=line, amount=line.net_amount, description=line.memo,
                                      status=TransactionStatus.SETTLED, effective_date=line.accounting_date,
                                      created_by=made.people['superuser'], **values)
            entry.full_clean()
            entry.save()
    tape = lines['tape'].slices.first()
    credit = lines['tape-credit']
    if not credit.slices.exists():
        refund = ParsedTransaction(parent_transaction=credit, amount=credit.net_amount, description=credit.memo,
                                   status=TransactionStatus.SETTLED, effective_date=credit.accounting_date,
                                   refund_of=tape, created_by=made.people['superuser'])
        refund.full_clean()
        refund.save()
    film = lines['film'].slices.first()
    RuleOverride.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(ParsedTransaction), object_id=film.pk,
        rule='partition-crossed', defaults=dict(
            message='Counted on the other side from its account.', reason='Bought for Projection on purpose.',
            created_by=made.people['superuser']))


def purchase_order(made):
    """A purchase order of two lines, read as an upload of Workday's report is, and its encumbrance, open on the line
    the repair will be charged to."""
    number = 'PO-9000001'
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(PO_HEADERS)
    day = (made.today - timedelta(days=30)).strftime('%m/%d/%Y')
    for line, item, amount in ((1, 'LED par repair', '500.00'), (2, 'Replacement lens', '150.00')):
        writer.writerow((number, '%s - Line %d' % (number, line), item, 'Issued', day, 'Sample Lighting Supply',
                         amount, amount, amount, '%s, repairs' % item, 'Repairs', '650.00'))
    saved = save_purchase_orders(read_purchase_orders(io.BytesIO(out.getvalue().encode()), 'devdata-po.csv'),
                                 user=made.people['superuser'])
    order = saved[(number, 1)].purchase_order
    encumbrance = _po_encumbrance(order, made.people['superuser'])
    for po_line in saved.values():
        if not encumbrance.lines.filter(po_line=po_line).exists():
            ParsedTransaction.objects.create(
                encumbrance=encumbrance, po_line=po_line, amount=-po_line.obligation, description=po_line.item,
                status=TransactionStatus.PENDING, effective_date=order.document_date,
                fund_source=FundSource.objects.get(slug='legacy'),
                lnl_spend_category=SpendCategory.objects.get(slug='repairs'), created_by=made.people['superuser'])


MULTIBILL = 'Sample concert series'


def bills(made):
    """Bills for the sample events reviewed for billing: one waiting on the reviewed event, a paid one on a closed
    event, a paid multi-bill for the concert series, and the test event marked as needing none."""
    events = made.events
    for name, paid_days in (('Sample Charity Gala', None), ('Sample Open House', 50)):
        event = events[name]
        if not event.billings.exists():
            Billing.objects.create(event=event, amount=Decimal(450), date_billed=made.today - timedelta(days=70),
                                   date_paid=made.today - timedelta(days=paid_days) if paid_days else None,
                                   sent_on=made.today - timedelta(days=69), sent_note='Emailed')
    multibill = MultiBilling.objects.filter(name=MULTIBILL).first()
    if multibill is None:
        multibill = MultiBilling.objects.create(
            name=MULTIBILL, org=made.clients['Sample Theater Guild'], amount=Decimal(300),
            date_billed=made.today - timedelta(days=85), date_paid=made.today - timedelta(days=80))
        multibill.events.set([events['Sample Fall Concert']])
        MultiBillingCharge.objects.create(multibilling=multibill, description='Extra rehearsal', quantity=1,
                                          unit_price=Decimal(50))
    NoBillNeeded.objects.get_or_create(event=events['Sample Lighting Test'], defaults=dict(
        reason=NoBillNeeded.NOT_APPLICABLE, decided_by=made.people['superuser']))


def year_end(made):
    """Last fiscal year closed, as the Balances page closes one, with Workday's balance on its last day, and a
    transfer this year."""
    last = current_fiscal_year() - 1
    account = PartitionCode.objects.get(code='226-AG')
    if not FiscalYearClose.objects.filter(fiscal_year=last).exists():
        close = FiscalYearClose.objects.create(fiscal_year=last, closed_by=made.people['superuser'],
                                               notes='Invented for development.')
        for code, balance in (('226-AG', '4000.00'), ('315-AG', '1500.00')):
            BalanceCheckpoint.objects.get_or_create(
                account=PartitionCode.objects.get(code=code), as_of=fiscal_year_bounds(last)[1], defaults=dict(
                    balance=Decimal(balance), entered_by=made.people['superuser'], note='Entered when closing'))
        close.snapshot = balances.snapshot(balances.statement(last))
        close.save()
    FundTransfer.objects.get_or_create(
        account=account, description='Covering the console licenses from Legacy', defaults=dict(
            date=made.today - timedelta(days=20), amount=Decimal(25), from_fund=FundSource.objects.get(slug='legacy'),
            to_fund=FundSource.objects.get(slug='sga_budget'), created_by=made.people['superuser']))


def make(made):
    user = made.people['superuser']
    budget, budget_line, request, request_line = funding(made)
    project, _ = ProjectTag.objects.get_or_create(name='Sample projector upgrade', parent=None,
                                                  defaults={'is_projection': True})
    tag, _ = ProjectTag.objects.get_or_create(name='Sample lens kit', parent=project, defaults={'is_projection': True})
    bills(made)
    purchase_order(made)
    settle(journal(made, user), made, budget, budget_line, request, request_line, tag)
    year_end(made)
    SpendingTarget.objects.get_or_create(fiscal_year=current_fiscal_year(),
                                         spend_category=SpendCategory.objects.get(slug='consumables'),
                                         defaults={'amount': Decimal(1500), 'note': 'Invented for development.'})
    ColumnAlias.objects.get_or_create(alias='Net Amount (Credit - Debit)',
                                      defaults={'canonical': 'credit_minus_debit', 'notes': 'An invented spelling.'})
