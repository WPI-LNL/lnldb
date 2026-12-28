"""Who hears that an event was edited: at once, or in the day's summary (``events/edits.py``)."""
import datetime
from unittest import mock

import reversion
from django.core import mail
from django.forms.utils import pretty_name
from django.test import TestCase
from django.utils import timezone

from data.models import ClubDetails
from data.models import JobRun
from events import edits, jobs
from events.models import EventKind
from events.states import State

from .generators import Event2019Factory, UserFactory, crew_row


class AtOnceTests(TestCase):
    def setUp(self):
        self.editor = UserFactory.create(email='editor@example.com')
        self.event = Event2019Factory.create(event_name='Gala', state=State.CONFIRMED)

    def told(self, tell, *args):
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            tell(*args)
        return sorted(address for message in mail.outbox for address in message.recipients())

    def edit(self, *changed):
        return self.told(edits.tell_of_edit, self.event, self.editor, list(changed), False, list(changed))

    def test_the_vps_list_hears_only_of_big_changes(self):
        for changed in ('datetime_start', 'location', 'services', 'pricelist'):
            self.assertEqual(self.edit('description', changed), [ClubDetails().vp_list_email])
        self.assertEqual(self.edit('description'), [])
        self.assertEqual(self.told(edits.tell_of_charges, self.event, self.editor, 'Extras'), [ClubDetails().vp_list_email])
        self.assertEqual(self.told(edits.tell_of_files, self.event, self.editor), [])

    def test_the_treasurer_and_the_head_projectionist_hear_of_every_edit(self):
        self.event.state = State.REVIEWED
        self.assertEqual(self.edit('description'), [ClubDetails().treasurer_email])
        self.event.state, self.event.kind = State.CONFIRMED, EventKind.for_purpose(EventKind.Purpose.FILM)
        self.event.save()
        self.assertEqual(self.edit('description'), [ClubDetails().hp_email])

    def test_nobody_hears_of_their_own_edit(self):
        chief = UserFactory.create(email='chief@example.com')
        for person in (chief, self.editor):
            crew_row(event=self.event, tier='chief', person=person)
        self.assertEqual(self.edit('location'), ['chief@example.com', ClubDetails().vp_list_email])
        self.assertEqual(self.told(edits.tell_of_files, self.event, self.editor), ['chief@example.com'])


    def test_a_chief_on_slack_alone_whom_slack_cant_find_is_emailed(self):
        from accounts.models import UserPreferences
        chief = UserFactory.create(email='chief@example.com')
        crew_row(event=self.event, tier='chief', person=chief)
        UserPreferences.objects.update_or_create(user=chief, defaults={
            'event_edited_field_subscriptions': ['location'], 'event_edited_notification_methods': 'slack'})
        with mock.patch('events.edits.slack', return_value=False):
            self.assertIn('chief@example.com', self.edit('location'))
        with mock.patch('events.edits.slack', return_value=True):
            self.assertNotIn('chief@example.com', self.edit('location'))


class SummaryTests(TestCase):
    def setUp(self):
        self.editor = UserFactory.create(first_name='Riley', last_name='Moss')
        self.event = Event2019Factory.create(event_name='Gala', state=State.CONFIRMED)
        self.now = timezone.now()

    def edit(self, comment, event=None, ago=1):
        with reversion.create_revision():
            (event or self.event).save()
            reversion.set_user(self.editor)
            reversion.set_comment(comment)
            reversion.set_date_created(self.now - datetime.timedelta(hours=ago))

    def summary(self):
        mail.outbox = []
        jobs.edit_summary()
        return [message.body for message in mail.outbox]

    def test_the_small_edits_in_one_email_and_only_once(self):
        self.edit('Edited - Fields changed: Description')
        self.edit('Edited attachments')
        self.edit('Edited the crew', Event2019Factory.create(event_name='Formal'))
        body, = self.summary()
        for words in ('Gala', 'Formal', 'Riley Moss', 'Description', 'Edited attachments', 'Edited the crew'):
            self.assertIn(words, body)
        self.assertEqual(mail.outbox[0].recipients(), [ClubDetails().vp_list_email])
        self.assertEqual(self.summary(), [])

    def test_what_was_told_at_once_is_left_out(self):
        from events.forms import InternalEventForm2019
        starts, place = (InternalEventForm2019.base_fields[name].label or pretty_name(name)
                         for name in ('datetime_start', 'location'))
        for comment in ('Edited services', 'Edited billing charges', 'Edited one-off charges', 'Edited the gear and prices', 'Canceled',
                        'Edited - Fields changed: Description, %s' % starts, 'Edited - Fields changed: %s' % place):
            self.edit(comment)
        self.edit('Edited', Event2019Factory.create(event_name='A joke', test_event=True))
        self.edit('Edited', ago=48)
        self.assertEqual(self.summary(), [])

    def test_no_label_of_a_big_field_would_be_split(self):
        self.assertFalse([label for label in edits._big_labels() if ', ' in label])

    def test_one_that_cannot_be_sent_is_in_the_next(self):
        self.edit('Edited attachments')
        with mock.patch('events.jobs.tell_exec_now', side_effect=OSError('mail is down')):
            self.assertRaises(OSError, jobs.edit_summary)
        self.assertEqual(len(self.summary()), 1)
        self.assertEqual(JobRun.objects.filter(name=jobs.SUMMARIZED).count(), 1)
