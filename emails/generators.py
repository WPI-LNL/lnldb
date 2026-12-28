"""Building and sending the site's emails: one generator class per kind of email, templates in
``site_tmpl/emails/``. Meeting notices, transfers and self-service requests have functions of their own."""
import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from data.models import ClubDetails


def render_text(template, context):
    """An email's plain-text part: the template rendered, with the blank lines its tags leave cut to one."""
    return re.sub(r'\n[ \t]*(\n[ \t]*)+\n', '\n\n', render_to_string(template, context)).strip() + '\n'


def one_line(subject):
    """A subject on one line. Django refuses to send one with a line break, and an event's name can hold one."""
    return ' '.join(str(subject).split())


def _email(template, subject, to, context, **headers):
    """An email from LNL with the text and HTML parts drawn from ``emails/<template>``."""
    email = EmailMultiAlternatives(one_line(subject), render_text('emails/%s.txt' % template, context),
                                   settings.DEFAULT_FROM_ADDR, to, **headers)
    email.attach_alternative(render_to_string('emails/%s.html' % template, context), "text/html")
    return email


def generate_notice_email(notice):
    """The email for a meeting notice (a ``MeetingAnnounce``)."""
    return _email('email_notice', notice.subject, [notice.email_to.email], {'object': notice},
                  reply_to=[ClubDetails.load().secretary_email])


def generate_notice_cc_email(notice):
    """The email with a crew chief meeting's crew list (a ``CCNoticeSend``)."""
    return _email('email_notice_cc', notice.subject, [notice.email_to.email], {'object': notice})


def generate_transfer_email(orgtransfer):
    """The email with the link that completes a client's handover (an ``OrganizationTransfer``)."""
    subject = "Client handover: %s" % orgtransfer.org.name
    to = [email for email in (orgtransfer.old_user_in_charge.email, orgtransfer.org.exec_email) if email]
    return _email('email_transfer', subject, to, {'object': orgtransfer, 'subject': subject},
                  bcc=[ClubDetails.load().webmaster_email])


def generate_selfservice_notice_email(context):
    """The email telling LNL that someone asked for a new client, from the form's data."""
    subject = "Client request"
    return _email('email_selfservice', subject, [ClubDetails.load().webmaster_email, ClubDetails.load().vp_email],
                  dict(context, subject=subject))


class DefaultLNLEmailGenerator:
    """An LNL email: a text part and (unless ``build_html`` is off) an HTML part, both from
    ``<template_basename>.txt`` and ``.html``. Attachments are dicts with ``name`` and ``file_handle`` (a PDF), or
    ready-made MIME parts such as a calendar invite. With no ``to_emails`` it goes to the club. The subclasses below fill in the template and context for one
    kind of email."""

    def __init__(self,
                 subject="LNL Notice",
                 to_emails=None,
                 cc=None,
                 bcc=None,
                 from_email=settings.DEFAULT_FROM_ADDR,
                 reply_to=None,
                 context=None,
                 template_basename="emails/email_generic",
                 build_html=True,
                 body=None,
                 attachments=None):
        if to_emails is None:
            to_emails = ClubDetails.load().email
        if isinstance(to_emails, str):
            to_emails = [to_emails]
        if context is None:
            context = {}
        if attachments is None:
            attachments = []
        subject = one_line(subject)
        context['subject'] = subject
        if body:
            context['body'] = body

        template_txt = "%s.txt" % template_basename
        content_txt = render_text(template_txt, context)
        self.email = EmailMultiAlternatives(subject, content_txt, from_email, to_emails, bcc=bcc, cc=cc,
                                            reply_to=reply_to)
        for a in attachments:
            # A dict gives its file; a MIME part has no 'file_handle' header, so it gives None and is attached whole.
            if a['file_handle']:
                self.email.attach(a['name'], a['file_handle'], "application/pdf")
            else:
                self.email.attach(a)

        if build_html:
            template_html = "%s.html" % template_basename
            content_html = render_to_string(template_html, context)
            self.email.attach_alternative(content_html, "text/html")

    def send(self):
        self.email.send()


class EventEmailGenerator(DefaultLNLEmailGenerator):
    """An email about one event, with the event's details under the message."""

    def __init__(self, event=None, subject="LNL Event", template_basename="emails/email_event", context=None, **kwargs):
        super().__init__(subject=subject, template_basename=template_basename,
                         context={**(context or {}), 'event': event}, **kwargs)


class CcAddEmailGenerator(DefaultLNLEmailGenerator):
    """"You're on the crew": sent to a new crew chief or assigned crew member with the workorder and a calendar invite."""

    def __init__(self, position, context=None, **kwargs):
        super().__init__(
            subject="You're a crew chief" if position.is_chief else "You're on the crew: %s" % position.job,
            to_emails=[position.person.email], template_basename="emails/email_ccadd",
            context={**(context or {}), 'position': position, 'event': position.event}, **kwargs)


class ReportReminderEmailGenerator(DefaultLNLEmailGenerator):
    """A reminder to write a crew chief report, enter the crew's hours or both, from a ``ReportReminder``. The
    subject is the same for each."""

    def __init__(self, reminder, context=None, **kwargs):
        super().__init__(subject="Crew chief report reminder", to_emails=[reminder.crew_chief.email],
                         template_basename="emails/email_reportreminder",
                         context={**(context or {}), 'reminder': reminder}, **kwargs)


class BillingEmailGenerator(EventEmailGenerator):
    """A bill sent to a client. The Treasurer gets a copy, and any reply."""

    def __init__(self, event=None, subject="Invoice for LNL Services", **kwargs):
        super().__init__(event, subject, template_basename="emails/email_billing", bcc=[ClubDetails.load().treasurer_email],
                         reply_to=[ClubDetails.load().treasurer_email], **kwargs)


class SurveyEmailGenerator(EventEmailGenerator):
    """The post-event survey invitation. The VP's list gets a copy."""

    def __init__(self, event, subject="Post-event survey for your recent event", context=None, group=None, **kwargs):
        """With ``group``, the group's one survey, about all its events; ``event`` is the one it is kept on."""
        from events.surveys import group_key_for, key_for
        super().__init__(event, subject, template_basename="emails/email_survey", bcc=[ClubDetails.load().vp_list_email],
                         context={**(context or {}), 'group': group,
                                  'survey_key': group_key_for(group) if group else key_for(event)}, **kwargs)

