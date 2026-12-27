"""
What finance's pages share: who may change the books, and how a message is
worded where several pages say the same thing.
"""
from django.contrib import messages

from finance.forms import bulk_refusal

#: Rows on one page of the Events tab, of a project's entries, and of Billing's *Paid* and *No bill needed*.
ROWS_PAGE = 100

#: Changing the books takes reading them too: every page that edits shows what it edits.
EDIT_BOOKS = ('finance.view_subledger', 'finance.edit_subledger')
#: The same for settling.
SETTLE_BOOKS = ('finance.view_subledger', 'finance.settle_subledger')


def counted(n, one, many=None):
    """ ``"1 event"``, ``"3 events"``. """
    return "%s %s" % (n, one if n == 1 else (many or one + "s"))


def name_a_few(labels, limit=5):
    """
    ``"A, B, C and 4 more"``: enough to recognize, not enough to scroll.

    A bulk action's report has to name the rows it did not finish, or the
    Treasurer has to go and find them; naming forty of them in a banner means
    nobody reads any.
    """
    labels = list(labels)
    named = ", ".join(labels[:limit])
    if len(labels) > limit:
        named += " and %s more" % (len(labels) - limit)
    return named


def say_form_errors(request, form):
    """ A form's errors as banners, for a bar or an upload box with no page of its own to mark them on. """
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)


def say_refused(request, refused, cause, words=bulk_refusal, limit=5):
    """
    The rows a bulk action left alone, each with why. ``refused`` is
    ``[(what the row is called, the ValidationError)]`` and ``cause`` what
    would have invalidated the ones past ``limit``, which are only counted.
    """
    for name, exc in refused[:limit]:
        messages.warning(request, "%s unchanged: %s" % (name, words(exc)))
    if len(refused) > limit:
        messages.warning(request, "...and %s more the %s would have invalidated."
                         % (len(refused) - limit, cause))
