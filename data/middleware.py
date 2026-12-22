"""Site-wide middleware: compressed pages, one transaction for each change (undone when it ends in an error page), old
addresses that redirect, and a friendly page for the wrong request method."""
from django.contrib.sites.shortcuts import get_current_site
from django.template import loader
from django.http import HttpResponseGone, HttpResponseRedirect, HttpResponseNotAllowed
from django.middleware.gzip import GZipMiddleware
from django.utils.deprecation import MiddlewareMixin

from reversion.middleware import RevisionMiddleware

from .models import ResizedRedirect


class _Failed(Exception):
    """Carries an error page's response out through the request's transaction, so what the request saved is undone."""

    def __init__(self, response):
        super().__init__()
        self.response = response


class UndoFailedRevisionMiddleware(RevisionMiddleware):
    """django-reversion's middleware, which makes one revision and one transaction of each request that may change
    something, and which would keep the first half of a request that ended in an error page: Django turns the exception
    into the page before reversion sees it. Here an answer of 500 or more saves nothing. A view that means to keep what
    it saved catches the error and answers normally."""

    def __init__(self, get_response):
        def answer(request):
            response = get_response(request)
            if response.status_code >= 500:
                raise _Failed(response)
            return response
        super().__init__(answer)

    def __call__(self, request):
        try:
            return super().__call__(request)
        except _Failed as failed:
            return failed.response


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
        ours = ResizedRedirect.objects.filter(site=get_current_site(request))
        # One saved with a slash at its end also answers without it
        moved = ours.filter(old_path=request.get_full_path()).first() \
            or ours.filter(old_path=request.get_full_path(force_append_slash=True)).first()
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
