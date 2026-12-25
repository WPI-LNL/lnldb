"""Officers' office hours: one set of weekly slots for each of A, B, C and D-Term.

A slot shows only while its officer is on exec (holds an ``accounts.Officer`` position). The calendars draw it only on
its term's days of classes (``between``); the profile page and the club's website show the whole set of the term now
(``showing``), so between terms they show the next term's already. Either way a former officer's hours and last term's
hours drop off by themselves. The term being set is the one whose
classes are on, or between terms the next to start (``events.terms.term_now``): in winter break officers set C-Term's.
E-Terms have none. Officers are reminded to set them on the first day of classes, and again a week later if they still
haven't (``events/jobs.py``).
"""
import datetime

from django.contrib.auth import get_user_model

from events import terms

#: The terms office hours are kept for.
TERMS = terms.TEACHING
#: Days after the first day of classes that officers with no hours are reminded again.
REMIND_AGAIN = 7


def on_exec(slots):
    """Only the slots of people who are on exec now."""
    return slots.filter(officer__exec_position__isnull=False)


def showing(term=None):
    """The slots the club's website and the profile pages show: those of people on exec, in ``term`` or the term now."""
    from events.models import OfficeHour
    term = term or terms.term_now()
    return on_exec(OfficeHour.objects.filter(term=term)) if term else OfficeHour.objects.none()


def between(first, last):
    """``(slot, day)`` for each slot of someone on exec on each of its days of classes from ``first`` to ``last``."""
    from events.models import OfficeHour
    slots = on_exec(OfficeHour.objects.filter(term__classes_start__lte=last, term__classes_end__gte=first))
    for slot in slots.select_related('officer', 'location', 'term'):
        start = max(first, slot.term.classes_start)
        # A slot's days start from Sunday, and Python's from Monday
        day = start + datetime.timedelta(days=(slot.day - 1 - start.weekday()) % 7)
        while day <= min(last, slot.term.classes_end):
            yield slot, day
            day += datetime.timedelta(days=7)


def earlier(person, term):
    """The term before ``term`` that ``person`` last had slots in, to copy them from, or None."""
    from events.models import Term
    return Term.objects.filter(office_hours__officer=person, classes_start__lt=term.classes_start).order_by(
        '-classes_start').first()


def copy(person, source, term):
    """Give ``person`` the same slots in ``term`` as they had in ``source``. Returns how many."""
    from events.models import OfficeHour
    slots = [OfficeHour(officer=person, term=term, day=slot.day, hour_start=slot.hour_start, hour_end=slot.hour_end,
                        location=slot.location)
             for slot in OfficeHour.objects.filter(officer=person, term=source)]
    OfficeHour.objects.bulk_create(slots)
    return len(slots)


def officers():
    """Everyone on exec who can set office hours."""
    return [person for person in get_user_model().objects.filter(exec_position__isnull=False, is_active=True)
            if person.has_perm('events.manage_hours')]
