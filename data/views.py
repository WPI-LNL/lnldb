"""Site-wide views: search (the top bar's box and its results page), the people and client pickers'
answers (``lookup``), file downloads, the maintenance page and the error pages. What search finds is decided in ``data/search.py``."""
import mimetypes
import os

from ajax_select import registry
from ajax_select.views import ajax_lookup
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, HttpResponseNotModified, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.crypto import get_random_string
from django.utils.http import http_date
from django.views.decorators.http import require_POST
from django.views.static import was_modified_since


def maintenance(request):
    """The "down for maintenance" page (``/maintenance/``), open without signing in."""
    context = {'title': 'Down for maintenance', 'noindex': True}
    return render(request, 'maintenance.html', context)


def lookup(request, channel):
    """What a picker's box finds (``AJAX_LOOKUP_CHANNELS``). Each channel says who may ask. An empty search finds nothing,
    and a channel there isn't is a 404."""
    if not registry.is_registered(channel):
        raise Http404
    if not (request.POST if request.method == 'POST' else request.GET).get('term', '').strip():
        return JsonResponse([], safe=False)
    return ajax_lookup(request, channel)


#: How many of each kind the "everything" results show before linking to the rest.
SEARCH_PREVIEW = 5
#: Pages in the "Go to" row of the everything results.
SEARCH_PAGES_PREVIEW = 6
#: Results per page when searching one kind.
SEARCH_PER_PAGE = 25
#: Records in the top bar's drop-down, and pages in it.
QUICK_RECORDS = 7
QUICK_PAGES = 3
#: The best this many of each kind come first in the drop-down, so one kind cannot crowd out the rest.
QUICK_FIRST_OF_EACH = 2


def _search_scope(request, scopes):
    """The kind of record to search (``?in=``), or ``all`` if it isn't one the person may search."""
    scope = request.GET.get('in') or 'all'
    return scope if scope in [k.key for k in scopes] else 'all'


@login_required
@permission_required('data.search', raise_exception=True)
def search(request):
    """
    Search the whole database from the box in the top bar. With no scope, the
    best few of each kind of record (and pages to go to); with one, all of that
    kind, page by page, with that kind's filters. For those who have the box
    (the data.search permission); data/search.py decides what matches and who
    may see what.
    """
    from django.core.paginator import Paginator
    from data import search as engine

    q = (request.GET.get('q') or '').strip()
    scopes = engine.scopes_for(request.user)
    scope = _search_scope(request, scopes)
    context = {'query': q, 'q': q, 'scope': scope}

    kind = engine.KINDS_BY_KEY.get(scope)
    context['kind'] = kind
    if kind is not None:
        context['filters'] = kind.filters_from(request.GET)
        context['filter_choices'] = kind.filter_choices()
        context['filter_params'] = {k: request.GET.get(k) for k in kind.filter_names if request.GET.get(k)}

    sections = engine.run(request.user, q, 'all') if q else []
    counts = {s.key: s.count for s in sections}
    if kind is not None and q and context['filters']:
        sections = engine.run(request.user, q, scope, request.GET)
    context['scopes'] = [{'key': 'all', 'title': 'Everything', 'url': engine.url(q),
                          'active': scope == 'all', 'count': sum(counts.values()) if q else None}] + [
        {'key': k.key, 'title': k.title, 'url': engine.url(q, k.key), 'active': scope == k.key,
         'count': counts.get(k.key, 0) if q else None} for k in scopes]

    if not q:
        return render(request, 'search.html', context)

    if kind is None:
        for s in sections:
            show = SEARCH_PAGES_PREVIEW if s.key == 'pages' else SEARCH_PREVIEW
            s.shown = s.kind.load(s.hits[:show], request.user)
            s.more_url = engine.url(q, s.key) if s.count > show else None
        context['sections'] = sections
        context['found'] = sum(s.count for s in sections)
    else:
        section = next((s for s in sections if s.key == scope), None)
        hits = section.hits if section else []
        page = Paginator(hits, SEARCH_PER_PAGE).get_page(request.GET.get('page'))
        page.object_list = kind.load(page.object_list, request.user)
        if section:
            section.shown = page.object_list
        context['sections'] = [section] if section else []
        context['page'] = page
        context['found'] = len(hits)
        context['all_url'] = engine.url(q)
    context['close_only'] = context['found'] and all(
        h.close for s in context['sections'] for h in s.shown)
    return render(request, 'search.html', context)


