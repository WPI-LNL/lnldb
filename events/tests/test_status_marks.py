"""
An event called off (canceled or declined) never reads as closed: its label is hollow with the slashed circle, lists put
that mark before its status (``status_marks.off_mark``), and the calendars draw it hollow and struck through.
"""
import datetime
import os

from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from data.tests.util import ViewTestCase
from events.models import EventKind
from events.progress import next_step
from events.states import State
from events.templatetags.status_marks import off_mark
from events.tests.generators import Event2019Factory
from events.lists import LISTS
from meetings.models import Meeting, MeetingType
from .util import DAY


class OffMarkTests(TestCase):

    def test_cancelled_and_declined_are_off_and_closed_is_done(self):
        for state, tone in ((State.CANCELLED, 'off'), (State.DECLINED, 'off'), (State.CLOSED, 'done')):
            with self.subTest(state=state):
                self.assertEqual(next_step(Event2019Factory.create(state=state))[0], tone)

    def test_a_list_marks_only_an_event_called_off(self):
        template = Template('{% load status_marks %}{{ event|off_mark }}{{ event.status }}')
        cancelled = template.render(Context({'event': Event2019Factory.create(state=State.CANCELLED)}))
        closed = template.render(Context({'event': Event2019Factory.create(state=State.CLOSED)}))
        self.assertIn('bi-slash-circle', cancelled)
        self.assertNotIn('bi-slash-circle', closed)

    def test_the_calendars_draw_one_called_off_hollow(self):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(repo, 'static', 'css', 'lnl-theme.css'), encoding='utf-8') as f:
            css = f.read()
        # The class comes from the status's label (events/cal.py and events.html slugify it), so the style sheets
        # must spell it the same way
        word = slugify(State.CANCELLED.label)
        self.assertIn('.cal-status-%s,' % word, css)
        with open(os.path.join(repo, 'static', 'css', 'local_styles.css'), encoding='utf-8') as f:
            self.assertIn('.event-status-%s td' % word, f.read())
        # An event or a part of one that was called off is hollow and dashed, where a closed one is solid gray
        start = css.index(':is(.cal-kind-event, .cal-kind-part):is(.cal-status-canceled, .cal-status-declined)')
        hollow = css[start:css.index('}', start)]
        self.assertIn('background-color: transparent !important;', hollow)
        self.assertIn('border-style: dashed !important;', hollow)


class OffPageTests(ViewTestCase):

    def test_the_event_page_label_is_hollow_and_the_key_names_it(self):
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(state=State.CANCELLED)
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertContains(page, '<span class="lnl-status lnl-status-off"><span class="bi bi-slash-circle" '
                                  'aria-hidden="true"></span>Canceled</span>', html=True)
        calendar = self.client.get(reverse('events:list') + '?view=calendar', follow=True)  # the Calendar page
        self.assertNotContains(calendar, 'Canceled or declined')

    def test_a_canceled_event_whose_costs_are_billed_says_so_first(self):
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(state=State.REVIEWED, costs_billed=True, kind=EventKind.objects.get(name='Film'))
        event.datetime_start = event.datetime_end = timezone.now() - datetime.timedelta(days=2)
        event.save()
        words = '<span class="bi bi-slash-circle" aria-hidden="true"></span>Canceled · To be billed</span>'
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), words)
        words = off_mark(event) + event.status + '</span>'  # the lists' mark
        self.assertContains(self.client.get(reverse('projection:films') + '?when=past'), words)
        meeting = Meeting.objects.create(datetime=event.datetime_start, meeting_type=MeetingType.objects.create(name='General'))
        self.assertContains(self.client.get(reverse('meetings:detail', args=[meeting.pk])), words)


class CanceledWithCostsBilledTests(TestCase):
    def setUp(self):
        start = timezone.now() + 7 * DAY
        self.event = Event2019Factory.create(state=State.REVIEWED, costs_billed=True, datetime_start=start,
                                             datetime_end=start + DAY / 8)

    def test_it_is_among_the_called_off_and_not_the_upcoming(self):
        self.assertIn(self.event, LISTS['called-off'].events())
        self.assertNotIn(self.event, LISTS['upcoming'].events())

    def test_canceled_is_said_beside_its_status(self):
        drawn = Template('{% load status_marks %}{{ event|off_mark }}{{ event.status }}').render(
            Context({'event': self.event}))
        self.assertIn('bi-slash-circle', drawn)
        self.assertTrue(drawn.endswith('Canceled · To be billed'), drawn)
        self.assertEqual(next_step(self.event), ('attention', 'Canceled. Reviewed. Not billed yet.'))

    def test_with_nothing_to_bill_it_can_close_before_its_date(self):
        """As the job that closes them does (``jobs.close_unbilled``)."""
        self.event.kind = EventKind.for_purpose(EventKind.Purpose.TEST)
        self.event.kind.billable = False
        self.assertEqual(next_step(self.event)[1], 'Canceled. Reviewed. No bill needed; ready to close.')
