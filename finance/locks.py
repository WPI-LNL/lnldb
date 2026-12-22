"""
One change to the books at a time.

Settling a line, drawing on an encumbrance, splitting a purchase, undoing one, marking a bill paid: each reads what is
left of something, works out a figure from it and writes that. Two people doing it at the same moment would both read the
same figure, and the second would write over the first. So a change takes the lock here before it reads anything, and
whoever comes second waits the moment the first takes, then reads what the first left.

There is one lock for the whole of the books, on the Finance Configuration row, and not one for each row a change
touches. Which rows those are is only known once some are read (a credit reaches its purchase, that purchase's
encumbrance and the bills a payment covered), and with a single lock two people can never each hold what the other waits
for. The cost is that changes to the books queue behind each other, which a club with one Treasurer doesn't notice.

Two rules for new code: take it first, before the figures are read and before any other row is changed; and don't do
slow work that has nothing to do with the books while holding it, because it is held until the request ends. Email goes
out afterwards, from ``transaction.on_commit``.

On MySQL this needs the READ COMMITTED isolation level, which is what Django asks for unless settings say otherwise, so
that everything read after the wait is what the other person saved. SQLite has no row locks and ignores it.
"""
from functools import wraps

from django.db import transaction

from finance.models import FinanceSettings


def lock_books():
    """ Wait until nobody else is changing the books, then keep others out until this transaction ends. """
    FinanceSettings.objects.select_for_update().get_or_create(pk=1)


def locks_books(view):
    """
    For a view that changes money when it is posted to: takes the lock before the view reads anything. Put it under the
    permission checks, so a refused request never holds it.
    """
    @wraps(view)
    def locked(request, *args, **kwargs):
        if request.method != 'POST':
            return view(request, *args, **kwargs)
        with transaction.atomic():
            lock_books()
            return view(request, *args, **kwargs)
    return locked
