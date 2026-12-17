"""Web versions of meeting notices and crew lists, found by their notice's UUID (no login: the link is in the
email, which goes to a mailing list), and the officers' preview of every email with invented data."""
import re

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.views.generic.detail import DetailView

from helpers.challenges import is_officer_or_superuser

from . import previews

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


def _officers_only(request):
    if not is_officer_or_superuser(request.user):
        raise PermissionDenied


@login_required
def preview_list(request):
    """Every email the site sends, each opened with invented data. Nothing is sent."""
    _officers_only(request)
    return render(request, 'emails/preview_list.html', {'samples': previews.SAMPLES})


@login_required
def preview(request, key):
    """One email: its subject, the HTML as a mail client shows it, and the plain-text part."""
    _officers_only(request)
    try:
        subject, _, text = previews.build(key)
    except StopIteration:
        raise Http404
    label = next(sample[1] for sample in previews.SAMPLES if sample[0] == key)
    return render(request, 'emails/preview.html', {'key': key, 'label': label, 'subject': subject, 'text': text})


@login_required
def preview_html(request, key):
    """The HTML alone, for the preview's frame. ``?nostyle=1`` drops the <style> block, as some versions of Outlook
    and Gmail do, to show what the inline styles hold up on their own."""
    _officers_only(request)
    try:
        _, html, _ = previews.build(key)
    except StopIteration:
        raise Http404
    if request.GET.get('nostyle'):
        html = re.sub(r'<style>.*?</style>', '', html, flags=re.S)
    response = HttpResponse(html)
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return response
