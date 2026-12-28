"""Web versions of meeting notices and crew lists, found by their notice's UUID (no login: the link is in the
email, which goes to a mailing list) with a notice's calendar file, the officers' preview of every email with
invented data, and the editor of the letters (``emails/letters.py``): their words, a live preview, a test send to the
editor and their history."""
import re

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMultiAlternatives
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.html import format_html
from django.views.decorators.http import require_POST
from easymde.widgets import EasyMDEEditor
from reversion.models import Version
from django.views.generic.detail import DetailView

from data.since_opened import SinceOpened
from events.cal import generate_ics
from events.models import get_host
from helpers.challenges import is_officer_or_superuser

from . import letters, previews
from .models import Letter

from meetings.models import CCNoticeSend, MeetingAnnounce


class MeetingAnnounceView(DetailView):
    """ Web version of a meeting announcement email """
    model = MeetingAnnounce
    slug_field = "uuid"
    template_name = "emails/email_notice.html"


def meeting_calendar(request, slug):
    """ The *Add to calendar* link on a meeting announcement: the meeting's name, place and times as a calendar file, for
    anyone, as the announcement's page is. It links to that page, not to the meeting's, which is for members """
    notice = get_object_or_404(MeetingAnnounce.objects.select_related('meeting__meeting_type', 'meeting__location'),
                               uuid=slug)
    page = get_host() + reverse('emails:pre-meeting', args=[notice.uuid])
    notice.meeting.cal_link = lambda: page
    return HttpResponse(generate_ics([notice.meeting], None), content_type='text/calendar', headers={
        'Content-Disposition': 'attachment; filename=meeting.ics'})


class MeetingAnnounceCCView(DetailView):
    """ Web version of a crew chief meeting notice email """
    model = CCNoticeSend
    slug_field = "uuid"
    template_name = "emails/email_notice_cc.html"


def _officers_only(request):
    if not is_officer_or_superuser(request.user):
        raise PermissionDenied


def _may_edit(request, key):
    return key in letters.KINDS and request.user.has_perm(letters.KINDS[key].perm)


def _preview_allowed(request, key):
    """Officers may look at every email, and whoever may edit a letter at that one."""
    if not _may_edit(request, key):
        _officers_only(request)


@login_required
def preview_list(request):
    """Every email the site sends, each opened with invented data. Nothing is sent."""
    _officers_only(request)
    editable = {key for key, kind in letters.KINDS.items() if request.user.has_perm(kind.perm)}
    saved = letters.every_words()
    # A letter's subject as it is saved now, filled in with the invented names; the rest are fixed in code.
    samples = [(key, sample.label, letters.fill_subject(saved[key][0], previews.sample_values(key))
                if key in letters.KINDS and letters.KINDS[key].subject is not None else sample.subject)
               for key, sample in previews.SAMPLES.items()]
    return render(request, 'emails/preview_list.html', {'samples': samples, 'editable': editable})


@login_required
def preview(request, key):
    """One email: its subject, the HTML as a mail client shows it, and the plain-text part."""
    _preview_allowed(request, key)
    if key not in previews.SAMPLES:
        raise Http404
    subject, _, text = previews.build(key, _saved(key))
    label = previews.SAMPLES[key].label
    return render(request, 'emails/preview.html', {'key': key, 'label': label, 'subject': subject, 'text': text,
                                                   'slack': _is_slack(key),
                                                   'may_edit': _may_edit(request, key),
                                                   'may_list': is_officer_or_superuser(request.user)})


@login_required
def preview_html(request, key):
    """The HTML alone, for the preview's frame. ``?nostyle=1`` drops the <style> block, as some versions of Outlook
    and Gmail do, to show what the inline styles hold up on their own."""
    _preview_allowed(request, key)
    if key not in previews.SAMPLES:
        raise Http404
    html = _drawn(key, _saved(key))
    if request.GET.get('nostyle'):
        html = re.sub(r'<style>.*?</style>', '', html, flags=re.S)
    return _framed(html)


def _is_slack(key):
    return key in letters.KINDS and letters.KINDS[key].slack


def _drawn(key, words):
    """A sample's HTML. A Slack message is no email, so it is only its words, as typed."""
    _, html, text = previews.build(key, words)
    if _is_slack(key):
        return format_html('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Slack message</title></head>'
                           '<body><pre style="white-space:pre-wrap;">{}</pre></body></html>', text)
    return html


def _framed(html):
    """An email's HTML as an answer this site's own pages may show in a frame: the preview's and the editor's."""
    response = HttpResponse(html)
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return response


def _saved(key):
    """A letter's saved words, for drawing it in the preview; None for an email that isn't a letter."""
    return letters.words(key) if key in letters.KINDS else None


