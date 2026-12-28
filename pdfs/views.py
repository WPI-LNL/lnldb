"""PDFs: event workorders, estimates, quotes and bills, and the projectionist list.

Two engines draw them. xhtml2pdf draws workorders, the projectionist list and old-style bills. WeasyPrint draws bills
on the new discount system (the 2025 invoice), the first page of a group's estimate or quote, and finance's multi-bills
through ``write_weasyprint_pdf``. An event's estimate or quote is drawn like its bill, on the same engine. Most tests
mock WeasyPrint, which needs cairo and pango; two of this app's own draw with it, and pass only where it works (CI).
"""
import datetime
import decimal
import mimetypes
import os
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.staticfiles import finders
from django.core.exceptions import BadRequest, PermissionDenied, SuspiciousFileOperation
from django.db.models import prefetch_related_objects
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.text import slugify

from xhtml2pdf import pisa
from xhtml2pdf.config.resources import ResourceAccessPolicy
from weasyprint import HTML, CSS
try:
    from weasyprint.text.fonts import FontConfiguration
except ModuleNotFoundError:
    from weasyprint.fonts import FontConfiguration
from pypdf import PdfWriter

from events import crew, pricing
from events.models import BaseEvent, Event2019, EventRules, Quote, rows_of, with_2012
from events.visibility import can_view
from helpers.challenges import still_here
from helpers.util import row_ids
from projection.models import ALUMNI, PITLevel, Projectionist, grid_levels, holding


#: The most events the pages that draw several in one PDF take at once. The event list shows 40 to a page.
MOST_AT_ONCE = 50


def _static_file(uri):
    """Where the static file behind an address is on this machine, or '' when there isn't one."""
    surl = settings.STATIC_URL
    sroot = settings.STATIC_ROOT

    if not (surl and uri.startswith(surl)):
        return ''
    search_url = uri.replace(surl, "", 1)
    try:
        found = finders.find(search_url)
    except SuspiciousFileOperation:  # ../ and the like
        return ''

    path = os.path.realpath(found or os.path.join(sroot, search_url))
    # finders.find looks only in the static folders, the apps' own included; joining a path by hand can climb out of one
    inside = bool(sroot) and path.startswith(os.path.realpath(sroot) + os.sep)
    return path if (found or inside) and os.path.isfile(path) else ''


def link_callback(uri, rel):
    """Where the file behind an address in a PDF's HTML is on this machine, for xhtml2pdf. Only the site's own static
    files are drawn: people put links in what they type, and a PDF can't ask who may see an uploaded file. Anything else
    gets an empty address, which leaves the picture out: xhtml2pdf needs an answer to leave it out."""
    return _static_file(uri) or 'data:,'


def url_fetcher(url):
    """Lets WeasyPrint read the site's static files (``file://`` URLs) and nothing from the internet. It says what
    kind of file each is: without that, WeasyPrint 52 hands a PNG to GDK-Pixbuf, which most Macs and some servers don't
    have, and the logo is left out."""
    if url.startswith("file://"):
        path = _static_file(url[7:])
        if not path:
            raise Exception('%s is not a static file of this site' % url)
        return {'file_obj': open(path, 'rb'), 'mime_type': mimetypes.guess_type(path)[0]}
    else:
        raise Exception('Non-local files are not implemented for safety reasons')


def _xhtml2pdf(html):
    """HTML drawn as a PDF with xhtml2pdf, in a ``BytesIO``."""
    pdf_file = BytesIO()
    # Named, because by default it reads only files under the folder the site was started from, and a picture is left out
    static = ResourceAccessPolicy(allow_remote=False, base_dir=Path(settings.STATIC_ROOT),
                                  extra_roots=tuple(map(Path, settings.STATICFILES_DIRS)))
    pisa.CreatePDF(html, dest=pdf_file, link_callback=link_callback, resource_policy=static)
    return pdf_file


