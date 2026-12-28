"""
The crew: crew rows, stagehand sign-ups, check-in and check-out, hours, crew chief reports and crew notes.
"""
import datetime
import decimal
from operator import attrgetter

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms import ModelChoiceField
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from easymde.widgets import EasyMDEEditor

from accounts.lookups import load_picked
from data.forms import SavedLinesFirst, SplitDateTimeField, form_footer
from data.since_opened import SinceOpened
from data.templatetags.lnldb_tags import format_range
from events.forms.basics import get_qs_from_event
from events.models import (BaseEvent, Category, CCReport, CrewNote, CrewSignup, Event2019, EventGroup, Hours, Position,
                           Service, rows_of)


class ReportEditor(EasyMDEEditor):
    """The box a crew chief report is written in: the site's markdown editor, taller, with a placeholder, and
    ``js/report_autosave.js``, which keeps what is typed (``cc_report.html`` says how)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, easymde_options={
            'minHeight': '240px', 'placeholder': "Plain sentences are fine. Use the buttons above for bold or a list."},
            **kwargs)

    @property
    def media(self):
        return super().media + forms.Media(js=('js/report_autosave.js',))


#: What the line beside a report's buttons says while typing isn't saved as it goes (``js/report_autosave.js``).
LOCAL_COPY = "Not saved until you press the button above. This browser keeps a copy."


def report_prompts():
    """The suggestions above a report box, from ``ReportPrompt`` rows (edited in the admin), as a list."""
    from events.models import ReportPrompt
    return format_html('<ul class="lnl-report-prompts">{}</ul>', format_html_join(
        '', '<li>{}</li>', ((prompt.text,) for prompt in ReportPrompt.objects.all()))) \
        if ReportPrompt.objects.exists() else ''


class ReportForm(SinceOpened, forms.ModelForm):
    """A crew chief report, on the one page everyone writes and changes them on (``events/views/reports.py``). Officers
    who can add reports also say whose a new one is (``choose``): empty means their own, unless it is ``someone_else``'s
    page, where a name is needed. A report already handed in keeps its author."""
    crew_chief = AutoCompleteSelectField('Members', required=False, label="Whose report", show_help_text=False)

    class Meta:
        model = CCReport
        fields = ('report',)
        widgets = {'report': ReportEditor()}

    def __init__(self, *args, choose=False, someone_else=False, **kwargs):
        super().__init__(*args, **kwargs)
        if choose:
            self.fields['crew_chief'].required = someone_else
            self.fields['crew_chief'].initial = self.instance.crew_chief_id
            self.fields['crew_chief'].help_text = "Whoever wrote it, such as a crew chief who sent theirs by email." \
                if someone_else else "You, unless you're adding someone else's, such as one sent by email."
            self.order_fields(['crew_chief', 'report'])
        else:
            del self.fields['crew_chief']
        self.fields['report'].help_text = "A paragraph or two is plenty."
        self.helper = FormHelper()
        self.helper.form_tag = False


class CrewNoteForm(forms.ModelForm):
    """A crew member's note about an event for next time."""

    class Meta:
        model = CrewNote
        fields = ('text',)
        labels = {'text': 'Note'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['text'].widget.attrs['rows'] = 5
        self.helper = FormHelper()
        self.helper.form_tag = False


class MKHoursForm(forms.ModelForm):
    """One person's hours on an event, under a service or a category it has (``crew.categories_on``). A person can have
    only one row per category and service; the form refuses a second."""
    going = ()  # the rows the same save removes (HoursFormSet)
    filed = None  # the hours the event has already, read once for a table of rows (HoursFormSet)

    def __init__(self, event, *args, typed_by=None, offered=None, **kwargs):
        self.event, self.typed_by = event, typed_by
        self.helper = FormHelper()
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            Field('user'),
            Field('hours'),
            Field('service'),
            FormActions(
                Submit('save', 'Add hours'),
            )
        )
        super().__init__(*args, **kwargs)
        services, categories = offered or self.offered(event)
        self.fields['service'].queryset = services
        if categories is not None:
            # The same ones check-out offers, and the one the row has already, so old hours can always be saved again.
            # Rows that offer the same ones ask the same query, which the table asks once (share_choices).
            self.fields['category'].queryset = Category.objects.filter(
                pk__in=sorted({*categories, self.instance.category_id} - {None}))

    @staticmethod
    def offered(event):
        """What every row of an event's hours picks from: its services, and the ids of the categories hours on it can
        go under (None on a 2012 event, which offers every category). The same for every row, so a table of rows works
        it out once and hands it to each (``views.flow.hours_bulk_page``)."""
        from events.crew import categories_on
        return (get_qs_from_event(event),
                list(categories_on(event).order_by().values_list('pk', flat=True)) if isinstance(event, Event2019) else None)

    def clean(self):
        super().clean()
        category = self.cleaned_data.get('category')
        service = self.cleaned_data.get('service')
        user = self.cleaned_data.get('user')
        if user is None:
            # The required user field already reports this.
            return
        if category is None and service is not None:
            category = service.category  # save() fills it in the same way
        filed = self.filed
        if filed is None:
            filed = HoursFormSet.filed_on(self.event, user)
        # The same category and service, or the same service whatever its category says: the database allows one row
        # per service. An empty row is what an old check-in left behind. It holds nothing, so it isn't among these.
        if any(person == user.pk and row not in (self.instance.pk, *self.going)
               and row_service == (service and service.pk) and (service is not None or row_category == (category and category.pk))
               for row, person, row_category, row_service in filed):
            raise ValidationError("This person already has hours for this category or service. Edit those instead.")

    def validate_unique(self):
        """``clean`` asks this, and Django's own check doesn't know which rows give way."""

    def save(self, commit=True):
        obj = super().save(commit=False)
        if obj.category is None and obj.service is not None:
            obj.category = obj.service.category
        obj.event = self.event
        if self.has_changed():
            obj.typed_by = self.typed_by
        if commit:
            # The removed rows go first: a row above one of them can take its service
            self.event.hours.filter(Q(user=obj.user, hours__isnull=True) | Q(pk__in=self.going)).exclude(pk=obj.pk).delete()
            obj.save()
        return obj

    class Meta:
        model = Hours
        fields = ('user', 'hours', 'category', 'service')

    user = AutoCompleteSelectField('Users', required=True, label="Member")
    hours = forms.DecimalField(min_value=decimal.Decimal("0.00"))
    category = ModelChoiceField(queryset=Category.objects.all(), required=False, empty_label="General")
    # narrowed to the event's in __init__
    service = ModelChoiceField(queryset=Service.objects.all(), required=False, empty_label="No service")


class HoursFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
    """Hours rows for one event. Refuses two rows for the same person and category sent together. Django refuses two for
    the same service itself, from the database's unique rule, which a row with no service is not covered by."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            load_picked(self.forms, 'user')

    @staticmethod
    def filed_on(event, person=None):
        """The hours an event has, of one person or everyone, as ``(row, person, category, service)`` ids, for
        ``MKHoursForm.clean`` to look for a second row in. Not the empty rows old check-ins left."""
        rows = event.hours.filter(hours__isnull=False)
        return list((rows.filter(user=person) if person else rows).values_list('pk', 'user_id', 'category_id', 'service_id'))

    def full_clean(self):
        # Before the rows are checked, so one being removed doesn't refuse the one that takes its place
        if self.is_bound:
            going = [form.instance.pk for form in self.initial_forms if form['DELETE'].data]
            filed = self.filed_on(self.instance)  # read once, not once for each row
            for form in self.forms:
                form.going, form.filed = going, filed
        super().full_clean()

    def clean(self):
        super().clean()
        seen = set()
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None)
            if not data or data.get('DELETE') or data.get('user') is None:
                continue
            if data.get('service') is not None:
                continue
            key = (data['user'], data.get('category'))
            if key in seen:
                form.add_error(None, "%s has this category twice. Put their hours in one row." % data['user'])
            seen.add(key)


class EditHoursForm(forms.ModelForm):
    """Change the number on an existing hours row."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            Field('hours'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = Hours
        fields = ('hours',)

    hours = forms.DecimalField(min_value=0, max_digits=7, decimal_places=2)


#: One function for every row, so the table reads the parts once (``lnldb_tags.share_choices``).
_part_name = attrgetter('name')


