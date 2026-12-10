"""Web versions of meeting notices and crew lists, found by their notice's UUID. No login: the link is in the
email, which goes to a mailing list."""
from django.views.generic.detail import DetailView

from meetings.models import CCNoticeSend, MeetingAnnounce


class MeetingAnnounceView(DetailView):
    """ Web version of a meeting announcement email """
    model = MeetingAnnounce
    slug_field = "uuid"
    template_name = "emails/email_notice.html"


class MeetingAnnounceCCView(DetailView):
    """ Web version of a crew chief meeting notice email """
    model = CCNoticeSend
    slug_field = "uuid"
    template_name = "emails/email_notice_cc.html"