def generate_pdf(context, template, request):
    """Render a template to a PDF response with xhtml2pdf. ``?raw=1`` returns the HTML instead, for checking the
    layout in a browser."""
    html = render_to_string(template, context=context, request=request)

    if request.GET.get('raw'):
        return HttpResponse(html)

    return HttpResponse(_xhtml2pdf(html).getvalue(), content_type='application/pdf')


def workorders_data(events):
    """``get_category_data`` for several events, with everything their workorders draw loaded at once."""
    events = with_2012(events)
    prefetch_related_objects(
        events, 'location__building', 'contact', 'org__user_in_charge', 'attachments__for_service', 'pull_list__source',
        'occurrences__location', 'positions__person', 'positions__areas__category', 'extrainstance_set__extra__category',
        'serviceinstance_set__service__category', 'serviceinstance_set__answers__prompt')
    return [get_category_data(event) for event in events]


def get_category_data(event):
    """What an event's PDF draws: its services grouped by category, whether it has a crew sheet, and its pull list by
    place."""
    is_event2019 = isinstance(event, Event2019)
    event_data = {
        'event': event,
        'is_event2019': is_event2019,
        'has_crew_sheet': any(rows.exists() for rows in (event.positions, event.occurrences, event.pull_list)),
        'pull_places': crew.pull_list_by_place(event),
    }
    if is_event2019:
        attached = {service.pk for attachment in event.attachments.all() for service in attachment.for_service.all()}
        event_data['categories_data'] = [{'category': category, 'serviceinstances_data': [
            {'serviceinstance': line, 'attachment': line.service_id in attached}
            for line in event.serviceinstance_set.all() if line.service.category_id == category.pk]}
            for category in crew.booked(event)]
    return event_data


def _category_shares(categories, of):
    """What each discount or fee comes to in each category, by the category's id: ``of`` is the event's
    ``get_discount_values`` or ``get_fee_values``. Each category's part is rounded down to the cent on its own, which can
    leave the parts a cent or two short of what the event is charged for the whole, so those cents go to the categories
    with the most of it and the bill's parts add up to its grand total."""
    shares = {category.pk: of(category=category) for category in categories}
    for key, whole in of().items():
        holding = sorted((pk for pk in shares if key in shares[pk]), key=lambda pk: -shares[pk][key])
        short = int((whole - sum(shares[pk][key] for pk in holding)) * 100)
        for pk in holding[:max(short, 0)]:
            shares[pk][key] += decimal.Decimal('0.01')
    return shares


def get_quote_data(event, document=None, by=None):
    """What a quote or bill template needs: the event, and its services, extras, discounts and fees by category
    (new discount system) or its extras by category (old). ``EventRules`` says how long a quote is good for and what it
    says under the total. ``by`` is the officer who made it, printed beside the date."""
    is_event2019, rules = isinstance(event, Event2019), EventRules.load()
    pricing.load([event])  # drawing it only reads the prices
    services, extras = {}, {}
    for line in rows_of(event.serviceinstance_set, 'service__category'):
        services.setdefault(line.priced_category.pk, []).append(line)
    for line in rows_of(event.extrainstance_set, 'extra__category'):
        extras.setdefault(line.priced_category.pk, []).append(line)
    # Only a category with a line is printed, so the lines' own categories are all of them, in the order lists use
    categories = sorted({category.pk: category for category in [
        *(line.priced_category for lines in services.values() for line in lines),
        *(line.priced_category for lines in extras.values() for line in lines)]}.values(),
        key=lambda category: (category.order, category.name, category.pk))
    event_data = {
        'event': event,
        'extras': {},
        'categories': [],
        'is_event2019': is_event2019,
        'document': document or document_word(event),
        'made_by': by,
        'expiry_date': timezone.now() + datetime.timedelta(days=rules.quote_days),
        'quote_note': rules.quote_note,
    }
    if is_event2019 and event.uses_new_discounts:
        discounts = _category_shares(categories, event.get_discount_values)
        fees = _category_shares(categories, event.get_fee_values)
        # Every one of ``categories`` has a line: they were gathered from the lines.
        for category in categories:
            lines = sum(line.cost for line in services.get(category.pk, [])) + sum(
                line.totalcost for line in extras.get(category.pk, []))
            event_data['categories'].append({
                'category': category,
                'service_instances': services.get(category.pk, []),
                'extra_instances': extras.get(category.pk, []),
                'discounts': discounts[category.pk],
                'fees': fees[category.pk],
                'total': lines - sum(discounts[category.pk].values()) + sum(fees[category.pk].values())
            })
    else:
        event_data['extras'] = {cat: extras[cat.pk] for cat in categories if cat.pk in extras}
    return event_data


