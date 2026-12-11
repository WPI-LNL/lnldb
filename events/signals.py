"""Tells a person when they are given a position on an event. A crew chief gets an email with the workorder PDF and a
calendar invite, a Slack message, or both, as their preferences say; anyone else a short message the same way. A position
on a whole group is one message about the group, not one for each of its events."""
from django.db.models.signals import post_save, pre_save
from email.mime.base import MIMEBase
from email.encoders import encode_base64
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import UserPreferences
from emails.generators import CcAddEmailGenerator, DefaultLNLEmailGenerator
from events.models import EventCCInstance, Position, get_host
from events.cal import generate_ics, EventAttendee
from pdfs.views import generate_pdfs_standalone
from slack.views import cc_add_notification
from slack.api import lookup_user, slack_post

__all__ = [
    'email_cc_notification',
]


def ways_to_tell(user):
    """How someone wants to hear about being put on an event: some of ``email`` and ``slack``."""
    return UserPreferences.objects.get_or_create(user=user)[0].cc_add_subscriptions or []


@receiver(post_save, sender=EventCCInstance)
def email_cc_notification(sender, instance, created, raw=False, **kwargs):
    """ Sends an email or Slack message to a crew chief to notify them of being made one """
    if created and not raw and not getattr(instance.position, 'told_with_group', False):
        wants = ways_to_tell(instance.crew_chief)
        if 'email' in wants and instance.crew_chief.email:
            i = instance

            event = i.event
            pdf_handle = generate_pdfs_standalone([event.id])
            filename = "%s.workorder.pdf" % slugify(event.event_name)
            attachments = [{"file_handle": pdf_handle, "name": filename}]

            # A calendar invite as an attachment, in the form Outlook accepts.
            chief = EventAttendee(event, i.crew_chief)
            invite_filename = '%s.invite.ics' % slugify(event.event_name)
            invite = MIMEBase('text', "calendar", method="PUBLISH", name=invite_filename)
            invite.set_payload(generate_ics([event], [chief]))
            encode_base64(invite)
            invite.add_header('Content-Description', invite_filename)
            invite.add_header('Content-class', "urn:content-classes:calendarmessage")
            invite.add_header('Filename', invite_filename)
            invite.add_header('Path', invite_filename)
            attachments.append(invite)

            if i.setup_start:
                local = timezone.localtime(i.setup_start)
                local_formatted = local.strftime("%A %B %d at %I:%M %p")
            else:
                local_formatted = "a time of your choice "

            context = {
                    "is_new_cc": i.crew_chief.ccinstances.count() == 1
                    }

            e = CcAddEmailGenerator(ccinstance=i, attachments=attachments, context=context)
            e.send()
        if 'slack' in wants:
            blocks = cc_add_notification(instance)
            slack_user = lookup_user(instance.crew_chief.email)
            if slack_user:
                message = "You've been added as a crew chief for the event %s." % instance.event.event_name
                slack_post(slack_user, text=message, content=blocks)


@receiver(pre_save, sender=Position)
def remember_who_had_it(sender, instance, raw=False, **kwargs):
    """Notice whether a position is about to go to someone new."""
    before = None if instance.pk is None else sender.objects.filter(pk=instance.pk).values_list('person', flat=True).first()
    instance._new_person = not raw and instance.person_id is not None and instance.person_id != before


@receiver(post_save, sender=Position)
def tell_named_position(sender, instance, **kwargs):
    """Tell someone they have been given a position other than lead, the way they asked to hear about being crew chief.
    A lead hears through their crew chief row, above."""
    event, group = instance.event, instance.group
    if not getattr(instance, '_new_person', False) or getattr(instance, 'told_with_group', False) \
            or event is not None and (instance.role.is_lead or event.is_test):
        return
    wants = ways_to_tell(instance.person)
    if event is not None:
        what, path = event.event_name, reverse('events:detail', args=[event.pk])
        words = "You are %s for %s, on %s in %s." % (instance.role, what, event.datetime_nice, event.location)
    else:
        what, path = group.name, group.get_absolute_url()
        words = "You are %s for every event in %s." % (instance.role, what)
    if instance.note:
        words += " " + instance.note
    if 'email' in wants and instance.person.email:
        DefaultLNLEmailGenerator(
            subject="%s for %s" % (instance.role, what), to_emails=[instance.person.email],
            body="%s\n\n%s%s" % (words, get_host(), path)).send()
    if 'slack' in wants:
        slack_user = lookup_user(instance.person.email)
        if slack_user:
            slack_post(slack_user, text=words)


# @receiver(post_save, sender=settings.AUTH_USER_MODEL)
# def initial_user_create_notify(sender, instance, created, raw=False, **kwargs):
#     if created and not raw:
#         i = instance
#         email_body = """
#         A new user has joined LNLDB:
#         %s (%s)
#         """ % (i.username, i.email)

#         e = DLEG(subject="LNL User Joined", to_emails=[settings.EMAIL_TARGET_S], body=email_body)
#         e.send()
