"""Meeting forms: new and edit (one form, with repeats), attachments, and the two kinds of notice."""
import datetime

from ajax_select.fields import AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions, Tab, TabHolder
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Button, Field, Layout, Submit, HTML
from django import forms
from helpers.widgets import NativeDateInput
from django.db.models import Q
from django.forms.fields import SplitDateTimeField
from django.urls.base import reverse
from django.utils import timezone
from multiupload.fields import MultiFileField
from easymde.widgets import EasyMDEEditor

from data.forms import FieldAccessForm, FieldAccessLevel
from helpers.form_text import slack_channel_msgs
from events.models import Event2019, Location
from events.states import State
from meetings.models import (CCNoticeSend, Meeting, MeetingAnnounce, MeetingType, MtgAttachment, TermMeeting,
                             notice_events)


#: The most meetings one "repeat" may make, so a wrong "until" date cannot fill a year.
REPEAT_LIMIT = 30
REPEAT_CHOICES = (('', 'Does not repeat'), ('1', 'Every week'), ('2', 'Every 2 weeks'))


def meeting_defaults():
    """
    What a new meeting of each type usually looks like, so a weekly GBM is two
    clicks, not six fields. For each type: the start time, length in minutes and
    room of its most recent meeting, and ``terms``, its weekly meeting in each term
    from the last one on (``TermMeeting``: the term's days of classes, weekday,
    start, length and room). The form uses the term the date falls in, if the type
    has one there, and the last meeting otherwise.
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
            'minutes': int((datetime.datetime.combine(datetime.date.min, row.end) -
                            datetime.datetime.combine(datetime.date.min, row.start)).total_seconds() // 60),
        })
    for kind in MeetingType.objects.filter(archived=False):
        last = Meeting.objects.filter(meeting_type=kind).order_by('-datetime').first()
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


class MeetingAdditionForm(FieldAccessForm):
    """
    A meeting: when (a date, a start and an end, like a calendar), where, and
    what it is about. ``datetime`` and ``duration`` are worked out from the
    date and times and stored as before. On a new meeting the form can also
    repeat it weekly or every two weeks until a date (#994).
    """
    date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    start = forms.TimeField(widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'))
    end = forms.TimeField(widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                          help_text="Filled in from the usual length of this kind of meeting.")
    repeat = forms.ChoiceField(choices=REPEAT_CHOICES, required=False, label="How often")
    until = forms.DateField(required=False, label="Until", widget=forms.DateInput(attrs={'type': 'date'}))

    attendance = AutoCompleteSelectMultipleField('Attendees', required=False,
                                                 help_text="Type a first or last name.")
    location = forms.ModelChoiceField(queryset=Location.objects.filter(available_for_meetings=True), label="Location",
                                      required=False)
    meeting_type = forms.ModelChoiceField(queryset=MeetingType.objects.filter(archived=False), required=True,
                                          label="Type")
    attachments = MultiFileField(max_file_size=1024 * 1024 * 20,  # 20 MB each
                                 required=False, label="Open attachments")
    attachments_private = MultiFileField(max_file_size=1024 * 1024 * 20,  # 20 MB each
                                         label="Closed attachments",
                                         required=False)
    minutes = forms.CharField(widget=EasyMDEEditor(), required=False, label="Open minutes")
    agenda = forms.CharField(widget=EasyMDEEditor(), required=False)
    minutes_private = forms.CharField(widget=EasyMDEEditor(), label="Closed minutes", required=False)

    class Meta:
        model = Meeting
        fields = ('meeting_type', 'location', 'attendance', 'agenda', 'minutes', 'minutes_private')

    class FieldAccess:
        def __init__(self):
            pass

        hasperm = FieldAccessLevel(
            lambda user, instance: user.has_perm('meetings.edit_mtg', instance) or
                                   user.has_perm('meetings.create_mtg', instance),
            enable=('meeting_type', 'location', 'date', 'start', 'end', 'repeat', 'until', 'attendance', 'agenda',
                    'minutes', 'attachments')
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
        super(MeetingAdditionForm, self).__init__(*args, **kwargs)
        self.is_new = self.instance.pk is None
        if self.is_new:
            # Nothing to record yet on a meeting that hasn't happened.
            for name in ('attendance', 'minutes', 'minutes_private', 'attachments', 'attachments_private'):
                self.fields.pop(name, None)
            self.fields['date'].initial = timezone.localdate()
        else:
            for name in ('repeat', 'until'):
                self.fields.pop(name, None)
            if 'end' in self.fields:
                self.fields['end'].help_text = ''
            start = timezone.localtime(self.instance.datetime)
            self.initial.setdefault('date', start.date())
            self.initial.setdefault('start', start.time().replace(second=0, microsecond=0))
            self.initial.setdefault('end', timezone.localtime(self.instance.endtime).time().replace(second=0,
                                                                                                microsecond=0))

    def _times_editable(self):
        """True if this person may change the date and times (otherwise they're read-only and not checked)."""
        return all(name in self.fields and not self.fields[name].disabled for name in ('date', 'start', 'end'))

    def clean(self):
        """Work out the stored start and duration from the date, start and end, and the repeat dates."""
        cleaned = super(MeetingAdditionForm, self).clean()
        if not self._times_editable():
            return cleaned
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
            elif date and len(self.repeat_dates(date, int(cleaned['repeat']), until)) > REPEAT_LIMIT:
                self.add_error('until', "That would make more than %d meetings. Pick an earlier date." % REPEAT_LIMIT)
        return cleaned

    @staticmethod
    def repeat_dates(first, weeks, until):
        """ Every ``weeks`` weeks after ``first``, up to and including ``until`` (not ``first`` itself). """
        out, day = [], first + datetime.timedelta(weeks=weeks)
        while day <= until and len(out) <= REPEAT_LIMIT:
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
        meeting = super(MeetingAdditionForm, self).save(commit=False)
        if 'datetime' in self.cleaned_data:
            meeting.datetime = self.cleaned_data['datetime']
            meeting.duration = self.cleaned_data['duration']
        if commit:
            meeting.save()
            self.save_m2m()
        return meeting


class MtgAttachmentEditForm(forms.ModelForm):
    """Rename, replace, open or close one attachment, with a Delete link."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.add_input(Submit('submit', 'Submit'))
        super(MtgAttachmentEditForm, self).__init__(*args, **kwargs)
        # Sends this form to the delete page instead of saving it. The file goes with it, so it asks first.
        delete = Button('delete', 'Delete', css_class='btn-link text-danger', formnovalidate='formnovalidate',
                        formaction=reverse('meetings:att-rm', args=(self.instance.meeting.pk, self.instance.pk)),
                        onclick="return confirm('Delete this file for good?')")
        delete.input_type = 'submit'
        self.helper.add_input(delete)

    class Meta:
        model = MtgAttachment
        fields = ('name', 'file', 'private')


class AnnounceSendForm(forms.ModelForm):
    """A meeting notice. Offers events from 4 days before the meeting to 9 days after, never sensitive
    or test events."""

    def __init__(self, meeting, *args, **kwargs):
        super(AnnounceSendForm, self).__init__(*args, **kwargs)
        now = meeting.datetime
        twodaysago = now + datetime.timedelta(days=-4)
        aweekfromnow = now + datetime.timedelta(days=9)
        self.meeting = meeting
        self.fields["events"].queryset = notice_events(Event2019.objects.filter(
            datetime_start__gte=twodaysago, state__in=(State.CONFIRMED, State.HAPPENED, State.REVIEWED), costs_billed=False,
            datetime_start__lte=aweekfromnow
        ))
        self.helper = FormHelper()
        self.helper.form_class = 'form-horizontal'
        self.helper.label_class = 'col-lg-2'
        self.helper.field_class = 'col-lg-7'
        self.helper.layout = Layout(
            'subject',
            'message',
            'email_to',
            Field('events', css_class="col-md-6", size="15"),
            FormActions(
                Submit('save', 'Submit'),
            )
        )

    def save(self, commit=True):
        self.instance = super(AnnounceSendForm, self).save(commit=False)
        self.instance.meeting = self.meeting
        if commit:
            self.instance.save()
            self.save_m2m()
        return self.instance

    class Meta:
        model = MeetingAnnounce
        fields = ('events', 'subject', 'message', 'email_to')
        widgets = {
            'message': EasyMDEEditor(),
        }

    events = forms.ModelMultipleChoiceField(queryset=Event2019.objects.all(), required=False)


class AnnounceCCSendForm(forms.ModelForm):
    """A crew list notice. Offers events from 4 days before the meeting to 17 days after, never
    sensitive or test events."""

    def __init__(self, meeting, *args, **kwargs):
        now = meeting.datetime
        twodaysago = now + datetime.timedelta(days=-4)
        aweekfromnow = now + datetime.timedelta(days=17)
        self.meeting = meeting

        self.helper = FormHelper()
        self.helper.form_class = 'form-horizontal'
        self.helper.label_class = 'col-lg-2'
        self.helper.field_class = 'col-lg-7'
        self.helper.layout = Layout(
            Field('events', css_class="col-md-6", size="15"),
            Field('addtl_message', css_class="col-md-6"),
            Field('email_to', css_class="col-md-6"),
            FormActions(
                Submit('save', 'Send'),
            ),
        )
        super(AnnounceCCSendForm, self).__init__(*args, **kwargs)

        self.fields["events"].queryset = notice_events(Event2019.objects.filter(
            datetime_start__gte=twodaysago, state__in=(State.CONFIRMED, State.HAPPENED, State.REVIEWED), costs_billed=False,
            datetime_start__lte=aweekfromnow
        ))

    def save(self, commit=True):
        self.instance = super(AnnounceCCSendForm, self).save(commit=False)
        self.instance.meeting = self.meeting
        if commit:
            self.instance.save()
            self.save_m2m()
        return self.instance

    class Meta:
        model = CCNoticeSend
        fields = ('events', 'addtl_message', 'email_to')
        widgets = {
            'addtl_message': EasyMDEEditor()
        }


class TermMeetingForm(forms.ModelForm):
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
        seen = set()
        for form in self.forms:
            if not getattr(form, 'cleaned_data', None) or form.cleaned_data.get('DELETE'):
                continue
            kind = form.cleaned_data.get('meeting_type')
            if kind is None:
                continue
            if kind.pk in seen:
                raise forms.ValidationError("%s is in the list twice. A term has one weekly time for each meeting."
                                            % kind.name)
            seen.add(kind.pk)
