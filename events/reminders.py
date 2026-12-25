"""Reminding crew chiefs to write their report and enter their crew's hours, by email, Slack or both, as their preferences
say. An officer can send one by hand, and a scheduled job sends them after each event (``events/jobs.py``)."""
from django.utils.text import slugify

from accounts.models import UserPreferences
from emails.generators import ReportReminderEmailGenerator
from events.models import ReportReminder, get_host
from events.reports import write_url
from events.tell import slack
from pdfs.views import generate_pdfs_standalone
from slack.views import cc_report_reminder


def remind(person, event=None, group=None, by=None, report=True, hours=True):
    """Remind someone about an event, or about the one report they owe a group. ``report`` and ``hours`` say which is
    missing. Someone who sends one to themselves (``by``) gets none if they turned off notices about what they do
    themselves. Returns whether it was sent."""
    prefs, _ = UserPreferences.objects.get_or_create(user=person)
    if by == person and prefs.ignore_user_action:
        return False
    reminder = ReportReminder.objects.create(event=event, group=group, crew_chief=person)
    try:
        _send(reminder, prefs.cc_report_reminders, report, hours)
    except Exception:
        reminder.delete()  # so the next run tries again
        raise
    return True


def _send(reminder, ways, report, hours):
    """Send one reminder by email (``email``), Slack (``slack``) or both (``all``)."""
    person, event, group = reminder.crew_chief, reminder.event, reminder.group
    about = event or group
    if ways in ('email', 'all') and person.email:
        attachments = [{'file_handle': generate_pdfs_standalone([event.pk]),
                        'name': '%s.workorder.pdf' % slugify(event.event_name)}] if event is not None else []
        ReportReminderEmailGenerator(reminder=reminder, attachments=attachments, context={
            'about': about, 'event': event, 'report': report, 'hours': hours and event is not None,
            'write_url': write_url(event, group)}).send()
    if ways in ('slack', 'all'):
        if event is not None and report:
            slack(person, 'You still owe a CC report for %s.' % about,
                  content=cc_report_reminder(reminder))
        else:
            slack(person, 'Finish the %s for %s: %s%s' % (
                'crew chief report' if report else 'crew hours', about, get_host(), write_url(event, group)))
