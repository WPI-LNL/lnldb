"""
A multi-bill's invoice: what it draws, what it comes to, and the PDF.

:func:`get_multibill_data` lays out the bill's events and its own charges
for ``site_tmpl/finance/multibill_invoice.html``, :func:`invoice_total` says
what the invoice comes to, and :func:`multibill_invoice_pdf` makes the PDF
(WeasyPrint for the bill's own page, pypdf to add each event's invoice). The
download and the email in :mod:`finance.views.billing` both come here, so
they give the client the same file.
"""
from io import BytesIO

from django.template.loader import render_to_string
from django.utils.text import slugify
from pypdf import PdfWriter

from finance.billing import sent_on
from finance.billing_forms import client_tally
from finance.models import ZERO, MultiBillingCharge, money
from pdfs.views import generate_event_bill_pdf_standalone, load_bills, write_weasyprint_pdf


def get_multibill_data(multibilling):
    """
    What the invoice draws: the bill and its clients, its events, and its own
    charges grouped the way the 2025 invoice groups an event's.

    A percentage fee or discount sits under the events it is a percentage of,
    as an event's sits under its services. Rentals carrying LNL's fee come
    first, then one fee line for each rate, then the rest, as an event's
    rentals do. One-offs are the additional fees.
    """
    breakdown = multibilling.breakdown()
    events = [row['event'] for row in breakdown['events']]
    orgs = []
    for event in events:
        for org in event.org.all():
            if org not in orgs:
                orgs.append(org)
    charges = {kind: [] for kind, _ in MultiBillingCharge.KIND_CHOICES}
    for row in breakdown['charges']:
        charges[row['charge'].kind].append(row)
    total_cost = invoice_total(multibilling, breakdown)
    adjustments = charges[MultiBillingCharge.PERCENT]
    rentals = charges[MultiBillingCharge.RENTAL]
    oneoffs = charges[MultiBillingCharge.ONE_OFF]
    rental_fees = {}
    for row in rentals:
        if row['charge'].rental_fee_percent:
            percent = row['charge'].rental_fee_percent
            rental_fees[percent] = rental_fees.get(percent, ZERO) + row['fee']
    return {
        'multibilling': multibilling, 'breakdown': breakdown, 'events': events, 'orgs': orgs,
        'billing_org': multibilling.org, 'orgs_differ': bool(orgs) and orgs != [multibilling.org],
        'mixed_clients': len(client_tally(events)) > 1,
        'has_sga_funded': any(getattr(event, 'is_sga_funded', False) for event in events),
        'first_start': events[0].datetime_start if events else None,
        'last_end': max(event.datetime_end for event in events) if events else None,
        'adjustments': adjustments,
        'events_subtotal': breakdown['events_total'] + sum((row['total'] for row in adjustments), ZERO),
        'rentals_with_fee': [row for row in rentals if row['charge'].rental_fee_percent],
        'rental_fees': sorted(rental_fees.items()),
        'rentals_without_fee': [row for row in rentals if not row['charge'].rental_fee_percent],
        'oneoffs': oneoffs,
        'oneoffs_total': sum((row['total'] for row in oneoffs), ZERO),
        'adjustment': total_cost - breakdown['total'],
        'total_cost': total_cost,
    }


def invoice_total(bill, breakdown):
    """
    What a multi-bill's invoice says it comes to.

    What the prices come to, until the client has it. From then on it is the
    saved amount: that is the figure the client was given, and what payments
    are matched against, so re-sending or re-downloading the invoice mustn't
    change it because an event's price moved. The Treasurer changes it with
    *Update the total*, while it is unpaid.
    """
    if bill.date_paid or sent_on(bill):
        return money(bill.amount)
    return breakdown['total']


def multibill_invoice_name(multibilling):
    """ The invoice's file name, the same for the download and the email: "fall-films-bill.pdf". """
    return '%s-bill.pdf' % slugify(multibilling.display_name)


def multibill_invoice_pdf(multibilling, request=None):
    """
    The invoice as PDF bytes: the bill's own page, followed (when the bill
    says so) by each event's invoice, earliest event first.

    Each event's invoice is the one it would get billed alone: the 2025 style,
    or the old style for an event priced before the 2025 pricelists.
    """
    data = get_multibill_data(multibilling)
    html = render_to_string('finance/multibill_invoice.html', data, request=request)
    invoice = write_weasyprint_pdf(html, BytesIO())
    if not multibilling.attach_event_invoices:
        return invoice.getvalue()
    writer = PdfWriter()
    writer.append(invoice)
    load_bills(data['events'])
    for event in data['events']:
        writer.append(generate_event_bill_pdf_standalone(event, request=request, return_stream=True))
    joined = BytesIO()
    writer.write(joined)
    return joined.getvalue()
