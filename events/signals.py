"""Tells a person when they are put on an event's crew. Crew chiefs and assigned crew alike get an email with the workorder
PDF and their calendar entries (``events.invites``, unless Preferences turns them off), a Slack message, or both, as
their preferences say, since both are expected to show up. A
place on a whole group's crew is one short message about the group, not one for each of its events.

Also forgets the kept terms when a ``Term`` row changes (``forget_terms``)."""
from django.db.models.signals import post_delete, post_save, pre_save
from email.mime.base import MIMEBase
from email.encoders import encode_base64
from django.dispatch import receiver
from django.utils.text import slugify

from emails.generators import CcAddEmailGenerator
from events import invites, terms
from events.models import Position, Term
from events.cal import generate_ics, EventAttendee
from events.tell import later, link_to, preferences_of, slack, tell, ways
from pdfs.views import generate_pdfs_standalone
from slack.views import cc_add_notification

__all__ = [
    'tell_position',
]


def tell_crew_member(position):
    """Tell someone they are on an event's crew: an email with the workorder and a calendar invite, Slack, or both.
    Nobody is told through a deactivated account."""
    event, person = position.event, position.person
    if not person.is_active:
        return
    wants = ways(person)
    if 'email' in wants and person.email:
        # Made once for everyone put on the event in one save: a crew form's rows share the event they are on.
        pdf = getattr(event, '_workorder_pdf', None) or generate_pdfs_standalone([event.id])
        event._workorder_pdf = pdf
        attachments = [{"file_handle": pdf,
                        "name": "%s.workorder.pdf" % slugify(event.event_name)}]

        # Their calendar entries as an attachment, in the form Outlook accepts.
        found = invites.entries(person, event) if preferences_of([person])[person].crew_invites else []
        if found:
            invite_filename = '%s.invite.ics' % slugify(event.event_name)
            invite = MIMEBase('text', "calendar", method="PUBLISH", name=invite_filename)
            invite.set_payload(generate_ics(found, [EventAttendee(entry, person) for entry in found]))
            encode_base64(invite)
            invite.add_header('Content-Description', invite_filename)
            invite.add_header('Content-class', "urn:content-classes:calendarmessage")
            invite.add_header('Filename', invite_filename)
            invite.add_header('Path', invite_filename)
            attachments.append(invite)

        first = position.is_chief and not Position.objects.filter(
            person=person, tier=Position.CHIEF, event__isnull=False).exclude(pk=position.pk).exists()
        CcAddEmailGenerator(position=position, attachments=attachments, context={"is_new_cc": first}).send()
    if 'slack' in wants:
        slack(person, "You've been added as %s for the event %s." % (
            'a crew chief' if position.is_chief else position.job, event.event_name), content=cc_add_notification(position))


@receiver(pre_save, sender=Position)
def remember_who_had_it(sender, instance, raw=False, **kwargs):
    """Notice whether a position is about to go to someone new. Someone who already has another row on the same event or
    group (another department) has had the workorder and invite, so they aren't told again."""
    before = None if instance.pk is None else sender.objects.filter(pk=instance.pk).values_list('person', flat=True).first()
    instance._new_person = not raw and instance.person_id is not None and instance.person_id != before
    if instance._new_person:
        same = sender.objects.filter(person=instance.person_id).exclude(pk=instance.pk)
        same = same.filter(event=instance.event_id) if instance.event_id else same.filter(group=instance.group_id)
        instance._new_person = not same.exists()


@receiver(post_save, sender=Position)
def tell_position(sender, instance, **kwargs):
    """Tell someone they have been put on a crew, the way they asked to hear about that, once it is saved."""
    event, group = instance.event, instance.group
    if not getattr(instance, '_new_person', False) or getattr(instance, 'told_with_group', False) \
            or event is not None and event.is_test:
        return
    if event is not None:
        later(lambda: tell_crew_member(instance))
        return
    later(lambda: tell_group_member(instance, group))


def tell_group_member(position, group):
    """Tell someone they are on the crew of every event in a group, in one short message. Its words are worked out once
    the change is saved, so they name the role given with it."""
    words = "You are %s for every event in %s." % (position.job, group.name)
    tell([position.person], "%s for %s" % (position.job, group.name), "%s\n\n%s" % (words, link_to(group)))


@receiver([post_save, post_delete], sender=Term)
def forget_terms(sender, **kwargs):
    """A term changed, so which term each day counts in may have too (``events/terms.py``)."""
    terms.forget()