class PositionForm(forms.ModelForm):
    """One person in one department of the crew of an event, or of a group: crew chief or assigned crew, their job as free
    text, whether they lead the department, and when they are called. Leave the person empty while somebody is still
    wanted. Someone in two departments has two rows. A crew chief who isn't an active member, alumni or an officer
    (``events.crew.may_be_chief``) is stopped once, and saved when *Save anyway* is ticked (``CrewFormSet``)."""
    needs_anyway = False  # this row was stopped for a crew chief who isn't usually one
    person = AutoCompleteSelectField('Users', required=False)
    department = forms.ModelChoiceField(queryset=Category.objects.all(), label="Department", required=False,
                                        empty_label="Choose one")
    role = forms.CharField(max_length=64, required=False, label="Role",
                           help_text="Their job, such as LD or A1.")
    lead = forms.BooleanField(required=False, label="Lead",
                              help_text="In charge of the department. Crew chiefs only, and only a label.")
    call_time = SplitDateTimeField(required=False, label="Call time",
                                   help_text="Leave it empty when nobody gave them a time.")

    class Meta:
        model = Position
        fields = ('tier', 'person', 'department', 'role', 'lead', 'call_time', 'occurrences')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, parent, departments, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            area = next(iter(rows_of(self.instance.areas, 'category')), None)
            if area is not None:
                self.initial['department'] = area.category
                self.initial['lead'] = area.is_lead
        else:
            self.initial.setdefault('tier', Position.CHIEF)  # most rows added are crew chiefs
        field = self.fields['department']
        field.choices = [('', field.empty_label), *departments]
        if isinstance(parent, EventGroup):
            # A group's events each have their own times and parts.
            del self.fields['call_time'], self.fields['occurrences']
        elif parent.occurrences.all():
            self.fields['occurrences'].queryset = parent.occurrences.all()
            self.fields['occurrences'].label_from_instance = _part_name
            # Folded on Edit crew to one line (lnldb_tags.line_cell); none ticked means all of it.
            self.fields['occurrences'].none_text = self.fields['occurrences'].all_text = 'All occurrences'
        else:
            del self.fields['occurrences']

    @staticmethod
    def departments_for(parent):
        """The departments every row offers: those the event books first, and every other one under them, since crew are
        often picked before the services are settled, and a stage manager may have nothing to book. A group, or an event
        that books nothing, gets one plain list."""
        from events.crew import booked
        everything = list(Category.objects.all())
        theirs = {category.pk for category in booked(parent)} if isinstance(parent, BaseEvent) else None
        if not theirs:
            return [(c.pk, c.name) for c in everything]
        return [("Booked on this event", [(c.pk, c.name) for c in everything if c.pk in theirs]),
                ("Other departments", [(c.pk, c.name) for c in everything if c.pk not in theirs])]

    def has_changed(self):
        """A new row left alone isn't a row, even though it starts as a crew chief."""
        if not self.instance.pk:
            return any(name != 'tier' and name in self.changed_data for name in self.fields)
        return super().has_changed()

    def clean(self):
        from events.crew import NOT_A_CHIEF, may_be_chief, refused_chief
        cleaned = super().clean()
        if self.cleaned_data.get('DELETE') or not self.has_changed() and not self.instance.pk:
            return cleaned
        tier, role = cleaned.get('tier'), (cleaned.get('role') or '').strip()
        cleaned['role'] = role
        if cleaned.get('department') is None:
            self.add_error('department', "Pick a department.")
        if cleaned.get('lead') and tier != Position.CHIEF:
            self.add_error('lead', "Only a crew chief can be the lead of a department.")
        person = cleaned.get('person')
        # A chief who has left the club since stays on the events they did
        if tier == Position.CHIEF and person is not None and {'person', 'tier'} & set(self.changed_data) \
                and not may_be_chief(person):
            refused = refused_chief(person)
            if refused:
                self.add_error('person', refused)
            else:
                self.needs_anyway = True
                if CrewFormSet.ANYWAY not in self.data:
                    self.add_error('person', NOT_A_CHIEF % person)
        return cleaned

    def _save_m2m(self):
        """The parts as a form saves them, then the department, which is a row of its own."""
        from events.crew import set_area
        super()._save_m2m()
        set_area(self.instance, self.cleaned_data['department'], self.cleaned_data.get('lead', False))


class CrewFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
    """The crew of an event or a group. A person is in each department once; someone in two departments has two rows."""
    ANYWAY = 'chief_anyway'  # the page's tick that saves a crew chief who isn't usually one

    @property
    def offers_anyway(self):
        """Whether to show *Save anyway*: only once a row was stopped for it, so the usual case never sees it."""
        return self.is_bound and any(form.needs_anyway for form in self.forms)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            load_picked(self.forms, 'person')

    def clean(self):
        seen = set()
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None)
            if not data or data.get('DELETE') or not data.get('person') or not data.get('department'):
                continue
            key = (data['person'].pk, data['department'].pk)
            if key in seen:
                raise ValidationError("%s is in %s twice. Give them one row there." % (data['person'], data['department']))
            seen.add(key)
        super().clean()


