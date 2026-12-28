"""Who hears that an event was edited, and what they are told. The pages that change an event (Edit, services, the
lists of charges, the pull list, files) call these once the change is made. Each sends after the change is saved for
good (``tell.later``). The caller leaves test events out. Nobody is told about an edit of their own.

The VP's list hears at once only of what is big (``BIG``: when, where, or what it costs; ``notices.py`` tells it of a
cancellation). The rest comes in one email a day (``jobs.edit_summary``), which reads the events' history
(``small_edits``).

Who hears about a change of status is in ``notices.py``.
"""
import functools

from django.db.models import Q
from django.forms.utils import pretty_name
from reversion.models import Version

from data.models import ClubDetails
from emails.generators import EventEmailGenerator
from events.crew import coming_chiefs
from events.models import BaseEvent, Event, Event2019
from events.tell import following, later, preferences_of, slack
from slack.views import event_edited_notification

#: The changes the VP's list hears about at once: fields of the event forms, ``services``, and ``charges``, which is
#: what every list of charges is called here.
BIG = {'datetime_start', 'datetime_end', 'datetime_setup_complete', 'time_unknown', 'location',
       'services', 'charges', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded', 'lnl_own',
       'lighting', 'sound', 'projection', 'otherservices'}
#: How the history names the lists that are always big (one-off charges were *billing charges* until December 2026). The
#: other edits it names start with one of ``SMALL``.
BIG_LISTS = ('Edited services', 'Edited extras', 'Edited sub-rentals', 'Edited one-off charges',
             'Edited billing charges', 'Edited the gear and prices')
SMALL = ('Edited', 'Changed with the group', 'Added to the group', 'Taken out of the group', 'Copied the pull list')


def tell_of_edit(event, editor, changed, had_projection, labels, moved=''):
    """After an edit (the Edit page, or the services page with ``changed`` of ``['services']``): email the VP if it is
    big, the Head Projectionist if it is or was a film, the Treasurer once it is reviewed, and tell each crew chief who
    asked to hear about one of the fields that changed, by email, Slack or both. ``labels`` is what the message calls
    those fields, and ``moved`` a sentence on when it was and is now (``moving.Before``). Returns the chiefs who are told, so
    nobody hears of the same save twice."""
    bcc = [ClubDetails.load().vp_list_email] if BIG & set(changed) else []
    if had_projection or event.has_projection:
        bcc.append(ClubDetails.load().hp_email)
    # One message for every chief, written when the first is sent: writing it asks Slack who the editor is
    blocks = functools.cache(lambda: event_edited_notification(event, editor, labels))
    leads = {lead.person for lead in coming_chiefs(event)} - {editor}
    prefs = preferences_of(leads)  # one read, however many chiefs there are
    told = set()

    def on_slack(lead, emailed):
        # Slack alone, and Slack can't find them: the email the others get, as for any other message
        if not slack(lead, "%s was just edited" % event.event_name, content=blocks()) and not emailed and lead.email:
            EventEmailGenerator(event=event, subject=subject, body=body, to_emails=[lead.email]).send()

    for lead in leads:
        methods = following(lead, editor, changed, prefs[lead])
        if lead.email and 'email' in methods:
            bcc.append(lead.email)
            told.add(lead)
        if 'slack' in methods:
            told.add(lead)
            later(lambda lead=lead, emailed=lead.email and 'email' in methods: on_slack(lead, emailed))
    subject, when = "Event edited", ""
    if event.reviewed:
        subject, when = "Reviewed event edited", " after the event was reviewed for billing"
        bcc.append(ClubDetails.load().treasurer_email)
    elif event.approved:
        subject, when = "Confirmed event edited", " after the event was confirmed"
    body = "%s edited this event%s." % (editor.get_full_name(), when)
    if labels:
        body += "\nFields changed: " + ", ".join(labels)
    if moved:
        body += "\n" + moved
    if bcc:
        later(lambda: EventEmailGenerator(event=event, subject=subject, body=body, to_emails=[], bcc=bcc).send())
    return told


def tell_of_charges(event, editor, label):
    """After one of the lists of charges changed: tell the VP, and once the event is reviewed for billing, the Treasurer
    and whoever else hears of an edit. ``label`` is what the message says changed."""
    if event.is_test:
        return
    if event.reviewed:
        tell_of_edit(event, editor, ['charges'], event.has_projection, [label])
    else:
        later(EventEmailGenerator(event=event, subject="Event charges changed", to_emails=[ClubDetails.load().vp_list_email],
                                  body="%s changed what this event costs.\nChanged: %s" % (
                                      editor.get_full_name(), label)).send)


def tell_of_files(event, editor):
    """Email the Head Projectionist, if it is a film, and the crew chiefs that the event's files changed. Every chief
    but the editor hears, whatever fields they follow: files are not one of the fields in Preferences."""
    to = [ClubDetails.load().hp_email] if event.has_projection else []
    to += [lead.email for lead in {lead.person for lead in coming_chiefs(event)} - {editor} if lead.email]
    if to:
        later(EventEmailGenerator(event=event, subject="Event files changed", to_emails=to,
                                  body="%s changed this event's files." % editor.get_full_name()).send)


def _big_labels():
    """What the event forms call the ``BIG`` fields, which is how the history says they changed."""
    from events.forms import InternalEventForm, InternalEventForm2019  # forms are only needed for their labels
    return {str(form.base_fields[name].label or pretty_name(name))
            for form in (InternalEventForm, InternalEventForm2019) for name in BIG & set(form.base_fields)}


def small_edits(since, until):
    """The edits made after ``since``, up to ``until``, that the VP's list wasn't told of at once, from the events'
    history: ``{event: [(when, who, what changed), ...]}``, the soonest event and the earliest edit first."""
    named = Q()
    for words in SMALL:
        named |= Q(revision__comment__startswith=words)
    big, found = _big_labels(), {}
    versions = Version.objects.get_for_model(Event2019) | Version.objects.get_for_model(Event)
    for version in (versions.filter(
            named, revision__date_created__gt=since, revision__date_created__lte=until, revision__user__isnull=False)
            .exclude(revision__comment__in=BIG_LISTS).select_related('revision__user').defer('serialized_data')
            .order_by('revision__date_created', 'pk')):
        revision = version.revision
        what, _, fields = revision.comment.partition(' - Fields changed: ')
        if not big & set(fields.split(', ')):
            found.setdefault(int(version.object_id), []).append((revision.date_created, revision.user, fields or what))
    events = BaseEvent.objects.filter(pk__in=found).select_related('kind').order_by('datetime_start', 'pk')
    return {event: found[event.pk] for event in events if not event.is_test}
