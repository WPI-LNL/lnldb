"""Who hears that an event was edited, and what they are told. The pages that change an event (Edit, services, the
lists of charges, the pull list, files) call these once the change is made. Each sends after the change is saved for
good (``tell.later``). The caller leaves test events out.

Who hears about a change of status is in ``notices.py``.
"""
import functools

from django.conf import settings

from emails.generators import EventEmailGenerator
from events.tell import following, later, preferences_of, slack
from slack.views import event_edited_notification


def tell_of_edit(event, editor, changed, had_projection, labels):
    """After an edit (the Edit page, or the services page with ``changed`` of ``['services']``): email the VP, the Head
    Projectionist if it is or was a film, the Treasurer once it is reviewed, and tell each crew chief who asked to hear
    about one of the fields that changed, by email, Slack or both. ``labels`` is what the message calls those fields."""
    bcc = [settings.EMAIL_TARGET_VP_DB]
    if had_projection or event.has_projection:
        bcc.append(settings.EMAIL_TARGET_HP)
    # One message for every chief, written when the first is sent: writing it asks Slack who the editor is
    blocks = functools.cache(lambda: event_edited_notification(event, editor, labels))
    leads = {lead.person for lead in event.chiefs}
    # One read, however many chiefs there are. An editor with no address is never asked about, as before.
    prefs = preferences_of([*leads, *([editor] if editor.email else [])])
    for lead in leads:
        methods = following(lead, editor, changed, prefs[lead])
        if lead.email and 'email' in methods:
            bcc.append(lead.email)
        if 'slack' in methods:
            later(lambda lead=lead: slack(lead, "%s was just edited" % event.event_name,
                                          content=blocks()))
    subject, when = "Event edited", ""
    if event.reviewed:
        subject, when = "Reviewed event edited", " after the event was reviewed for billing"
        bcc.append(settings.EMAIL_TARGET_T)
    elif event.approved:
        subject, when = "Confirmed event edited", " after the event was confirmed"
    body = "%s edited this event%s." % (editor.get_full_name(), when)
    if labels:
        body += "\nFields changed: " + ", ".join(labels)
    to = [editor.email] if editor.email and 'email' in following(editor, editor, changed, prefs[editor]) else []
    later(lambda: EventEmailGenerator(event=event, subject=subject, to_emails=to, body=body, bcc=bcc).send())


def tell_of_charges(event, editor, label):
    """After the charges on an event already reviewed for billing changed: tell the Treasurer and whoever else hears of
    an edit. ``label`` is what the message says changed."""
    if event.reviewed and not event.is_test:
        tell_of_edit(event, editor, [], event.has_projection, [label])


def tell_of_files(event, editor):
    """Email the VP, the Head Projectionist if it is a film, and the crew chiefs that the event's files changed. A
    chief who made the change hears too, unless they turned off emails about what they do themselves. Every chief hears, whatever fields
    they follow: files are not one of the fields in Preferences."""
    to = [settings.EMAIL_TARGET_VP_DB]
    if event.has_projection:
        to.append(settings.EMAIL_TARGET_HP)
    leads = {lead.person for lead in event.chiefs}
    prefs = preferences_of(lead for lead in leads if lead.email)
    for lead in leads:
        if lead.email and (not prefs[lead].ignore_user_action or lead != editor):
            to.append(lead.email)
    later(EventEmailGenerator(event=event, subject="Event files changed", to_emails=to,
                              body="%s changed this event's files." % editor.get_full_name()).send)