class PostPositionForm(forms.Form):
    """A crew position posted on Crew wanted from its event (``docs/plans/crew-posting.md``, P6): that many crew rows
    with nobody in them, in one department, with a role and a call time if given."""
    # On this form only, the tiers read as members would say them (the maintainer, 2026-12-28)
    tier = forms.ChoiceField(choices=((Position.CHIEF, 'Crew chief'), (Position.ASSIGNED, 'Crew')),
                             initial=Position.ASSIGNED, label="Crew chief or crew")
    department = forms.TypedChoiceField(coerce=int, label="Department")
    role = forms.CharField(max_length=64, required=False, label="Role", help_text="The job, such as Camera op or A2.")
    call_time = SplitDateTimeField(required=False, label="Call time",
                                   help_text="Leave it empty when nobody has a time yet.")
    count = forms.IntegerField(min_value=1, max_value=10, initial=1, label="How many",
                               help_text="Each is a row of its own, for one person.")

    def __init__(self, event, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].choices = [('', "Choose one"), *PositionForm.departments_for(event)]
        self.helper = FormHelper()
        self.helper.layout = Layout('tier', 'department', 'role', 'call_time', 'count', form_footer("Post"))

    def save(self, event):
        """Make the rows, and give back how many."""
        from events.crew import set_area
        department = Category.objects.get(pk=self.cleaned_data['department'])
        for _ in range(self.cleaned_data['count']):
            position = Position.objects.create(event=event, tier=self.cleaned_data['tier'],
                                               role=self.cleaned_data['role'].strip(),
                                               call_time=self.cleaned_data['call_time'])
            set_area(position, department)
        return self.cleaned_data['count']


class PostStagehandsForm(forms.ModelForm):
    """Posting an event for stagehands on Crew wanted, with how many if they like, or taking it down
    (``docs/plans/crew-posting.md``, P7)."""

    class Meta:
        model = BaseEvent
        fields = ('wants_stagehands', 'stagehands_wanted')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['stagehands_wanted'].widget.attrs['min'] = 1
        self.helper = FormHelper()
        self.helper.layout = Layout('wants_stagehands', 'stagehands_wanted',
                                    form_footer("Save changes" if self.instance.wants_stagehands else "Post"))

    def clean_stagehands_wanted(self):
        wanted = self.cleaned_data.get('stagehands_wanted')
        if wanted == 0:
            raise ValidationError("Leave it empty for any number.")
        return wanted


class ChooseForm(forms.Form):
    """Which of the people who asked for a wanted crew row gets it. Someone who isn't usually a crew chief is stopped once
    for a chief's row, and gets it when *Assign them anyway* is ticked."""
    person = forms.ChoiceField(label="Assign to", widget=forms.RadioSelect)
    anyway = forms.BooleanField(label="Assign them anyway", required=False)

    def __init__(self, *args, people, **kwargs):
        super().__init__(*args, **kwargs)
        self.people = {str(candidate['person'].pk): candidate for candidate in people}
        self.fields['person'].choices = [(pk, str(candidate['person'])) for pk, candidate in self.people.items()]
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout('person')

    def clean(self):
        cleaned = super().clean()
        candidate = self.people.get(cleaned.get('person'))
        if candidate:
            cleaned['person'] = candidate['person']
            if candidate.get('refused'):
                self.add_error('person', candidate['refused'])
            elif candidate['warning']:
                self.helper.layout = Layout('person', 'anyway')  # offered only once it is needed
                if not cleaned.get('anyway'):
                    self.add_error('person', candidate['warning'])
        return cleaned