@login_required
@permission_required('data.search', raise_exception=True)
def search_quick(request):
    """
    What the top bar's search box offers while you type, as JSON: a few pages to
    go to, then the best records of every kind, each with where it goes.
    """
    from data import search as engine

    q = (request.GET.get('q') or '').strip()
    out = {'q': q, 'pages': [], 'records': [], 'all_url': engine.url(q) if q else reverse('search')}
    if not q:
        return JsonResponse(out)
    sections = engine.run(request.user, q, 'all')
    hits = []
    for s in sections:
        if s.key == 'pages':
            shown = s.kind.load(s.hits[:QUICK_PAGES], request.user)
            out['pages'] = [{'label': h.obj.label, 'where': h.obj.where, 'url': h.obj.url} for h in shown]
        else:
            hits += [(s, h) for h in s.hits[:QUICK_RECORDS]]
    hits.sort(key=lambda sh: (sh[0].hits.index(sh[1]) >= QUICK_FIRST_OF_EACH, sh[1].sort_key()))
    hits = hits[:QUICK_RECORDS]
    for s in sections:
        mine = [h for sec, h in hits if sec is s]
        if mine:
            s.kind.load(mine, request.user)
    for s, h in hits:
        if h.obj is None:  # no longer this person's to see, or gone
            continue
        row = s.kind.quick_row(h.obj)
        if h.anchor:
            row['url'] += h.anchor
        if h.where and s.key != 'reports':
            # Found in its long text, not by name: say where ("in closed minutes").
            row['meta'] = ' · '.join(x for x in (row['meta'], 'in ' + h.where.lower()) if x)
        out['records'].append(dict(row, kind=s.kind.noun, icon=s.kind.icon, close=h.close))
    return JsonResponse(out)


#: Opened in the browser's tab; anything else is downloaded, so an uploaded web page never runs on the site.
SHOWN_INLINE = ('application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp')


def serve_file(request, att_file, forced_name=None):
    """Send a stored file, with caching headers. Callers check permission first. ``forced_name`` is the name it is
    saved under, when the stored name isn't one people know. A PDF or a picture opens in the browser, unless the
    address asks for ``?download``; every other kind is a download."""
    try:
        statobj = os.stat(att_file.path)
    except FileNotFoundError:
        raise Http404('The file is missing.') from None
    if not was_modified_since(request.META.get('HTTP_IF_MODIFIED_SINCE'),
                              statobj.st_mtime):
        return HttpResponseNotModified()
    name = str(forced_name or att_file.name).split('/')[-1]
    shown = mimetypes.guess_type(name)[0] in SHOWN_INLINE and 'download' not in request.GET
    response = FileResponse(att_file, as_attachment=not shown, filename=name)
    response["Last-Modified"] = http_date(statobj.st_mtime)
    return response


#: How big a picture uploaded into Markdown may be.
LARGEST_PICTURE = 10 * 1024 * 1024


@require_POST
@login_required
def picture_upload(request):
    """A picture dropped or pasted into a Markdown box, for LNL members only: shrunk to WebP with its metadata gone, and
    kept as a ``Picture`` under a name nobody can guess. Answers as EasyMDE expects, with the address that goes in the
    text. Anyone who has the address can see the picture, which is what lets it show in an email."""
    from data.images import NOT_A_PICTURE, check_picture, compress
    from data.models import Picture
    if not request.user.is_lnl:
        return JsonResponse({'error': "Only LNL members can add pictures."}, status=403)
    upload = request.FILES.get('image')
    if not upload or upload.size > LARGEST_PICTURE:
        return JsonResponse({'error': "Use a picture under 10 MB."}, status=400)
    data = upload.read()
    try:
        check_picture(data)
    except ValidationError as refusal:
        return JsonResponse({'error': refusal.message}, status=400)
    data = compress(data, (1600, 1600))
    if data is None:
        return JsonResponse({'error': NOT_A_PICTURE}, status=400)
    picture = Picture.objects.create(file=ContentFile(data, name=get_random_string(32) + '.webp'),
                                     uploaded_by=request.user)
    return JsonResponse({'data': {'filePath': reverse('picture', args=[picture.name])}})


def picture(request, name):
    """A picture put in Markdown, sent from this site so Markdown shows it (``data/markdown.py``), whatever the store.
    Open to anyone with its address, like a film poster, until its row is deleted in the admin."""
    from data.models import Picture
    stored = Picture.objects.filter(file=Picture.file.field.upload_to + name).first()
    if stored is None:
        raise Http404
    try:
        response = FileResponse(stored.file.open('rb'), content_type='image/webp')
    except FileNotFoundError:
        raise Http404 from None
    response['Cache-Control'] = 'public, max-age=86400'  # a day, so a picture taken down soon stops showing
    return response


def err403(request, *args, **kwargs):
    """The site's 403 page."""
    context = {'status': '403', 'error_message': 'Forbidden'}
    return render(request, '403.html', context, status=403)


def err404(request, *args, **kwargs):
    """The site's 404 page."""
    context = {'status': '404', 'error_message': 'Not Found'}
    return render(request, '404.html', context, status=404)


def err405(request, *args, **kwargs):
    """The site's 405 page, for a page that only takes POST opened with GET."""
    context = {'status': '405', 'error_message': 'Method Not Allowed (GET)'}
    return render(request, '405.html', context, status=405)


def err500(request, *args, **kwargs):
    """The site's 500 page."""
    return render(request, '500.html', {}, status=500)


def error_preview(request, code):
    """One of the error pages on purpose, with its real status, so it can be looked at in development, where Django
    shows its own debug pages for 404 and 500 instead. Only mounted while DEBUG is on (``lnldb/urls.py``)."""
    return {'403': err403, '404': err404, '405': err405, '500': err500}[code](request)
