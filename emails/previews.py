"""Every email the site sends, drawn with invented data for the preview page (``/email/preview/``) and the tests.

Nothing here touches the database: the events, people and meetings are stand-ins with just what the templates read.
A new email template gets a sample here, or ``emails.tests`` fails."""
import datetime
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace as NS

from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.formats import date_format

from data.templatetags.lnldb_tags import format_range
from emails import letters
from emails.generators import render_text
from meetings.models import clock, day_words


class Person(NS):
    """A stand-in person, printed as the site prints one."""

    def __str__(self):
        return '%s %s' % (self.first_name, self.last_name)

    def get_full_name(self):
        return str(self)


def _event():
    # An ampersand and apostrophes on purpose: the text parts must not escape them.
    start = timezone.localtime().replace(hour=19, minute=0, second=0, microsecond=0) + datetime.timedelta(days=3)
    end = start + datetime.timedelta(hours=3)
    return NS(id=1234, pk=1234, event_name="Spring Fling & Battle of the Bands", location="Harrington Auditorium",
              datetime_start=start, datetime_end=end, time_unknown=False, datetime_nice=format_range(start, end),
              datetime_setup_complete=start - datetime.timedelta(hours=2),
              occurrences=NS(all=lambda: [NS(name='Doors', start=start - datetime.timedelta(minutes=30))]),
              service_categories="Lighting, Sound", org_to_be_billed="Students' Activities Board",
              workday_form_hash="preview", chiefs=[NS(person=Person(first_name='Riley', last_name='Moss'))])


def _member():
    return Person(first_name='Jordan', last_name='Lee', nickname=None, email='jlee@example.com')


def _notice():
    event = _event()
    return NS(uuid=uuid.UUID(int=1), meeting=NS(pk=1, datetime=event.datetime_start - datetime.timedelta(days=2),
                                                location='Campus Center 219'),
              message="Hi all,\n\nThis week we're voting on the **new truck**. See you there!",
              reverse_ordered_events=[event], addtl_message="Bring a flashlight to the walkthrough.",
              subject="Lens and Lights Crew List for %s" % date_format(timezone.localtime(event.datetime_start), 'l, F j'))


def _digest():
    today = timezone.localdate()
    bill = NS(isd_number='ISD-0001', date_paid=today - datetime.timedelta(days=2))
    client = NS(retname="Students' Activities Board")
    return {
        'today': today, 'client_days': 30, 'approval_days': 14,
        'ready_to_bill': [NS(name='Homecoming concert', url='/db/events/view/1237/', client=client,
                             amount=Decimal('300.00'), not_sent=False, days=3)],
        'waiting_on_client': [NS(name='Spring Fling', url='/db/events/view/1234/', client=client,
                                 amount=Decimal('450.00'), received=None, days=41,
                                 last_sent=today - datetime.timedelta(days=41))],
        'waiting_on_approval': [NS(name='Film night', url='/db/events/view/1235/', client=client, bill=bill,
                                   amount=Decimal('120.00'), received=Decimal('60.00'), covered=False, days=16)],
        'to_close': [NS(name='Career fair', url='/db/events/view/1236/', stage='paid', bill=bill, close_refusal='')],
    }


@dataclass(frozen=True)
class Sample:
    """One email of the preview page. ``build`` fills its context fresh each time."""
    key: str
    label: str  #: what the email is, as the preview page lists it
    template: str  #: without its extension
    subject: str
    context: Callable[[], dict] = dict


def _letter(key):
    """A letter's label, for a sample that goes by the same name."""
    return letters.KINDS[key].label