class SignupForm(forms.ModelForm):
    """ "I'm coming": which parts of the event, whether they're there the whole time or late or leaving early (with the
    time, picked as a time of day and put on the day of those parts by ``crew.on_the_day``), and a note for the crew
    chiefs. The time boxes for a choice that doesn't need them are hidden by static/js/signup-times.js and ignored here."""
    WHOLE, LATE, EARLY, BOTH = 'whole', 'late', 'early', 'both'
    PLANS = ((WHOLE, "The whole time"), (LATE, "I'll be late"), (EARLY, "I have to leave early"),
             (BOTH, "Late, and leaving early"))

    plan = forms.ChoiceField(label="How long can you stay?", choices=PLANS, initial=WHOLE, required=False,
                             widget=forms.RadioSelect(attrs={'data-signup-plan': ''}))
    arrive_time = forms.TimeField(label="I'll get there at", required=False,
                                  widget=forms.TimeInput(attrs={'type': 'time', 'data-signup-for': 'late both'}))
    leave_time = forms.TimeField(label="I have to leave at", required=False,
                                 widget=forms.TimeInput(attrs={'type': 'time', 'data-signup-for': 'early both'}))

    calendar = forms.BooleanField(label="Add it to my calendar", required=False,
                                  help_text="An invite by email, kept up to date if the event changes.")

    field_order = ('occurrences', 'plan', 'arrive_time', 'leave_time', 'note', 'calendar')

    class Meta:
        model = CrewSignup
        fields = ('occurrences', 'note')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        signup = self.instance
        parts = signup.event.occurrences.all()
        if parts:
            self.fields['occurrences'].queryset = parts
            # The page is already about the event, so an occurrence goes by its own name and when it is
            self.fields['occurrences'].label_from_instance = lambda part: "%s, %s" % (
                part.name, format_range(part.start, part.end))
            self.fields['occurrences'].label = "Which occurrences?"
            self.fields['occurrences'].help_text = "Tick none if you aren't sure yet."
        else:
            del self.fields['occurrences']
        if signup.arrives or signup.leaves:
            self.initial['plan'] = {(True, False): self.LATE, (False, True): self.EARLY, (True, True): self.BOTH}[
                (bool(signup.arrives), bool(signup.leaves))]
        if signup.arrives:
            self.initial['arrive_time'] = timezone.localtime(signup.arrives).time()
        if signup.leaves:
            self.initial['leave_time'] = timezone.localtime(signup.leaves).time()
        self.fields['note'].label = "Anything the crew chiefs should know?"
        self.fields['note'].required = False
        self.helper = FormHelper()
        self.helper.form_tag = False

    def clean(self):
        from events.crew import on_the_day
        cleaned = super().clean()
        plan, event = cleaned.get('plan'), self.instance.event
        late, early = plan in (self.LATE, self.BOTH), plan in (self.EARLY, self.BOTH)
        if late and not cleaned.get('arrive_time'):
            self.add_error('arrive_time', "When will you get there?")
        if early and not cleaned.get('leave_time'):
            self.add_error('leave_time', "When do you have to leave?")
        parts = cleaned.get('occurrences') or ()
        arrives = on_the_day(event, cleaned['arrive_time'], parts) if late and cleaned.get('arrive_time') else None
        leaves = on_the_day(event, cleaned['leave_time'], parts) if early and cleaned.get('leave_time') else None
        if arrives and leaves and leaves <= arrives:
            self.add_error('leave_time', "That's before you get there.")
        self.instance.arrives, self.instance.leaves = arrives, leaves
        return cleaned

    def outside_the_event(self):
        """The times they gave that fall outside the event, to warn about after saving."""
        from events.crew import outside_the_event
        signup = self.instance
        return [moment for moment in (signup.arrives, signup.leaves)
                if moment and outside_the_event(signup.event, moment, signup.occurrences.all())]


class CrewCheckinForm(forms.Form):
    """Pick the event to check in to, or to open bulk check-in for (``title`` says which, and names the button), from
    the events on now. With one, it is already picked, as is ``picked`` (an event's Check in button) when it is one of
    them."""

    def __init__(self, *args, events, title, picked=None, **kwargs):
        super().__init__(*args, **kwargs)
        options = [(str(event.pk), event.event_name) for event in events]
        if len(options) == 1:
            picked = options[0][0]
        elif picked not in dict(options):
            picked = None
        self.fields['event'] = forms.ChoiceField(choices=options, label="Select event", widget=forms.RadioSelect,
                                                 initial=picked)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            Field('event'),
            FormActions(Submit('save', 'Check in' if title == 'Check in' else 'Open', css_class='w-100')))


class CrewCheckoutForm(forms.Form):
    """Check-out, step one: when you came and when you left. A check-out in the future is refused."""
    checkin = SplitDateTimeField(required=True, label="Came")
    checkout = SplitDateTimeField(required=True, label="Left")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="lnl-section-title">Does this look correct?</h2>'),
            Field('checkin', css_class="mb-2"),
            Field('checkout', css_class="mb-2"),
            FormActions(Submit('save', 'Next', css_class='w-100')))

    def clean(self):
        cleaned_data = super().clean()
        came, left = cleaned_data.get('checkin'), cleaned_data.get('checkout')
        now = timezone.now()
        if came and came > now:
            self.add_error('checkin', "That's in the future. Put when you came.")
        if left and left > now:
            self.add_error('checkout', "That's in the future. Put when you left, or now.")
        if came and left and left < came and not self.errors:
            self.add_error('checkout', "That's before you came. If you stayed past midnight, Left is on the next day."
                           if left + datetime.timedelta(days=1) > came else
                           "That's before you came. Check both dates.")
        return cleaned_data


