"""Site-wide views: search (the top bar's box and its results page), file downloads, the maintenance page and
the error pages. What search finds is decided in ``data/search.py``."""
import mimetypes
import os
import stat
from urllib.parse import quote_plus

from ajax_select import registry
from ajax_select.views import ajax_lookup
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponseNotModified, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import http_date
from django.views.static import was_modified_since


def maintenance(request):
    """Display maintenance page"""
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


def _search_scope(request, scopes):
    """The kind of record to search (``?in=``), or ``all`` if it isn't one the person may search."""
    scope = request.GET.get('in') or 'all'
    return scope if scope in [k.key for k in scopes] else 'all'


@login_required
def search(request):
    """
    Search the whole database from the box in the top bar. With no scope, the
    best few of each kind of record (and pages to go to); with one, all of that
    kind, page by page, with that kind's filters. data.search decides what
    matches and who may see what.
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
        filter_keys = ('from', 'to', 'when', 'service', 'group', 'student')
        context['filter_params'] = {k: request.GET.get(k) for k in filter_keys if request.GET.get(k)}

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
            s.shown = s.hits[:show]
            s.kind.load(s.shown)
            s.more_url = engine.url(q, s.key) if s.count > show else None
        context['sections'] = sections
        context['found'] = sum(s.count for s in sections)
    else:
        section = next((s for s in sections if s.key == scope), None)
        hits = section.hits if section else []
        page = Paginator(hits, SEARCH_PER_PAGE).get_page(request.GET.get('page'))
        kind.load(page.object_list)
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
def search_quick(request):
    """
    What the top bar's search box offers while you type, as JSON: a few pages to
    go to, then the best records of every kind, each with where it goes.
    """
    from django.http import JsonResponse
    from data import search as engine

    q = (request.GET.get('q') or '').strip()
    out = {'q': q, 'pages': [], 'records': [], 'all_url': engine.url(q) if q else reverse('search')}
    if not q:
        return JsonResponse(out)
    sections = engine.run(request.user, q, 'all')
    hits = []
    for s in sections:
        if s.key == 'pages':
            shown = s.hits[:QUICK_PAGES]
            s.kind.load(shown)
            out['pages'] = [{'label': h.obj.label, 'where': h.obj.where, 'url': h.obj.url} for h in shown]
        else:
            # The best two of each kind first, so one kind cannot crowd out the rest.
            hits += [(s, h) for h in s.hits[:QUICK_RECORDS]]
    hits.sort(key=lambda sh: (sh[0].hits.index(sh[1]) >= 2, sh[1].sort_key()))
    hits = hits[:QUICK_RECORDS]
    for s in sections:
        mine = [h for sec, h in hits if sec is s]
        if mine:
            s.kind.load(mine)
    for s, h in hits:
        row = _quick_row(s.key, h.obj)
        if h.anchor:
            row['url'] += h.anchor
        if h.where and s.key != 'reports':
            # Found in its long text, not by name: say where ("in closed minutes").
            row['meta'] = ' · '.join(x for x in (row['meta'], 'in ' + h.where.lower()) if x)
        out['records'].append(dict(row, kind=s.kind.noun, close=h.close))
    return JsonResponse(out)


def _short_date(dt):
    if not dt:
        return ''
    local = timezone.localtime(dt)
    return '%s %d, %d' % (local.strftime('%b'), local.day, local.year)


def _quick_row(key, obj):
    """ Label, detail line and address of one record in the drop-down. """
    if key == 'events':
        when = _short_date(obj.datetime_start)
        return {'label': obj.event_name, 'meta': ' · '.join(x for x in (when, str(obj.location or '')) if x),
                'url': reverse('events:detail', args=[obj.pk])}
    if key == 'people':
        return {'label': str(obj), 'meta': obj.group_str.strip() or obj.username,
                'url': reverse('accounts:detail', args=[obj.pk])}
    if key == 'clients':
        return {'label': obj.name, 'meta': 'Archived client' if obj.archived else 'Client',
                'url': reverse('orgs:detail', args=[obj.pk])}
    if key == 'meetings':
        when = _short_date(obj.datetime)
        return {'label': '%s meeting' % obj.meeting_type, 'meta': when,
                'url': reverse('meetings:detail', args=[obj.pk])}
    if key == 'reports':
        return {'label': str(obj.event.event_name if obj.event_id else obj.group), 'meta': 'Report by %s' % obj.crew_chief,
                'url': reverse('events:detail', args=[obj.event_id]) if obj.event_id else obj.group.get_absolute_url()}
    return {'label': str(obj), 'meta': '', 'url': '#'}


def serve_file(request, att_file, forced_name=None):
    """Send a stored file as a download, with caching headers. Callers check permission first. ``forced_name`` is the
    name it is saved under, when the stored name isn't one people know."""
    try:
        statobj = os.stat(att_file.path)
    except FileNotFoundError:
        raise Http404('The file is missing.') from None
    if not was_modified_since(request.META.get('HTTP_IF_MODIFIED_SINCE'),
                              statobj.st_mtime):
        return HttpResponseNotModified()
    content_type, encoding = mimetypes.guess_type(att_file.path)
    content_type = content_type or 'application/octet-stream'
    response = FileResponse(att_file, content_type=content_type)
    response["Last-Modified"] = http_date(statobj.st_mtime)
    if stat.S_ISREG(statobj.st_mode):
        response["Content-Length"] = statobj.st_size
    if encoding:
        response["Content-Encoding"] = encoding
    name = forced_name or att_file.name
    name = name.split('/')[-1]
    response["Content-Disposition"] = 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % \
                                      (str(name).replace('"', ''), quote_plus(name))
    return response


def err403(request, *args, **kwargs):
    """The site's 403 page."""
    context = {'status': '403', 'error_message': 'Forbidden'}
    return render(request, '403.html', context, status=403)


def err404(request, *args, **kwargs):
    """The site's 404 page."""
    context = {'status': '404', 'error_message': 'Not Found'}
    return render(request, '404.html', context, status=404)


def err500(request, *args, **kwargs):
    """The site's 500 page."""
    context = {}
    return render(request, '500.html', context, status=500)


def error_preview(request, code):
    """One of the error pages on purpose, with its real status, so it can be looked at in development, where Django
    shows its own debug pages for 404 and 500 instead. Only mounted while DEBUG is on (``lnldb/urls.py``)."""
    if code == '405':
        context = {'status': '405', 'error_message': 'Method Not Allowed (GET)'}
        return render(request, '405.html', context, status=405)
    return {'403': err403, '404': err404, '500': err500}[code](request)
