"""PDFs: event workorders, quotes and bills, and the projectionist list.

Two engines draw them. xhtml2pdf draws workorders, the projectionist list and old-style bills. WeasyPrint draws bills
on the new discount system (the 2025 invoice), and finance's multi-bills through ``write_weasyprint_pdf``. Local
tests mock WeasyPrint, which needs cairo and pango; CI runs it for real.
"""
import datetime
import mimetypes
import os
from io import BytesIO

from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.db.models import prefetch_related_objects
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.text import slugify

from xhtml2pdf import pisa
from weasyprint import HTML, CSS
try:
    from weasyprint.text.fonts import FontConfiguration
except ModuleNotFoundError:
    from weasyprint.fonts import FontConfiguration
from pypdf import PdfWriter

from events import crew, pricing
from events.models import Category, BaseEvent, Event2019, Quote, rows_of, with_2012
from events.visibility import can_view
from projection.models import PITLevel, Projectionist


def link_callback(uri, rel):
    """Where the file behind an address in a PDF's HTML is on this machine, for xhtml2pdf. Empty, which leaves the picture
    out, for anything that isn't one of the site's own static or media files: people put links in what they type."""
    surl = settings.STATIC_URL
    sroot = settings.STATIC_ROOT
    murl = settings.MEDIA_URL
    mroot = settings.MEDIA_ROOT
    found = None

    if murl and uri.startswith(murl):
        path = os.path.join(mroot, uri.replace(murl, ""))
    elif surl and uri.startswith(surl):
        search_url = uri.replace(surl, "", 1)
        try:
            found = finders.find(search_url)
            path = found or os.path.join(sroot, search_url)
        except SuspiciousFileOperation:  # ../ and the like
            return ''
    else:
        return ''

    path = os.path.realpath(path)
    # finders.find looks only in the static folders, the apps' own included; joining a path by hand can climb out of one
    inside = any(path.startswith(os.path.realpath(folder) + os.sep) for folder in (mroot, sroot) if folder)
    return path if (found or inside) and os.path.isfile(path) else ''


def url_fetcher(url):
    """Lets WeasyPrint read local static and media files (``file://`` URLs) and nothing from the internet. It says what
    kind of file each is: without that, WeasyPrint 52 hands a PNG to GDK-Pixbuf, which most Macs and some servers don't
    have, and the logo is left out."""
    if url.startswith("file://"):
        path = link_callback(url[7:], "")
        if not path:
            raise Exception('%s is not a static or media file of this site' % url)
        return {'file_obj': open(path, 'rb'), 'mime_type': mimetypes.guess_type(path)[0]}
    else:
        raise Exception('Non-local files are not implemented for safety reasons')


def generate_pdf(context, template, request):
    """Render a template to a PDF response with xhtml2pdf. ``?raw=1`` returns the HTML instead, for checking the
    layout in a browser."""
    html = render_to_string(template, context=context, request=request)

    if 'raw' in request.GET and bool(request.GET['raw']):
        return HttpResponse(html)

    pdf_file = BytesIO()
    pisa.CreatePDF(html, dest=pdf_file, link_callback=link_callback)

    return HttpResponse(pdf_file.getvalue(), content_type='application/pdf')


def workorders_data(events):
    """``get_category_data`` for several events, with everything their workorders draw loaded at once."""
    events = with_2012(events)
    prefetch_related_objects(
        events, 'location__building', 'contact', 'org__user_in_charge', 'attachments__for_service', 'pull_list__source',
        'occurrences__location', 'positions__person', 'positions__areas__category', 'extrainstance_set__extra__category',
        'serviceinstance_set__service__category', 'serviceinstance_set__answers__prompt')
    return [get_category_data(event) for event in events]


def get_category_data(event):
    """What an event's PDF draws: its services grouped by category, and whether it has a crew sheet and pull list."""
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