@login_required
@permission_required("projection.view_pits", raise_exception=True)
def generate_projection_pdf(request):
    """The projectionist list as a PDF: those with no license in a grid of their PIT levels, then the licensed and the
    alumni by name, in the order the pages list them."""
    from projection.views import BY_NAME  # here, because that module's imports lead back to this one
    # The list prints each person's name and levels, and who is an alum, so all come with the rows
    people = Projectionist.objects.select_related('user').prefetch_related(
        'pitinstances__pit_level', 'user__groups').order_by(*BY_NAME)
    current = people.filter(still_here('user__'))  # as on the grid; alumni stay listed
    licensed = holding(current, PITLevel.Purpose.LICENSE)
    data = {'now': datetime.datetime.now(timezone.get_current_timezone()), 'levels': grid_levels(),
            'unlicensed_users': current.exclude(pk__in=licensed.values('pk')),
            'licensed_users': licensed.exclude(ALUMNI),
            'alumni_users': holding(people, *PITLevel.Purpose).filter(ALUMNI)}
    return generate_pdf(data, 'pdf_templates/projection.html', request)


def check_can_view_workorder(user, event):
    """Refuse (403) anyone who may not see this event's workorder: it shows what the event's page shows, so a hidden
    event's needs ``view_hidden_event`` or a tie to it too (``events.visibility.can_view``)."""
    if not user.has_perm('events.view_event_reports', event) or not can_view(user, event):
        raise PermissionDenied


def check_can_view_bill(user, event):
    """Refuse (403) anyone who may not see this event, or its bill. Before approval that takes ``events.bill_event`` too."""
    if not user.has_perm('events.view_event_billing', event) or not can_view(user, event):
        raise PermissionDenied
    if not event.approved and not user.has_perm('events.bill_event', event):
        raise PermissionDenied


def get_events_or_404(ids):
    """The events in a comma-separated list of IDs, by start time. IDs that match nothing are skipped; if none
    match, 404. More than ``MOST_AT_ONCE`` are refused (400)."""
    ids = set(ids.split(','))
    if len(ids) > MOST_AT_ONCE:
        raise BadRequest("Pick %d events or fewer." % MOST_AT_ONCE)
    events = list(BaseEvent.objects.filter(pk__in=row_ids(ids)).order_by('datetime_start'))
    if not events:
        raise Http404("Could not find any matching events.")
    return events


@login_required
def generate_event_pdf(request, id):
    """An event's workorder as a PDF, for the crew: a page for each category of service with its details and requests, then
    one with the schedule, who does what and the pull list, if it has any."""
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view_workorder(request.user, event)
    data = {'events_data': workorders_data([event])}

    resp = generate_pdf(data, 'pdf_templates/events.html', request)
    resp['Content-Disposition'] = 'inline; filename="%s.pdf"' % slugify(event.event_name)
    return resp


def document_word(event, estimate=False):
    """The word in the corner of an event's bill: INVOICE once it is reviewed, and before that QUOTE, or ESTIMATE when
    that was asked for."""
    if event.reviewed:
        return 'INVOICE'
    return 'ESTIMATE' if estimate else 'QUOTE'