class CheckoutHoursForm(forms.Form):
    """What someone's time on an event went on, one box for each category and one for General, adding up to ``total_hrs``.
    ``split`` fills them in. It is step two of checking out, with ``retime`` to go back to step one, and the page that shares
    hours out again afterwards."""

    def __init__(self, *args, categories, total_hrs, split=None, retime=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.total_hrs = total_hrs
        self.categories = {'hours_%d' % category.pk: category for category in categories}
        self.categories['hours_general'] = None
        split = split or {}
        for name, category in self.categories.items():
            self.fields[name] = forms.DecimalField(
                label=category.name if category else 'General', required=False, min_value=0, decimal_places=2,
                initial=split.get(category),
                widget=forms.NumberInput(attrs={'step': '0.25', 'inputmode': 'decimal'}))
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="lnl-section-title">What did you work on?</h2>'
                 '<p>You were here for <strong>%s</strong>. Split that between what you helped with. General is '
                 'for anything else.</p>' % self.total_words),
            *self.categories,
            FormActions(Submit('save', 'Check out' if retime else 'Save changes', css_class='w-100')))
        if retime:
            self.helper.layout.append(HTML('<p class="mt-3 text-center"><a href="?again=1">Change the times</a></p>'))

    @property
    def total_words(self):
        """The total as people say it, such as "1 hour" or "2.5 hours"."""
        return '%s hour%s' % (format(self.total_hrs.normalize(), 'f'), '' if self.total_hrs == 1 else 's')

    def split(self):
        """``{category or None: hours}`` for what was filled in."""
        return {category: self.cleaned_data[name] for name, category in self.categories.items()
                if self.cleaned_data.get(name)}

    def clean(self):
        cleaned_data = super().clean()
        if not self.errors and sum(self.split().values()) != self.total_hrs:
            raise ValidationError('These have to add up to %s.' % self.total_words)
        return cleaned_data


class BulkCheckinForm(forms.Form):
    """Checking crew in and out at the door, with the result of the last one above the boxes: by WPI ID, scanned,
    swiped or typed, or by name when there is no scanner. ``by`` is the box used last, which keeps the cursor."""
    # A phone shows its number pad; the number shows as typed, so a wrong one can be seen
    id = forms.IntegerField(required=False, label="Scan or swipe WPI ID", widget=forms.TextInput(
        attrs={'inputmode': 'numeric', 'autocomplete': 'off'}))
    person = AutoCompleteSelectField('Users', required=False, label="Or type their name, pick them, and press Enter")

    #: What to say after a swipe: the alert's color and its words.
    RESULTS = {
        'checkin-success': ('success', "Welcome {{ form.user_name }}"),
        'checkin-fail': ('danger', "Not checked in. They are checked in to another event."),
        'not-involved': ('warning', "Not checked in. Only the people working on this event can check in to it. A crew "
                                    "chief can add their hours afterwards."),
        'checkout-success': ('success', "Bye. Thanks for your help!"),
        'fail': ('danger', "Nobody has that WPI ID. Swipe again, or type it."),
        'no-one': ('danger', "Pick someone from the list as you type their name."),
    }

    def __init__(self, *args, by='id', **kwargs):
        result = kwargs.pop('result')
        # Names are people's own words, so the page escapes them rather than building them into a template
        self.event_name, self.user_name = kwargs.pop('event'), kwargs.pop('user_name')
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form lnl-bulk-checkin"
        self.helper.form_method = 'post'
        self.helper.form_action = ""
        output = HTML("")
        if result:
            color, words = self.RESULTS.get(result, ('danger', "That didn't work. Swipe again."))
            output = HTML('<div class="alert alert-%s lnl-bulk-result" role="status">%s</div>' % (color, words))
        # The result sits above the box, where the keyboard of a phone or tablet doesn't cover it.
        self.helper.layout = Layout(
            output,
            Field('id'),
            Field('person'),
            FormActions(Submit('save', 'Check in or out')),
        )
        super().__init__(*args, **kwargs)
        self.fields['person' if by == 'person' else 'id'].widget.attrs['autofocus'] = 'autofocus'
