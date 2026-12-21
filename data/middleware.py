"""Site-wide middleware: compressed pages, old addresses that redirect, and a friendly page for the wrong request
method."""
from django.contrib.sites.shortcuts import get_current_site
from django.template import loader
from django.http import HttpResponseGone, HttpResponseRedirect, HttpResponseNotAllowed
from django.middleware.gzip import GZipMiddleware
from django.utils.deprecation import MiddlewareMixin

from .models import ResizedRedirect


class CompressTextMiddleware(GZipMiddleware):
    """Compresses pages, feeds and JSON, to about a tenth of their size. Photos, PDFs and other files are compressed
    already, so they go as they are."""

    def process_response(self, request, response):
        kind = response.get('Content-Type', '').split(';')[0]
        if kind.startswith('text/') or kind.endswith(('json', 'javascript', 'xml')):
            return super().process_response(request, response)
        return response


class SwappableRedirectMiddleware:
    """Django's redirects app, reading LNL's ``ResizedRedirect`` model: a page that would be a 404 is sent to its
    new address, or answered 410 Gone if the new address is blank."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code != 404:
            return response
        moved = ResizedRedirect.objects.filter(site=get_current_site(request), old_path=request.get_full_path()).first()
        if moved is None:
            return response
        return HttpResponseRedirect(moved.new_path) if moved.new_path else HttpResponseGone()


class HttpResponseNotAllowedMiddleware(MiddlewareMixin):
    """Draws the site's 405 page when a page that only takes POST is opened with GET."""

    def process_response(self, request, response):
        if isinstance(response, HttpResponseNotAllowed) and request.method == "GET":
            context = {'status': '405', 'error_message': 'Method Not Allowed (GET)'}
            response.content = loader.render_to_string("405.html", context=context, request=request)
        return response
