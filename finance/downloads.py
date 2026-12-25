"""
Sending a file made from the books: a report's PDF, zip or CSV, and the
analytics charts and reports that download the same way.
"""
from django.http import HttpResponse
from django.utils.cache import add_never_cache_headers


def file_response(data, content_type, filename, disposition='inline'):
    """ Bytes as a download called ``filename``, which no browser keeps a copy of: these are the books. """
    response = HttpResponse(data, content_type=content_type)
    response['Content-Disposition'] = '%s; filename="%s"' % (disposition, filename)
    add_never_cache_headers(response)
    return response


def csv_response(text, filename):
    """ ``text`` as a CSV download called ``filename``. """
    return file_response(text, 'text/csv; charset=utf-8', filename, 'attachment')
