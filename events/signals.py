"""Tells a person when they are given a position on an event. A crew chief gets an email with the workorder PDF and a
calendar invite, a Slack message, or both, as their preferences say; anyone else a short message the same way. A position
on a whole group is one message about the group, not one for each of its events."""
from django.db.models.signals import post_save, pre_save
from email.mime.base import MIMEBase
from email.encoders import encode_base64
from django.dispatch import receiver
from django.utils.text import slugify

from emails.generators import CcAddEmailGenerator
from events.models import Position
from events.cal import generate_ics, EventAttendee
from events.tell import later, link_to, slack, tell, ways
from pdfs.views import generate_pdfs_standalone
from slack.views import cc_add_notification

__all__ = [
    'tell_position',
]


def tell_lead(position):
    """Tell someone they are an event's crew chief: an email with the workorder and a calendar invite, Slack, or both."""
    event, person = position.event, position.person
    wants = ways(person)
    if 'email' in wants and person.email:
        attachments = [{"file_handle": generate_pdfs_standalone([event.id]),
                        "name": "%s.workorder.pdf" % slugify(event.event_name)}]

        # A calendar invite as an attachment, in the form Outlook accepts.
        invite_filename = '%s.invite.ics' % slugify(event.event_name)
        invite = MIMEBase('text', "calendar", method="PUBLISH", name=invite_filename)
        invite.set_payload(generate_ics([event], [EventAttendee(event, person)]))
        encode_base64(invite)
        invite.add_header('Content-Description', invite_filename)
        invite.add_header('Content-class', "urn:content-classes:calendarmessage")
        invite.add_header('Filename', invite_filename)
        invite.add_header('Path', invite_filename)
        attachments.append(invite)

        first = not Position.objects.filter(person=person, role__is_lead=True, event__isnull=False).exclude(
            pk=position.pk).exists()
        CcAddEmailGenerator(position=position, attachments=attachments, context={"is_new_cc": first}).send()
    if 'slack' in wants:
        slack(person, "You've been added as a crew chief for the event %s." % event.event_name,
              content=cc_add_notification(position))


@receiver(pre_save, sender=Position)
def remember_who_had_it(sender, instance, raw=False, **kwargs):
    """Notice whether a position is about to go to someone new."""
    before = None if instance.pk is None else sender.objects.filter(pk=instance.pk).values_list('person', flat=True).first()
    instance._new_person = not raw and instance.person_id is not None and instance.person_id != before


@receiver(post_save, sender=Position)
def tell_position(sender, instance, **kwargs):
    """Tell someone they have been given a position, the way they asked to hear about being crew chief, once it is saved."""
    event, group = instance.event, instance.group
    if not getattr(instance, '_new_person', False) or getattr(instance, 'told_with_group', False) \
            or event is not None and event.is_test:
        return
    if event is not None and instance.role.is_lead:
        later(lambda: tell_lead(instance))
        return
    if event is not None:
        what, page = event.event_name, event
        words = "You are %s for %s, on %s in %s." % (instance.role, what, event.datetime_nice, event.location)
    else:
        what, page = group.name, group
        words = "You are %s for every event in %s." % (instance.role, what)
    if instance.note:
        words += " " + instance.note
    tell([instance.person], "%s for %s" % (instance.role, what), "%s\n\n%s" % (words, link_to(page)))