def get_quote_data(event, document=None):
    """What a quote or bill template needs: the event, and its services, extras, discounts and fees by category
    (new discount system) or its extras by category (old). A quote is good for 7 days."""
    is_event2019 = isinstance(event, Event2019)
    pricing.load([event])  # drawing it only reads the prices
    services, extras = {}, {}
    for line in rows_of(event.serviceinstance_set, 'service__category'):
        services.setdefault(line.service.category_id, []).append(line)
    for line in rows_of(event.extrainstance_set, 'extra__category'):
        extras.setdefault(line.extra.category_id, []).append(line)
    event_data = {
        'event': event,
        'extras': {},
        'categories': [],
        'is_event2019': is_event2019,
        'document': document or document_word(event),
        'expiry_date': timezone.now() + datetime.timedelta(days=7)
    }
    if is_event2019 and event.uses_new_discounts:
        for category in Category.objects.all():
            service_instances, extra_instances = services.get(category.pk, []), extras.get(category.pk, [])
            if service_instances or extra_instances:
                event_data['categories'].append({
                    'category': category,
                    'service_instances': service_instances,
                    'extra_instances': extra_instances,
                    'discounts': event.get_discount_values(category=category),
                    'fees': event.get_fee_values(category=category),
                    'total': event.category_subtotal(category)
                })
    else:
        event_data['extras'] = {cat: extras[cat.pk] for cat in Category.objects.all() if cat.pk in extras}
    return event_data


@login_required
@permission_required("projection.view_pits", raise_exception=True)
def generate_projection_pdf(request):
    """The projectionist list as a PDF: unlicensed, licensed and alumni projectionists, with their PIT levels."""
    data = {}
    levels = PITLevel.objects.exclude(name_short__in=['PP', 'L']).order_by('ordering')
    unlicensed_users = Projectionist.objects.exclude(pitinstances__pit_level__name_short__in=['L'])
    licensed_users = Projectionist.objects.filter(pitinstances__pit_level__name_short__in=['L']).exclude(
        user__groups__name="Alumni")
    alumni_users = Projectionist.objects.filter(pitinstances__pit_level__name_short__in=['PP', 'L']).filter(
        user__groups__name="Alumni").distinct()
    now = datetime.datetime.now(timezone.get_current_timezone())

    data['now'] = now
    data['unlicensed_users'] = unlicensed_users
    data['licensed_users'] = licensed_users
    data['alumni_users'] = alumni_users
    data['levels'] = levels

    html = render_to_string('pdf_templates/projection.html', context=data, request=request)
    if 'raw' in request.GET and bool(request.GET['raw']):
        return HttpResponse(html)
    pdf_file = BytesIO()
    pisa.CreatePDF(html, dest=pdf_file, link_callback=link_callback)

    return HttpResponse(pdf_file.getvalue(), content_type='application/pdf')


def check_can_view_workorder(user, event):
    """Refuse (403) anyone who may not see this event's workorder: it shows what the event's page shows, so a hidden
    event's needs ``view_hidden_event`` or a tie to it too (``events.visibility.can_view``)."""
    if not user.has_perm('events.view_event_reports', event) or not can_view(user, event):
        raise PermissionDenied


def check_can_view_bill(user, event):
    """Refuse (403) anyone who may not see this event's bill. Before approval that takes ``events.bill_event`` too."""
    if not user.has_perm('events.view_event_billing', event):
        raise PermissionDenied
    if not event.approved and not user.has_perm('events.bill_event', event):
        raise PermissionDenied


def get_events_or_404(ids):
    """The events in a comma-separated list of IDs, by start time. IDs that match nothing are skipped; if none
    match, 404."""
    events = list(BaseEvent.objects.filter(pk__in=ids.split(',')).order_by('datetime_start'))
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


def _event_html(event, document=None, request=None):
    """An event's quote, estimate or invoice as HTML. Events on the new discount system use the 2025 template; older ones
    the old template."""
    new = isinstance(event, Event2019) and event.uses_new_discounts
    return render_to_string('pdf_templates/bill-itemized%s.html' % ('-2025' if new else ''),
                            context=get_quote_data(event, document), request=request)


def _event_pdf(event, document=None, request=None):
    """The same as a PDF, in a ``BytesIO``, drawn with the tool each template was made for."""
    return _draw(event, _event_html(event, document, request))