def _event_html(event, document=None, request=None, by=None):
    """An event's quote, estimate or invoice as HTML. Events on the new discount system use the 2025 template; older ones
    the old template."""
    new = isinstance(event, Event2019) and event.uses_new_discounts
    return render_to_string('pdf_templates/bill-itemized%s.html' % ('-2025' if new else ''),
                            context=get_quote_data(event, document, by), request=request)


def _event_pdf(event, document=None, request=None, by=None):
    """The same as a PDF, in a ``BytesIO``, drawn with the tool each template was made for."""
    return _draw(event, _event_html(event, document, request, by))


def _draw(event, html):
    if isinstance(event, Event2019) and event.uses_new_discounts:
        pdf_file = BytesIO()
        write_weasyprint_pdf(html, pdf_file)
        return pdf_file
    return _xhtml2pdf(html)


def draw_document(about, kind, preview=False, by=None):
    """An estimate or a quote for an event or a group, as bytes (``events/documents.py`` makes and keeps it). A group's is
    a page listing its events and their total, then each event's own pages. A preview says so in its corner. ``by`` is
    who is making it."""
    from events.documents import events_of, total_of

    word = ('PREVIEW: ' if preview else '') + kind.upper()
    if isinstance(about, BaseEvent):
        return _event_pdf(about, word, by=by).getvalue()
    events = events_of(about)
    pricing.load(events)
    html = render_to_string('pdf_templates/group-document.html', {
        'group': about, 'document': word, 'events': events, 'total': total_of(about),
        'quote_note': EventRules.load().group_quote_note})
    writer = PdfWriter()
    writer.append(write_weasyprint_pdf(html, BytesIO()))
    for event in events:
        writer.append(_event_pdf(event, word, by=by))
    joined = BytesIO()
    writer.write(joined)
    return joined.getvalue()


def sent_to_client(user, event):
    """The latest document a client was sent for an event, which is what they read before it is reviewed rather than a
    price LNL hasn't sent. None for whoever can see every event's billing or may not see this one's, once it is reviewed,
    and when nothing was."""
    if event.reviewed or user.has_perm('events.view_event_billing') \
            or not user.has_perm('events.view_event_billing', event):
        return None
    from events.documents import history
    from events.views.documents import can_read
    sent = [document for document in history(event) if document.counts]
    # A group's is only for those on every event in it, so one of their own comes first
    return next((document for document in sent if can_read(user, document)), sent[0] if sent else None)


@login_required
def generate_event_bill_pdf(request, event):
    """An event's quote (before review) or invoice (after), drawn as it stands now. Nothing is kept: what LNL makes for
    a client is a ``Document``. ``?estimate=1`` prints ESTIMATE in the quote's corner, and ``?raw=1`` gives the HTML.
    Before review, a client gets the latest document made, if there is one, so nobody reads a price LNL hasn't given."""
    event = get_object_or_404(BaseEvent, pk=event)
    sent = sent_to_client(request.user, event)
    if sent is not None:
        return HttpResponseRedirect(sent.private_file_url())
    check_can_view_bill(request.user, event)
    word = document_word(event, estimate=bool(request.GET.get('estimate')))
    # A client reading their own quote didn't make it, so only an officer's name is printed
    by = request.user if request.user.has_perm('events.view_event_billing') else None
    html = _event_html(event, word, request, by)
    if request.GET.get('raw'):
        return HttpResponse(html)
    resp = HttpResponse(_draw(event, html).getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="%s-%s.pdf"' % (
        slugify(event.event_name), 'bill' if word == 'INVOICE' else word.lower())
    return resp