SAMPLES = {sample.key: sample for sample in (
    Sample('welcome', _letter('welcome'), 'emails/email_letter', 'Welcome to LNL!'),
    Sample('slack-welcome', _letter('slack-welcome'), 'emails/email_generic', 'Welcome to the LNL Slack!'),
    Sample('crew-chief', _letter('crew-chief'), 'emails/email_ccadd', "You're a crew chief",
           lambda: {'event': _event(), 'is_new_cc': True,
                    'position': NS(is_chief=True, departments='Lighting', job='Crew chief',
                                   call_time=_event().datetime_start - datetime.timedelta(hours=2))}),
    Sample('crew', 'Crew member added', 'emails/email_ccadd', "You're on the crew: Stagehand",
           lambda: {'event': _event(), 'is_new_cc': False,
                    'position': NS(is_chief=False, departments='Sound', job='Stagehand', call_time=None)}),
    Sample('report-reminder', _letter('report-reminder'), 'emails/email_reportreminder', 'Crew chief report reminder',
           lambda: {'event': _event(), 'about': _event().event_name, 'report': True, 'hours': True,
                    'write_url': '/my/events/1234/report/'}),
    Sample('survey', _letter('survey'), 'emails/email_survey', 'Post-event survey for your recent event',
           lambda: {'event': _event(), 'survey_key': 'preview'}),
    Sample('bill', _letter('bill'), 'emails/email_billing',
           "Invoice for LNL Services for Spring Fling & Battle of the Bands", lambda: {'event': _event()}),
    Sample('multibill', _letter('multibill'), 'emails/email_generic', 'Invoice for LNL Services: SAB spring'),
    Sample('event-notice', 'A notice about an event (edited, files, Workday)', 'emails/email_event',
           'Event edited: Spring Fling & Battle of the Bands',
           lambda: {'event': _event(), 'body': 'Riley Moss edited this event.'}),
    Sample('generic', 'Any other message (status notices, crew and exec, PITs, invites)', 'emails/email_generic',
           "Event declined: Spring Fling & Battle of the Bands",
           lambda: {'body': 'LNL has declined "Spring Fling & Battle of the Bands", on %s. You are still listed on it '
                            "in case it is reopened.\n\nhttps://lnl.wpi.edu/db/events/view/1234/"
                            % date_format(_event().datetime_start, 'l, F j, Y')}),
    Sample('meeting-notice', 'Meeting notice', 'emails/email_notice', 'Meeting notice',
           lambda: {'object': _notice()}),
    Sample('crew-list', 'Crew chief meeting crew list', 'emails/email_notice_cc', 'Lens and Lights crew list',
           lambda: {'object': _notice()}),
    Sample('transfer', 'Client handed over', 'emails/email_transfer', 'Client handover: SAB',
           lambda: {'object': NS(initiator=_member(), org=NS(name="Students' Activities Board"),
                                 old_user_in_charge=_member(),
                                 new_user_in_charge=Person(first_name='Sam', last_name='Diaz'), uuid=uuid.UUID(int=2))}),
    Sample('self-service', 'Self-service client request', 'emails/email_selfservice', 'Client request',
           lambda: {'user': _member(), 'submitted_ip': '192.0.2.1', 'client_name': 'Chess & Go Club',
                    'email': 'chess@example.com', 'address': '100 Example Road', 'phone': '555-0100'}),
    Sample('billing-digest', "The Treasurer's billing digest", 'finance/emails/billing_digest',
           'Billing digest: 1 ready to bill, 1 waiting on the client, 1 waiting on approval, 1 to close', _digest),
)}


def sample_values(key):
    """What a letter's placeholders are filled with here. A meeting notice's are its own sample meeting's, so its message
    and its title give one day."""
    values = letters.KINDS[key].sample
    if key != 'meeting-notice':
        return values
    meeting = _notice().meeting
    return dict(values, date=day_words(meeting.datetime), time=clock(meeting.datetime), place=meeting.location)


def build(key, words=None):
    """One sample's subject, HTML and text, as ``(subject, html, text)``. KeyError if there is no such sample.

    A letter (``emails/letters.py``) is drawn with ``words``, its ``(subject, body)``, or the wording it starts with,
    and its placeholders filled with invented values."""
    sample = SAMPLES[key]
    template, subject, context = sample.template, sample.subject, sample.context()
    kind = letters.KINDS.get(key)
    if kind:
        values = sample_values(key)
        saved_subject, body = words or (kind.subject, kind.body)
        if kind.subject is not None:
            subject = letters.fill_subject(saved_subject or '', values)
        if template == 'emails/email_letter':
            context.update(letters.context(body, values))
        elif kind.part:
            context['letter_words'] = {key: (saved_subject, body)}  # drawn by {% letter %} in the template
        elif 'object' in context:
            context['object'].subject, context['object'].message = subject, letters.fill(body, values)
        else:
            context['body'] = letters.fill(body, values)
    elif hasattr(context.get('object'), 'subject'):
        subject = context['object'].subject  # the crew list's, written from its meeting
    context = dict(context, subject=subject)
    return subject, render_to_string(template + '.html', context), render_text(template + '.txt', context)