def _draw(event, html):
    pdf_file = BytesIO()
    if isinstance(event, Event2019) and event.uses_new_discounts:
        write_weasyprint_pdf(html, pdf_file)
    else:
        pisa.CreatePDF(html, dest=pdf_file, link_callback=link_callback)
    return pdf_file


def draw_document(about, kind, preview=False):
    """An estimate or a quote for an event or a group, as bytes (``events/documents.py`` sends and keeps it). A group's is
    a page listing its events and their total, then each event's own pages. A preview says so in its corner."""
    from events.documents import events_of, total_of

    word = ('PREVIEW: ' if preview else '') + kind.upper()
    if isinstance(about, BaseEvent):
        return _event_pdf(about, word).getvalue()
    events = events_of(about)
    pricing.load(events)
    html = render_to_string('pdf_templates/group-document.html', {
        'group': about, 'document': word, 'events': events, 'total': total_of(about),
        'has_sga_funded': any(event.is_sga_funded for event in events)})
    writer = PdfWriter()
    writer.append(write_weasyprint_pdf(html, BytesIO()))
    for event in events:
        writer.append(_event_pdf(event, word))
    joined = BytesIO()
    writer.write(joined)
    return joined.getvalue()


@login_required
def generate_event_bill_pdf(request, event):
    """An event's quote (before review) or invoice (after), drawn as it stands now. Nothing is kept: what a client was
    sent is a ``Document``. ``?estimate=1`` prints ESTIMATE in the quote's corner, and ``?raw=1`` gives the HTML. Before
    review, a client gets the latest document they were sent, if there is one, so nobody reads a price LNL hasn't sent."""
    event = get_object_or_404(BaseEvent, pk=event)
    if not event.reviewed and not request.user.has_perm('events.view_event_billing') \
            and request.user.has_perm('events.view_event_billing', event):
        from events.documents import history
        sent = next((document for document in history(event) if document.counts), None)
        if sent is not None:
            return HttpResponseRedirect(sent.private_file_url())
    check_can_view_bill(request.user, event)
    word = document_word(event, estimate=bool(request.GET.get('estimate')))
    html = _event_html(event, word, request)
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
    if not request.user.has_perm('events.view_event_billing', quote.event):
        raise PermissionDenied
    if 'raw' in request.GET and bool(request.GET['raw']):
        return HttpResponse(quote.html)
    resp = HttpResponse(_draw(quote.event, quote.html).getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="%s-%s.pdf"' % (
        slugify(quote.event.event_name), 'bill' if quote.is_invoice else 'quote')
    return resp


def generate_event_bill_pdf_standalone(event, request=None, return_stream=False):
    """An event's bill as PDF bytes, without a response."""
    pdf_file = _event_pdf(event, request=request)
    return pdf_file if return_stream else pdf_file.getvalue()


def generate_pdfs_standalone(ids=None):
    """The workorder PDF of one or more events as bytes, to attach to an email."""
    if ids is None:
        ids = []
    timezone.activate(timezone.get_current_timezone())

    data = {'events_data': workorders_data(BaseEvent.objects.filter(pk__in=ids))}

    html = render_to_string('pdf_templates/events.html', context=data)

    pdf_file = BytesIO()
    pisa.CreatePDF(html, dest=pdf_file, link_callback=link_callback)

    return pdf_file.getvalue()


@login_required
def generate_event_pdf_multi(request, ids=None):
    """Workorders for several events in one PDF (``ids`` is a comma-separated list).

    Each event needs the permission its own workorder needs, and one refusal refuses them all.
    """
    # Draw times in local time, not UTC.
    timezone.activate(timezone.get_current_timezone())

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

    Each event needs the permission its own bill needs. One refusal refuses them all.
    """
    if not ids:
        return HttpResponse("Should probably give some ids to return pdfs for.")
    events = get_events_or_404(ids)
    for event in events:
        check_can_view_bill(request.user, event)

    writer = PdfWriter()
    for event in events:
        pdf = generate_event_bill_pdf_standalone(event, request=request, return_stream=True)
        writer.append(pdf)
    
    output_file = BytesIO()
    writer.write(output_file)

    resp = HttpResponse(output_file.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="multi-event-bill.pdf"'
    return resp