def write_weasyprint_pdf(html, pdf_file):
    """
    Draw ``html`` into ``pdf_file`` with WeasyPrint, in the 2025 invoice's font.
    Finance's multi-bill invoice uses it too.
    """
    font_config = FontConfiguration()
    font_string = """
        @font-face {
            font-family: 'Helvetica-Neue';
            src: url('file:///static/fonts/HelveticaNeue.ttf');
        }

        @font-face {
            font-family: 'Helvetica-Neue';
            src: url('file:///static/fonts/HelveticaNeueBold.ttf');
            font-weight: bold;
        }

        @font-face {
            font-family: 'Helvetica-Neue';
            src: url('file:///static/fonts/HelveticaNeueItalic.ttf');
            font-style: italic;
        }

        @font-face {
            font-family: 'Helvetica-Neue';
            src: url('file:///static/fonts/HelveticaNeueBoldItalic.ttf');
            font-weight: bold;
            font-style: italic;
        }
        """
    HTML(string=html, url_fetcher=url_fetcher, base_url="/").write_pdf(
        pdf_file,
        stylesheets=[CSS(string=font_string, font_config=font_config, url_fetcher=url_fetcher)],
        font_config=font_config)
    return pdf_file


@login_required
def view_quote(request, id):
    """A quote or invoice saved before documents were, as it was when it was made."""
    quote = get_object_or_404(Quote, pk=id)
    if not request.user.has_perm('events.view_event_billing', quote.event) or not can_view(request.user, quote.event):
        raise PermissionDenied
    if request.GET.get('raw'):
        return HttpResponse(quote.html)
    resp = HttpResponse(_draw(quote.event, quote.html).getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="%s-%s.pdf"' % (
        slugify(quote.event.event_name), 'bill' if quote.is_invoice else 'quote')
    return resp


def load_bills(events):
    """Load at once what these events' bills print, for whoever draws several in one PDF."""
    pricing.load(events)
    prefetch_related_objects(events, 'kind', 'location__building', 'contact', 'org')


def generate_event_bill_pdf_standalone(event, request=None, return_stream=False):
    """An event's bill as PDF bytes, without a response."""
    pdf_file = _event_pdf(event, request=request)
    return pdf_file if return_stream else pdf_file.getvalue()


def generate_pdfs_standalone(ids=None):
    """The workorder PDF of one or more events as bytes, to attach to an email."""
    data = {'events_data': workorders_data(BaseEvent.objects.filter(pk__in=ids or []))}
    return _xhtml2pdf(render_to_string('pdf_templates/events.html', context=data)).getvalue()


@login_required
def generate_event_pdf_multi(request, ids=None):
    """Workorders for several events in one PDF (``ids`` is a comma-separated list).

    Each event needs the permission its own workorder needs, and one refusal refuses them all.
    """
    if not ids:
        return HttpResponse("Should probably give some ids to return pdfs for.")
    events = get_events_or_404(ids)
    for event in events:
        check_can_view_workorder(request.user, event)

    data = {'events_data': workorders_data(events)}

    resp = generate_pdf(data, 'pdf_templates/events.html', request)
    resp['Content-Disposition'] = 'inline; filename="events.pdf"'
    return resp


@login_required
def generate_event_bill_pdf_multi(request, ids=None):
    """Bills for several events in one PDF.

    Each event needs the permission its own bill needs, and one refusal refuses them all. A client gets the latest
    document they were sent for an event that isn't reviewed yet, as on its own page (``sent_to_client``), once the
    event is approved: before that this page refuses them, where the event's own page hands the document over.
    """
    if not ids:
        return HttpResponse("Should probably give some ids to return pdfs for.")
    events = get_events_or_404(ids)
    for event in events:
        check_can_view_bill(request.user, event)
    load_bills(events)

    from events.views.documents import can_read  # here, because that module's imports lead back to this one
    writer, added = PdfWriter(), set()
    for event in events:
        sent = sent_to_client(request.user, event)
        if sent is None:
            writer.append(generate_event_bill_pdf_standalone(event, request=request, return_stream=True))
        elif not can_read(request.user, sent):  # a group's document has a rule of its own
            raise PermissionDenied
        elif sent.pk not in added:  # a group's is one document for all of its events
            added.add(sent.pk)
            with sent.file.open('rb') as stored:
                writer.append(BytesIO(stored.read()))

    output_file = BytesIO()
    writer.write(output_file)

    resp = HttpResponse(output_file.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="multi-event-bill.pdf"'
    return resp
