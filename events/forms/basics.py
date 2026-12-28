"""
What several event forms share: the date and time boxes and the check on far-off days, the services an event
offers, the place picker, worktag and length checks, who may move an event, and the client picker.
"""
import datetime
import re

from ajax_select.fields import AutoCompleteSelectMultipleField
from django.core.exceptions import ValidationError
from django.db.models import Model, Q
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html

from events.models import Event, Event2019, Location, Service
from events.states import UNDECIDED


def get_qs_from_event(event):
    """The services booked on an event, 2012 or 2019, as one ``Service`` queryset, which typing in hours picks from."""
    if isinstance(event, Event):
        booked = [event.lighting, event.sound, event.projection, *event.otherservices.all()]
        return Service.objects.filter(pk__in=[service.pk for service in booked if service])
    elif isinstance(event, Event2019):
        return Service.objects.filter(pk__in=event.serviceinstance_set.values_list('service', flat=True))


def services_offered(event):
    """The services that can be booked on a 2019 event: its price list's, or every one of today's without one."""
    return event.pricelist.services.all() if event.pricelist else Service.objects.filter(enabled_event2019=True)


def keep_place(form, offered=Q(show_in_wo_form=True)):
    """Offer the places in ``offered`` and the one the row already has, so one that was taken off the forms isn't lost at
    the next save."""
    if 'location' in form.fields:
        form.fields['location'].queryset = Location.objects.filter(
            offered | Q(pk=form.instance.location_id)).select_related('building')


def check_worktag(worktag):
    """A worktag is digits, a hyphen and two capital letters (``1234-CC``), or blank where the form lets it be. Returns
    it, or refuses anything else."""
    if worktag and re.fullmatch('[0-9]+-[A-Z][A-Z]', worktag) is None:
        raise ValidationError("A worktag looks like 1234-CC or 123-AG.")
    return worktag


#: The longest description or notes on a service a client may type, in characters. Anything longer goes in a file.
LONGEST_TEXT = 20000


def limit_length(field, before):
    """Refuse more than ``LONGEST_TEXT`` in a form's text field, unless it is the text it had ``before``."""
    def check(text):
        if len(text) > LONGEST_TEXT and text.splitlines() != (before or '').strip().splitlines():
            raise ValidationError("That's {:,} characters. Keep it under {:,}, and attach anything longer as a file.".format(
                len(text), LONGEST_TEXT))
    field.validators.append(check)


def may_move(user, event, start=False):
    """Whether someone may change an event's dates (its ``start``, or its end), for ``event`` or a new one (None). Being
    the event's own client is enough (``edit_event_times``) except on two that are past undecided: the dates of a rental
    of LNL's gear, which decide what it costs, and the start of an event that has started. Those take
    ``adjust_event_charges``, which officers have, and the event's crew chiefs until it is reviewed."""
    if not user.has_perm('events.edit_event_times', event):
        return False
    fixed = event is not None and event.state not in UNDECIDED and (
        event.kind.priced_by_gear or (start and event.datetime_start <= timezone.now()))
    return not fixed or user.has_perm('events.adjust_event_charges', event)


class CustomAutoCompleteSelectMultipleField(AutoCompleteSelectMultipleField):
    """ajax_select's multiple picker, fixed to compare by primary key, so an unchanged list of clients doesn't count
    as a change."""

    def has_changed(self, initial_value, data_value):
        initial_value = [v.pk if isinstance(v, Model) else v for v in (initial_value or [])]
        return AutoCompleteSelectMultipleField.has_changed(self, initial_value, data_value)


def check_order(form, start, end, hint="Is the end date the next day?"):
    """Refuse an ``end`` before the ``start``, when either was changed: an old backwards one doesn't stop the rest from
    being edited. The two may be the same."""
    if {start, end} & set(form.errors) or not {start, end} & set(form.changed_data):
        return
    # A box someone can't change isn't in what was sent
    starts, ends = (form.cleaned_data.get(name, getattr(form.instance, name)) for name in (start, end))
    if starts and ends and ends < starts:
        form.add_error(end if end in form.fields else start, "It ends before it starts. %s" % hint)


def _far_off(day):
    """What is odd about a day an event is put on, else None: more than two years ahead or more than a year back."""
    away = (day - timezone.localdate()).days
    if away > 2 * 365 + 1:
        return "more than two years from now"
    return "more than a year ago" if away < -366 else None


def ask_about_far_days(form, *names):
    """Ask once about a day that is probably a slip in the year, in any of these boxes whose day was changed. The question
    is an error at the first of them, and brings along a hidden box with the days asked about, so sending the same ones
    again goes through."""
    if set(names) & set(form.errors):
        return  # one question at a time: these days aren't right yet
    odd, saved = {}, getattr(getattr(form, 'instance', None), 'pk', None)
    for name in (name for name in names if name in form.changed_data):
        day, was = (timezone.localdate(value) if isinstance(value, datetime.datetime) else value for value in (
            form.cleaned_data.get(name), form.get_initial_for_field(form.fields[name], name)))
        about = day and _far_off(day)
        if about and not (saved and day == was):
            odd[name] = day, about
    asked = ' '.join(day.isoformat() for day, _ in odd.values())
    if odd and form.data.get('far_days') != asked:
        name, (day, about) = next(iter(odd.items()))
        form.add_error(name, format_html(
            'This is {}, {}. If that\'s right, press the button again.<input type="hidden" name="far_days" value="{}">',
            date_format(day, 'D, M j, Y'), about, asked))


class Times:
    """The date and time boxes on an event form. With "Time not known yet" ticked, only the dates are read: the event
    fills its whole days until real times are entered and the box is unticked."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.data.get('time_unknown'):
            self.data = self.data.copy()
            self.data['datetime_start_1'], self.data['datetime_end_1'] = '00:00', '23:59'
            self.data['datetime_end_0'] = self.data.get('datetime_end_0') or self.data.get('datetime_start_0')

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'datetime_start', 'datetime_end')
        ask_about_far_days(self, 'datetime_start', 'datetime_end')
        return cleaned
