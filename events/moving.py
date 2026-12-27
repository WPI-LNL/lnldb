"""What goes with an event when a page changes when it starts: its parts and its crew's times, and word to its crew.

Edit and Confirm take ``Before`` as the page is sent and call ``moved`` once it is saved. An event moved by whole days takes
its parts, its crew's call times and the times stagehands gave with it, by the same number of days, each keeping its time of
day (``copying.shifted``). A new hour on the same day moves none of them. Setup is a box on both pages, so what was typed
there stands.
"""
from django.contrib import messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from events import workflow
from events.copying import shifted
from events.notices import tell_crew
from events.progress import plural
from events.states import OFF, State


class Before:
    """When an event was, taken before a form puts what was typed on it."""

    def __init__(self, event):
        self.start, self.unknown, self.words = event.datetime_start, event.time_unknown, event.datetime_nice

    def days_to(self, event):
        """How many days later it starts now, by the calendar here."""
        return (timezone.localdate(event.datetime_start) - timezone.localdate(self.start)).days

    def sentence(self, event):
        """What people are told of the move, or nothing when it starts when it did, is off, or was and is in the past, which
        is only the record put right."""
        if (self.start, self.unknown) == (event.datetime_start, event.time_unknown) or event.state in OFF \
                or max(self.start, event.datetime_start) < timezone.now():
            return ''
        return 'It moved from %s to %s.' % (self.words, event.datetime_nice)


def _move_rows(event, days):
    """Move what goes with the event, and return how many of its parts, call times and stagehands' times that was. Saved one
    by one, so each counts as a change of its own for whatever listens."""
    counts = []
    for rows, times in ((event.occurrences.all(), ('start', 'end')), (event.positions.all(), ('call_time',)),
                        (event.signups.all(), ('arrives', 'leaves'))):
        count = 0
        for row in rows:
            if any(getattr(row, name) for name in times):
                for name in times:
                    setattr(row, name, shifted(getattr(row, name), days))
                row.save()
                count += 1
        counts.append(count)
    return counts


def moved(request, event, before, told=()):
    """After a page saved an event: move what goes with it, tell its crew once, and say what happened, each thing a link to
    where this person can change it. ``told`` are the people who have been told already. Also says so when an event marked
    Happened is now still to come."""
    sentence = before.sentence(event)
    if sentence:
        tell_crew(event, '%s moved' % event.event_name, '"%s": %s' % (event.event_name, sentence[0].lower() + sentence[1:]),
                  but={request.user, *told})
    days = before.days_to(event)
    if not days:
        return
    parts, calls, stagehands = _move_rows(event, days)
    page = event.get_absolute_url()
    went = []
    if request.user.has_perm('events.edit_event_times', event):
        went.append((reverse('events:occurrences', args=[event.pk]), parts, 'occurrence'))
    if request.user.has_perm('events.assign_positions', event):
        went.append((reverse('events:chiefs', args=[event.pk]), calls, 'call time'))
        went.append((page + '#crew', stagehands, 'stagehand time'))
    links = [(url, plural(count, what)) for url, count, what in went if count]
    said, level = [], messages.INFO
    if links:
        said.append(format_html('Moved with it: {}.', format_html_join(
            ', ', '<a class="alert-link text-decoration-underline" href="{}">{}</a>', links)))
        # To the minute: the page's box holds no seconds
        if len({timezone.localtime(at).strftime('%H:%M') for at in (before.start, event.datetime_start)}) > 1:
            said.append('They keep their times of day.')
    if (event.state == State.HAPPENED and event.datetime_end > timezone.now()
            and workflow.allowed(request.user, event, State.CONFIRMED)):
        level = messages.WARNING
        said.append(format_html(
            'It still says Happened: put it <a class="alert-link text-decoration-underline" href="{}">back to confirmed</a>.',
            reverse('events:step', args=[event.pk, State.CONFIRMED.value])))
    if said:
        messages.add_message(request, level, format_html(
            'The event moved {} {}. {}', plural(abs(days), 'day'), 'later' if days > 0 else 'earlier',
            format_html_join(' ', '{}', ((each,) for each in said))))
