"""Meeting forms: new and edit (one form, with repeats), attachments, the two kinds of notice, and a term's weekly
meetings."""
import datetime

from ajax_select.fields import AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Button, Layout, Submit
from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db.models import OuterRef, Q, Subquery
from django.urls.base import reverse
from django.utils import timezone
from multiupload.fields import MultiFileField
from easymde.widgets import EasyMDEEditor

from data.forms import FieldAccessForm, FieldAccessLevel, SecondarySubmit, SplitDateTimeField
from data.since_opened import LineSinceOpened, SinceOpened
from data.templatetags.lnldb_tags import day
from emails import letters
from events.models import Event2019, Location
from meetings import notices
from meetings.models import (CCNoticeSend, Meeting, MeetingAnnounce, MeetingType, MtgAttachment, TermMeeting,
                             get_default_email)
from meetings.terms import length_of


#: The most meetings one Add may make, the first included, so a wrong "until" date cannot fill a year.
REPEAT_LIMIT = 30
REPEAT_CHOICES = (('', 'Does not repeat'), ('1', 'Every week'), ('2', 'Every 2 weeks'))


def meeting_defaults():
    """
    What a new meeting of each type usually looks like, so a weekly GBM is two
    clicks, not six fields. For each type: the start time, length in minutes and
    room of its most recent meeting, and ``terms``, its weekly meeting in each term
    whose classes ended no more than 120 days ago or are still to end
    (``TermMeeting``: the term's days of classes, weekday, start, length and room),
    earliest first. The form uses the term the date falls in, if the type
    has one there, or between terms the next term, which moves the date to that
    term's first meeting day. With neither it uses the last meeting.
    """
    out = {}
    since = timezone.localdate() - datetime.timedelta(days=120)
    rows = TermMeeting.objects.filter(term__classes_end__gte=since, meeting_type__archived=False) \
        .select_related('term').order_by('term__classes_start')
    by_type = {}
    for row in rows:
        by_type.setdefault(row.meeting_type_id, []).append({
            'first': row.term.classes_start.isoformat(), 'last': row.term.classes_end.isoformat(), 'day': row.day,
            'start': row.start.strftime('%H:%M'), 'location': str(row.location_id or ''),
            'minutes': int(length_of(row).total_seconds() // 60),
        })
    kinds = MeetingType.objects.filter(archived=False).annotate(last=Subquery(
        Meeting.objects.filter(meeting_type=OuterRef('pk')).order_by('-datetime').values('pk')[:1]))
    latest = Meeting.objects.only('datetime', 'duration', 'location').in_bulk([kind.last for kind in kinds if kind.last])
    for kind in kinds:
        last = latest.get(kind.last)
        terms = by_type.get(kind.pk, [])
        if last is None and not terms:
            continue
        entry = {'terms': terms}
        if last is not None:
            start = timezone.localtime(last.datetime)
            entry.update({
                'start': start.strftime('%H:%M'),
                'minutes': max(int(last.duration.total_seconds() // 60), 15) if last.duration else 60,
                'location': str(last.location_id or ''),
            })
        out[str(kind.pk)] = entry
    return out


class MinutesEditor(EasyMDEEditor):
    """The agenda's and the minutes' box: the site's Markdown editor, taller for minutes, with
    ``js/minutes_autosave.js``, which saves it as it is typed on Edit meeting."""

    def __init__(self, *args, tall=False, **kwargs):
        super().__init__(*args, easymde_options={'minHeight': '320px'} if tall else {}, **kwargs)

    @property
    def media(self):
        return super().media + forms.Media(js=('js/minutes_autosave.js',))


class MeetingAdditionForm(SinceOpened, FieldAccessForm):
    """
    A meeting: when (a date, a start and an end, like a calendar), where, and
    what it is about. ``datetime`` and ``duration`` are worked out from the
    date and times and stored as before. On a new meeting the form can also
    repeat it weekly or every two weeks until a date (#994).
    """
    KEEP_OTHERS = True  # one person takes attendance while another writes the minutes

    date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    start = forms.TimeField(widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'))
    end = forms.TimeField(widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                          help_text="Filled in from the usual length of this kind of meeting.")
    repeat = forms.ChoiceField(choices=REPEAT_CHOICES, required=False, label="How often")
    until = forms.DateField(required=False, label="Until", widget=forms.DateInput(attrs={'type': 'date'}))

    attendance = AutoCompleteSelectMultipleField('Attendees', required=False, help_text="", show_help_text=False)
    tell_types = forms.BooleanField(
        required=False, label="Email about the new type",
        help_text="An invite to those who get the new type's, and a cancellation to those who only got the old one's.")
    location = forms.ModelChoiceField(queryset=Location.objects.filter(available_for_meetings=True), label="Location",
                                      required=False)
    meeting_type = forms.ModelChoiceField(queryset=MeetingType.objects.filter(archived=False), required=True,
                                          label="Type")
    attachments = MultiFileField(max_file_size=1024 * 1024 * 20,  # 20 MB each
                                 required=False, label="Open files")
    attachments_private = MultiFileField(max_file_size=1024 * 1024 * 20,  # 20 MB each
                                         label="Closed files",
                                         required=False)
    minutes = forms.CharField(widget=MinutesEditor(tall=True), required=False, label="Open minutes")
    agenda = forms.CharField(widget=MinutesEditor(), required=False)
    minutes_private = forms.CharField(widget=MinutesEditor(tall=True), label="Closed minutes", required=False,
                                      help_text="Seen only by those allowed to read closed minutes. A picture added here can be "
                                                "opened by anyone who has its address.")

    #: The page's sections, in order: its id, its title and the fields in it (``meeting_form.html`` lays them out).
    SECTIONS = (
        ('when', "When and where", ('meeting_type', 'tell_types', 'location', 'date', 'start', 'end')),
        ('repeat', "Repeat it", ('repeat', 'until')),
        ('attendance', "Attendance", ('attendance',)),
        ('agenda-section', "Agenda", ('agenda',)),
        ('minutes-section', "Minutes", ('minutes', 'minutes_private')),
        ('files', "Files", ('attachments', 'attachments_private')),
    )

    class Meta:
        model = Meeting
        fields = ('meeting_type', 'location', 'attendance', 'agenda', 'minutes', 'minutes_private')

    class FieldAccess:
        hasperm = FieldAccessLevel(
            lambda user, instance: user.has_perm('meetings.edit_mtg', instance) or
                                   user.has_perm('meetings.create_mtg', instance),
            enable=('meeting_type', 'tell_types', 'location', 'date', 'start', 'end', 'repeat', 'until', 'attendance',
                    'agenda', 'minutes', 'attachments')
        )
        edit_closed = FieldAccessLevel(
            lambda user, instance: user.has_perm('meetings.view_mtg_closed', instance),
            enable=('minutes_private', 'attachments_private')
        )
        no_closed = FieldAccessLevel(
            lambda user, instance: not user.has_perm('meetings.view_mtg_closed', instance),
            exclude=('minutes_private', 'attachments_private')
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_new = self.instance.pk is None
        self.saved_type = self.instance.meeting_type_id  # for the page's script: checking the form puts the typed one on it
        # A room or kind no longer offered stays on the meeting that has it.
        for name, offered in (('location', Q(available_for_meetings=True)), ('meeting_type', Q(archived=False))):
            if name in self.fields and not self.is_new:
                field = self.fields[name]
                field.queryset = field.queryset.model.objects.filter(
                    offered | Q(pk=getattr(self.instance, name + '_id')))
        if self.is_new:
            # Nothing to record yet on a meeting that hasn't happened.
            for name in ('attendance', 'minutes', 'minutes_private', 'attachments', 'attachments_private', 'tell_types'):
                self.fields.pop(name, None)
            self.fields['date'].initial = timezone.localdate()
        else:
            # Nobody is told of a change to a meeting that is over.
            for name in ('repeat', 'until') + (('tell_types',) if self.instance.endtime < timezone.now() else ()):
                self.fields.pop(name, None)
            if 'end' in self.fields:
                self.fields['end'].help_text = ''
            start = timezone.localtime(self.instance.datetime)
            self.initial.setdefault('date', start.date())
            self.initial.setdefault('start', start.time().replace(second=0, microsecond=0))
            self.initial.setdefault('end', timezone.localtime(self.instance.endtime).time().replace(second=0,
                                                                                                microsecond=0))

    def sections(self):
        """The sections with something in them, each with how many of its boxes need fixing, for the list at the left
        (``partials/_form_nav.html``)."""
        return [{'key': key, 'title': title, 'errors': sum(name in self.errors for name in names)}
                for key, title, names in self.SECTIONS if any(name in self.fields for name in names)]

    def clean_date(self):
        """A year typed wrong (0026) is caught here: the meeting would be on no page, or on one that can't be drawn."""
        date = self.cleaned_data['date']
        if date and not 1900 <= date.year <= 9000:
            raise forms.ValidationError("Check the year.")
        return date

    def _times_editable(self):
        """True if this person may change the date and times (otherwise they're read-only and not checked)."""
        return all(name in self.fields and not self.fields[name].disabled for name in ('date', 'start', 'end'))

    def clean(self):
        """Work out the stored start and duration from the date, start and end, and the repeat dates."""
        cleaned = super().clean()
        if not self._times_editable():
            return cleaned
        if not self.is_new and not {'date', 'start', 'end'} & set(self.changed_data):
            return cleaned  # as saved, even an old one that ran past midnight
        date, start, end = cleaned.get('date'), cleaned.get('start'), cleaned.get('end')
        if date and start and end:
            if end <= start:
                self.add_error('end', "The end has to be after the start. (A meeting can't run past midnight.)")
            else:
                cleaned['datetime'] = timezone.make_aware(datetime.datetime.combine(date, start))
                cleaned['duration'] = (datetime.datetime.combine(date, end) -
                                       datetime.datetime.combine(date, start))
        if cleaned.get('repeat'):
            until = cleaned.get('until')
            if not until:
                self.add_error('until', "Say when the repeats stop.")
            elif date and until <= date:
                self.add_error('until', "Pick a date after the first meeting.")
            elif date and len(self.repeat_dates(date, int(cleaned['repeat']), until)) >= REPEAT_LIMIT:  # and the first
                self.add_error('until', "That would make more than %d meetings. Pick an earlier date." % REPEAT_LIMIT)
        return cleaned

    @staticmethod
    def repeat_dates(first, weeks, until):
        """Every ``weeks`` weeks after ``first``, up to and including ``until`` (not ``first`` itself). It stops at
        ``REPEAT_LIMIT`` dates, one more than may be made, which is all ``clean`` needs to refuse them."""
        out, day = [], first + datetime.timedelta(weeks=weeks)
        while day <= until and len(out) < REPEAT_LIMIT:
            out.append(day)
            day += datetime.timedelta(weeks=weeks)
        return out

    def extra_dates(self, data):
        """
        The other dates a repeat makes. The page lists them with a box to untick
        each; when it did (``dates_listed``), only the ticked ones count.
        """
        cleaned = self.cleaned_data
        if not cleaned.get('repeat') or not cleaned.get('until'):
            return []
        dates = self.repeat_dates(cleaned['date'], int(cleaned['repeat']), cleaned['until'])
        if data.get('dates_listed'):
            ticked = set(data.getlist('also_on'))
            dates = [d for d in dates if d.isoformat() in ticked]
        return dates

    def save(self, commit=True):
        """Save the meeting with the start and duration worked out in ``clean``."""
        meeting = super().save(commit=False)
        if 'datetime' in self.cleaned_data:
            meeting.datetime = self.cleaned_data['datetime']
            meeting.duration = self.cleaned_data['duration']
            notices.nudge_again(meeting)
        if commit:
            meeting.save()
            self.save_m2m()
        return meeting


class MtgAttachmentEditForm(SinceOpened, forms.ModelForm):
    """Rename, replace, open or close one attachment, with a Delete link. The file it has is named as it was uploaded
    and opens from its download page, never by where it is stored. An empty box keeps it."""
    KEEP_OTHERS = True  # a rename from an older page mustn't open a file that was closed since

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(HTML("{% include 'partials/_since_opened.html' %}"), *self.Meta.fields)
        self.helper.add_input(Submit('submit', 'Save changes'))
        # Sends this form to the delete page instead of saving it. The file goes with it, so it asks first.
        delete = Button('delete', 'Delete', css_class='btn-link text-danger', formnovalidate='formnovalidate',
                        formaction=reverse('meetings:att-rm', args=(self.instance.meeting_id, self.instance.pk)),
                        data_confirm="Delete this file for good?", data_confirm_danger="")  # lnl.js asks
        delete.input_type = 'submit'
        self.helper.add_input(delete)

    def clean_file(self):
        """A replacement can be as large as a file added on the meeting's form, and no larger."""
        file = self.cleaned_data.get('file')
        most = MeetingAdditionForm.base_fields['attachments'].maximum_file_size
        if isinstance(file, UploadedFile) and file.size > most:
            raise forms.ValidationError("That file is too large. The most is %d MB." % (most // 1024 // 1024))
        return file

    class Meta:
        model = MtgAttachment
        fields = ('name', 'file', 'private')
        labels = {'file': "File", 'private': "Closed"}  # the word the meeting's page and form use
        help_texts = {'private': "Only those who may read closed minutes can open it."}


class _SentNowOrLater(SinceOpened, forms.ModelForm):
    """What both notices share: the events offered, and *Send now* or *Schedule* for a time (E15 in
    ``docs/plans/emails.md``). A new one's time is ``notices.default_send_at``. ``before_meeting`` says whether it has to
    go before the meeting starts. Saving a waiting one stops for anything changed since its page was opened, since it may
    send what is on the page."""
    days_after = None
    before_meeting = True
    send_at = SplitDateTimeField(required=False, label="Send at", help_text="Only used by the Schedule button.")

    def __init__(self, meeting, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.meeting = meeting
        self.fields['events'].queryset = notices.offered(meeting, self.days_after)
        # Read once here for the boxes, the help and the ticks; the queryset stays for checking what is sent back.
        # Each with its day first: a film's nights, and the weeks still waiting for a title, share a name.
        offered = list(self.fields['events'].queryset)
        self.fields['events'].choices = [(event.pk, '%s · %s' % (day(event.datetime_start), event.event_name))
                                         for event in offered]
        if not offered:
            self.fields['events'].help_text = "None around this meeting."  # not a heading over nothing
        self.fields['send_at'].initial = self.instance.send_at or notices.default_send_at(meeting)
        # Set on the type in the admin. The bylaws ask it of the meeting notice, not a crew list.
        if meeting.meeting_type.notice_hours is not None and self._meta.model is MeetingAnnounce:
            self.fields['send_at'].help_text += " This meeting needs its notice at least %s before." \
                % meeting.meeting_type.notice_words
        if not self.instance.pk:
            self.fields['email_to'].initial = get_default_email()
            # The Secretary rarely lists events from before the meeting, so only those from it on start ticked.
            self.fields['events'].initial = [event.pk for event in offered if event.datetime_start >= meeting.datetime]
        if 'subject' in self.fields and not self.instance.pk:
            # A new notice starts from the Secretary's words (emails/letters.py), filled in for this meeting.
            values = letters.notice_values(meeting)
            subject, body = letters.words('meeting-notice')
            self.fields['subject'].initial = letters.fill_subject(subject, values)[:128]
            self.fields['message'].initial = letters.fill(body, values)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            *([HTML("{% include 'partials/_since_opened.html' %}")] if self.instance.pk else []),
            *self.Meta.fields, 'send_at', FormActions(
            Submit('save', 'Send now'),
            SecondarySubmit('schedule', 'Schedule')))

    @property
    def scheduling(self):
        return 'schedule' in self.data

    def clean_send_at(self):
        when = self.cleaned_data['send_at']
        if self.scheduling:
            if not when:
                raise forms.ValidationError("Give the time to send it.")
            if when <= timezone.now():
                raise forms.ValidationError("That time has passed. Send it now instead.")
            if self.before_meeting and when >= self.meeting.datetime:
                raise forms.ValidationError("The meeting has started by then. Pick an earlier time.")
            if self.before_meeting and when > self.meeting.datetime - datetime.timedelta(minutes=notices.SENT_EVERY):
                # The job may next run once the meeting has started, and then it sends nothing
                raise forms.ValidationError("Too close to the meeting to be sure it goes. Pick a time at least %d minutes "
                                            "before it, or send it now." % notices.SENT_EVERY)
        return when

    def save(self, commit=True):
        self.instance = super().save(commit=False)
        self.instance.meeting = self.meeting
        self.instance.send_at = self.cleaned_data['send_at'] if self.scheduling else None
        if commit:
            self.instance.save()
            self.save_m2m()
        return self.instance


class AnnounceSendForm(_SentNowOrLater):
    """A meeting notice. Offers Public events from 4 days before the meeting to 9 days after, never a test
    (``notices.offered``)."""
    days_after = notices.NOTICE_DAYS
    events = forms.ModelMultipleChoiceField(queryset=Event2019.objects.none(), required=False,
                                            widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = MeetingAnnounce
        fields = ('subject', 'message', 'email_to', 'events')
        widgets = {
            'message': EasyMDEEditor(),
        }


class AnnounceCCSendForm(_SentNowOrLater):
    """A crew list notice. Offers Public events from 4 days before the meeting to 17 days after, never a test
    (``notices.offered``). It can go after the meeting. With no events ticked it asks first (``no_events``)."""
    days_after = notices.CREW_LIST_DAYS
    before_meeting = False
    no_events = forms.BooleanField(required=False, label="Send it with no events")

    class Meta:
        model = CCNoticeSend
        fields = ('events', 'addtl_message', 'email_to')
        labels = {'addtl_message': "Additional message"}  # the model's name is in Title Case
        widgets = {
            'addtl_message': EasyMDEEditor(),
            'events': forms.CheckboxSelectMultiple,
        }

    def clean(self):
        cleaned = super().clean()
        if 'events' in cleaned and not cleaned['events']:
            self.helper.layout.fields.insert(-1, 'no_events')
            if not cleaned.get('no_events'):
                self.add_error('no_events', "No events are ticked. Tick this to send it anyway.")
        return cleaned


class TermMeetingForm(LineSinceOpened, forms.ModelForm):
    """One weekly meeting of a term: which type, its day and times, and its room once booked. The rooms offered are those
    marked available for meetings."""

    class Meta:
        model = TermMeeting
        fields = ('meeting_type', 'day', 'start', 'end', 'location')
        widgets = {'start': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                   'end': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kinds = MeetingType.objects.filter(archived=False)
        if self.instance.pk:
            kinds = kinds | MeetingType.objects.filter(pk=self.instance.meeting_type_id)
        self.fields['meeting_type'].queryset = kinds.distinct()
        # A room no longer offered for meetings stays on the row it is already on.
        self.fields['location'].queryset = Location.objects.filter(
            Q(available_for_meetings=True) | Q(pk=self.instance.location_id))
        # The shared table of lines draws the bare widgets, so they carry Bootstrap's classes themselves.
        for box in self.fields.values():
            box.widget.attrs['class'] = 'form-select' if isinstance(box.widget, forms.Select) else 'form-control'
            box.widget.attrs.setdefault('aria-label', box.label)


class BaseTermMeetingFormSet(forms.BaseModelFormSet):
    """A term's weekly meetings, at most one of each type."""

    def clean(self):
        super().clean()
        # What each saved row holds as the rows are saved in turn: a type an earlier row gave up is free by then
        saved = {form.instance.pk: form.initial.get('meeting_type') for form in self.initial_forms}
        seen = set()
        for form in self.forms:
            if not getattr(form, 'cleaned_data', None) or form.cleaned_data.get('DELETE'):
                saved.pop(form.instance.pk, None)
                continue
            kind = form.cleaned_data.get('meeting_type')
            if kind is None:
                continue
            if kind.pk in seen:
                raise forms.ValidationError("%s is in the list twice. A term has one weekly time for each meeting."
                                            % kind.name)
            if form.instance.pk:
                if any(kind.pk == other and pk != form.instance.pk for pk, other in saved.items()):
                    raise forms.ValidationError("%s has a row of its own already. Change the days and times there "
                                                "instead." % kind.name)
                saved[form.instance.pk] = kind.pk
            seen.add(kind.pk)