class LetterForm(SinceOpened, forms.Form):
    """A letter's words. Placeholders it doesn't offer, or one it should have and lacks, stop the save until *Save
    anyway* is ticked (hard to get wrong, never impossible)."""
    KEEP_OTHERS = True

    subject = forms.CharField(max_length=200)
    body = forms.CharField(widget=EasyMDEEditor(), help_text="Markdown. A placeholder that fills a list goes on a line of "
                                                             "its own. A new line shows as one.")
    anyway = forms.BooleanField(required=False, label="Save anyway")

    def __init__(self, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind = kind
        if kind.subject is None:
            del self.fields['subject']  # a part of an email whose subject is written in code
        if kind.plain:
            self.fields['body'].widget = forms.Textarea(attrs={'rows': 18})
            self.fields['body'].help_text = "Plain text, as the email starts before it is sent."
        elif kind.slack:
            self.fields['body'].widget = forms.Textarea(attrs={'rows': 18})
            self.fields['body'].help_text = "Slack's formatting: *bold*, _italic_, > for a quote. A line of --- draws a line."

    def clean(self):
        data = super().clean()
        if 'body' in data and ('subject' in data or 'subject' not in self.fields):
            self.warnings = letters.problems(self.kind.key, data.get('subject', ''), data['body'])
            if self.warnings and not data.get('anyway') and 'test' not in self.data:
                raise forms.ValidationError(self.warnings)
        return data


def _letter_kind(request, key):
    kind = letters.KINDS.get(key)
    if not kind:
        raise Http404
    if not request.user.has_perm(kind.perm):
        raise PermissionDenied
    return kind


def _readable(version):
    """A version's words, or None if it was saved in a shape that can't be read any more."""
    from django.core.serializers.base import DeserializationError
    from reversion.errors import RevertError
    try:
        return version.field_dict
    except (RevertError, DeserializationError):
        return None


def _put_back(request, kind, letter, history):
    """Put back the wording a letter was first written with, or one from its history: ``put_back`` is ``first`` or a
    version's id. A 404 for a wording that isn't there or can't be read, and for a letter never saved."""
    if request.POST['put_back'] == 'first':
        old = {'subject': kind.subject or '', 'body': kind.body}
    else:
        old = next((words for version, words in history if str(version.pk) == request.POST['put_back'] and words), None)
    if not old or not letter:
        raise Http404
    letter.subject, letter.body, letter.changed_by = old['subject'], old['body'], request.user
    letter.save()
    messages.success(request, "That wording is back.")


def _send_test(request, key, words):
    """Send the editor the letter as it would go with these words and invented names. Nothing is saved."""
    if not request.user.email:
        messages.error(request, "Your account has no email address, so there is nowhere to send a test.")
        return
    subject, html, text = previews.build(key, words)
    email = EmailMultiAlternatives('[Test] ' + subject, text, to=[request.user.email])
    email.attach_alternative(html, 'text/html')
    try:
        email.send()
        messages.success(request, "A test went to %s, with invented names. Nothing is saved yet." % request.user.email)
    except OSError:
        messages.error(request, "The test couldn't be sent. What you typed is still here, not saved yet.")


@login_required
def letter_edit(request, key):
    """Change a letter's words, with a live preview, a test send to yourself and its history to put back."""
    kind = _letter_kind(request, key)
    letter = Letter.objects.filter(key=key).first()
    # The table names who saved each and when, so both come with the versions.
    history = [(version, _readable(version)) for version in
               Version.objects.get_for_object(letter).select_related('revision__user')[:30]] if letter else []
    here = reverse('emails:letter-edit', args=[key])
    if request.method == 'POST' and 'put_back' in request.POST:
        _put_back(request, kind, letter, history)
        return HttpResponseRedirect(here)
    subject, body = letters.words_of(kind, letter)
    saved, changed_since = {'subject': subject, 'body': body}, None
    if request.method == 'POST':
        form = LetterForm(kind, request.POST, initial=saved).sent_by(request)
        if form.is_valid():
            words = form.cleaned_data.get('subject', ''), form.cleaned_data['body']
            if 'test' in request.POST:
                _send_test(request, key, words)
            elif form.held_back():
                sent, form = form, LetterForm(kind, initial=saved)
                changed_since = form.put_back(sent)
            else:
                letter = letter or Letter(key=key)
                letter.subject, letter.body, letter.changed_by = words + (request.user,)
                letter.save()
                messages.success(request, "Saved. Everything sent from now on uses it.")
                return HttpResponseRedirect(here)
    else:
        form = LetterForm(kind, initial=saved)
    return render(request, 'emails/letter_edit.html', {
        'kind': kind, 'form': form, 'history': history, 'letter': letter,
        'placeholders': sorted(kind.placeholders.items()), 'changed_since': changed_since,
        'show_anyway': bool(getattr(form, 'warnings', None)) and form.is_bound}, status=409 if changed_since else 200)


@login_required
@require_POST
def letter_draft(request, key):
    """The editor's live preview: the email as it would be with the words in the form, not saved."""
    kind = _letter_kind(request, key)
    return _framed(_drawn(kind.key, (request.POST.get('subject', ''), request.POST.get('body', ''))))
