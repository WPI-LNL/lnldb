"""WPI's terms: four seven-week terms, A and B in the fall and C and D in the spring, and E over the summer.

The exact dates move by a few days each year, so each term here starts on a fixed day that sits in the break before it:
an event is only put in the wrong term if it falls in the days a break moved by. New student orientation, in mid-August,
counts as A term. Home's sections and event analytics' term columns read these.
"""
import datetime
from collections import namedtuple


#: ``(term letter, month, day)`` each term starts on, in calendar order.
TERM_STARTS = (('C', 1, 1), ('D', 3, 10), ('E', 5, 20), ('A', 8, 15), ('B', 10, 15))

Term = namedtuple('Term', 'code first last')


def term_for(day):
    """ The :class:`Term` a date falls in, e.g. ``A25`` for Sep 3, 2025. """
    starts = [(letter, datetime.date(day.year, month, date))
              for letter, month, date in TERM_STARTS]
    index = max(i for i, (_, start) in enumerate(starts) if start <= day)
    letter, first = starts[index]
    if index + 1 < len(starts):
        last = starts[index + 1][1] - datetime.timedelta(days=1)
    else:
        last = datetime.date(day.year, 12, 31)
    return Term('%s%02d' % (letter, day.year % 100), first, last)


def terms_between(first, last):
    """ Every term that starts on or before ``last`` and ends on or after ``first``. """
    terms, day = [], first
    while day <= last:
        term = term_for(day)
        terms.append(term)
        day = term.last + datetime.timedelta(days=1)
    return terms
