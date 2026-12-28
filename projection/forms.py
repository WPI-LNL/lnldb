"""Projection forms: projectionists, PITs, PIT requests, adding a term's showings, and a film showing, the event
attached to one and a night's MyWPI link."""
import datetime

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions, InlineCheckboxes
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit
from django import forms
from django.forms.models import inlineformset_factory
from django.db import transaction
from django.db.models import Count, F, Max, Min, Prefetch, Q
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from data.forms import LinesInlineFormSet, Section, SplitDateTimeField, form_footer
from data.since_opened import LineSinceOpened, SinceOpened
from data.templatetags.lnldb_tags import day
from events.fields import GroupedModelChoiceField
from events.making import prepare, settle
from events import terms
from events.models import Event2019, EventGroup, EventKind, Location, Program, Service, Term
from events.states import State
from events.visibility import visible_to
from events.workflow import move
from projection import film_showings
from projection.models import FilmShowing, PitInstance, PITLevel, Projectionist, PitRequest, Night


class ProjectionistUpdateForm(LineSinceOpened, forms.ModelForm):
    """A projectionist's license number and expiry."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            'license_number',
            'license_expiry',
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = Projectionist
        fields = ('license_number', 'license_expiry')


class ProjectionistForm(forms.ModelForm):
    """Add a projectionist: who, and their license."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'user',
            'license_number',
            'license_expiry',
            FormActions(
                Submit('save', 'Add projectionist'),
            )
        )
        super().__init__(*args, **kwargs)

    user = AutoCompleteSelectField('Users', required=True, label="Person")

    class Meta:
        model = Projectionist
        fields = ('user', 'license_number', 'license_expiry')


class InstanceForm(LineSinceOpened, forms.ModelForm):
    """One PIT in a projectionist's PIT formset: level, date, valid."""

    created_on = forms.DateField()  # the site's date box (helpers/widgets.py), with its calendar

    class Meta:
        model = PitInstance
        fields = ('pit_level', 'created_on', 'valid')


class BulkUpdateForm(forms.Form):
    """Give one PIT level, on one date, to several people at once (making them projectionists if needed)."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Field('users'),
            Field('date'),
            Field('pit_level'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super().__init__(*args, **kwargs)

    users = AutoCompleteSelectMultipleField('Users', required=True, label="People")
    date = forms.DateField()
    pit_level = forms.ModelChoiceField(queryset=PITLevel.objects.all(), empty_label=None, label="PIT level")

    def create_updates(self):
        """Record the PIT for each person picked. Someone who has it already keeps their row and its date."""
        picked = self.cleaned_data
        for user in picked['users']:
            projectionist, _ = Projectionist.objects.get_or_create(user_id=user)
            projectionist.grant(picked['pit_level'], picked['date'])


PITFormset = inlineformset_factory(Projectionist, PitInstance, form=InstanceForm, formset=LinesInlineFormSet)


#: The days a week's showings can be on: field name, label, and distance in days from the week's Saturday.
DAYS = (('monday', 'Mon', -5), ('tuesday', 'Tue', -4), ('wednesday', 'Wed', -3), ('thursday', 'Thu', -2),
        ('friday', 'Fri', -1), ('saturday', 'Sat', 0), ('sunday', 'Sun', 1))


#: The longest stretch of dates the bulk form takes at once.
MOST_DAYS = datetime.timedelta(days=366)


def term_buttons(today=None):
    """Buttons that fill the bulk form's first and last dates with a term's days of classes, to the Sunday of its last
    week, so that week's Saturday and Sunday start ticked like the rest: the term on now and the next two, A to D.
    Nothing when no term ahead is typed in."""
    today = today or timezone.localdate()
    ahead = Term.objects.filter(term__in=terms.TEACHING, classes_end__gte=today).order_by('classes_start')[:3]
    if not ahead:
        return ''

    def last(term):
        return term.classes_end + datetime.timedelta(days=6 - term.classes_end.weekday())
    buttons = format_html_join(' ', '<button type="button" class="btn btn-outline-secondary" data-fill-dates='
                               '"id_date_first id_date_second {} {}">{}</button>',
                               ((max(t.classes_start, today).isoformat(), last(t).isoformat(),
                                 terms.code_of(t.term, t.year)) for t in ahead))
    return format_html('<div class="mb-3"><span class="form-label d-block">Fill the dates with a term</span>{}'
                       '</div>', buttons)


def showing_time(film):
    """When a showing starts unless step one says otherwise: the Film kind's usual start, or 8 pm."""
    return film and film.default_start or datetime.time(20)


def showing_length(film):
    """How long a showing is booked for: the Film kind's usual start to end, or three hours."""
    if film and film.default_start and film.default_end:
        day = datetime.date(2000, 1, 1)
        length = datetime.datetime.combine(day, film.default_end) - datetime.datetime.combine(day, film.default_start)
        return length if length > datetime.timedelta(0) else length + datetime.timedelta(days=1)  # ends after midnight
    return datetime.timedelta(hours=3)


class BulkCreateForm(forms.Form):
    """Step one of adding a term's showings, in three parts. The showings: on the films page or not (then with a name
    for them, and not advertised; each week with a title gets a film showing either way), and the program. Who and
    billing: who is showing them, requester, payer, rights and service. When and where: place, date range, days, time,
    and (for people who confirm events) whether to confirm them. The place starts as the usual one for films (the Film
    kind's), else the last bulk showing's; the service starts empty.

    LNL's own films bill nobody: they need no payer, and book only each film's format. Another organization pays for the
    service chosen, or has it covered by SGA, and pays for the rights at cost when LNL gets them."""
    LNL, CLIENT = 'lnl', 'client'
    LISTED, UNLISTED = 'listed', 'unlisted'
    #: The Program dropdown's choice that opens a box for a new one's name.
    NEW = 'new'
    #: Only for another organization's films: shown only then, and dropped for LNL's own.
    FOR_ANOTHER = ('billing', 'sga_funded', 'gets_rights', 'rights_cost', 'service')

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not (user and user.has_perm('events.approve_event')):
            del self.fields['auto_approve']
        self.fields['program'].choices = [('', "No program"), (self.NEW, "A new program\u2026"),
                                          *Program.objects.values_list('pk', 'name')]
        self.fields['date_second'].widget.attrs['data-not-before'] = 'id_date_first'
        for name in self.FOR_ANOTHER:
            self.fields[name].widget.attrs['data-shown-for'] = 'showing:%s' % self.CLIENT
        self.fields['rights_cost'].widget.attrs['data-shown-for'] = 'showing:%s gets_rights' % self.CLIENT
        film = EventKind.for_purpose(EventKind.Purpose.FILM)
        self.fields['time'].initial = showing_time(film)
        self.helper = FormHelper()
        self.helper.form_method = "GET"
        self.helper.layout = Layout(
            Section('The showings', 'listing', 'series', 'program', 'new_program'),
            Section('Who and billing', 'showing', 'contact', 'billing', 'sga_funded', 'gets_rights', 'rights_cost',
                    'service'),
            Section('When and where', 'location', HTML(term_buttons()), 'date_first', 'date_second',
                    InlineCheckboxes('days'), 'time',
                    *[name for name in ('auto_approve',) if name in self.fields],
                    HTML('<p class="form-text">The next page has a row for each week, Monday to Sunday. Film titles '
                         'can be filled in later.</p>')),
            FormActions(Submit('save', 'Next'), css_class='lnl-form-actions lnl-form-actions-sticky'))

        if film is not None:  # one in a group: a film made by hand elsewhere says nothing about the next batch
            self.fields['location'].initial = film.default_location_id or Event2019.objects.filter(
                kind=film, group__isnull=False).order_by('-datetime_start', '-pk').values_list('location', flat=True).first()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('listing') == self.UNLISTED:
            if not cleaned.get('series') and 'series' not in self.errors:
                self.add_error('series', "Name these showings, such as CS Social Movie.")
            elif ':' in (cleaned.get('series') or ''):
                self.add_error('series', "Type only the name, such as CS Social Movie. The film goes on the next page.")
        else:
            cleaned['listing'], cleaned['series'] = self.LISTED, ''  # films; a name typed before switching is dropped
        if cleaned.get('program') != self.NEW:
            cleaned['new_program'] = ''  # typed before choosing one from the list
            self.errors.pop('new_program', None)
        elif not cleaned.get('new_program') and 'new_program' not in self.errors:
            self.add_error('new_program', "Name the new program, such as C27 Films.")
        first, last = cleaned.get('date_first'), cleaned.get('date_second')
        for name, date in (('date_first', first), ('date_second', last)):
            if date and not 1900 <= date.year <= 9000:
                self.add_error(name, "Check the year.")
        if first and last and last < first:
            self.add_error('date_second', "The last film can't come before the first.")
        elif first and last and last - first > MOST_DAYS:  # a row for each week, so a wrong year would draw thousands
            self.add_error('date_second', "That is more than a year of films. Check the year, or add them a year at a time.")
        if cleaned.get('showing') != self.CLIENT:
            # LNL's own bill nobody, so what was typed before switching to LNL is dropped, never put on the events.
            cleaned.update(billing=None, sga_funded=False, gets_rights=False, rights_cost=None, service=None)
            for name in self.FOR_ANOTHER:
                self.errors.pop(name, None)  # a hidden box can't hold the form up
        else:
            if not cleaned.get('billing') and 'billing' not in self.errors:
                self.add_error('billing', "Needed when another organization is showing the films.")
            if not cleaned.get('gets_rights'):
                cleaned['rights_cost'] = None  # hidden while the box is unticked
                self.errors.pop('rights_cost', None)
            elif not cleaned.get('rights_cost') and 'rights_cost' not in self.errors:
                self.add_error('rights_cost', "Put the estimate for one film. It can be changed on each one later.")
        return cleaned

    listing = forms.ChoiceField(
        label="These showings are", required=False, initial=LISTED, widget=forms.RadioSelect,
        choices=((LISTED, mark_safe('On the films page<span class="form-text d-block mt-0">A film showing for each '
                                      'week, advertised on the public films page. LNL Films.</span>')),
                 (UNLISTED, mark_safe('Not on the films page<span class="form-text d-block mt-0">Film showings that '
                                        'aren&rsquo;t advertised, such as the CS department&rsquo;s weekly film.</span>'))))
    showing = forms.ChoiceField(label="Who is showing the films?", initial=LNL, widget=forms.RadioSelect,
                                choices=((LNL, "LNL"), (CLIENT, "Another organization")))
    contact = AutoCompleteSelectField('Users', required=True, label="Requester")
    billing = AutoCompleteSelectField('Orgs', required=False, label="Payer", show_help_text=False,
                                      help_text="Billed for the showings, a bill for each week.")
    sga_funded = forms.BooleanField(label="SGA-funded", required=False,
                                    help_text="For another organization whose showings SGA covers in full.")
    gets_rights = forms.BooleanField(
        label="LNL gets the rights", required=False,
        help_text="For another organization's films: they pay for the rights, SGA-funded or not. Untick it if they "
                  "get the rights themselves.")
    rights_cost = forms.DecimalField(
        label="Rights for each film", required=False, min_value=0, max_digits=8, decimal_places=2,
        help_text="An estimate, put on each film's first showing. Change it there to the real charge before billing.")
    program = forms.ChoiceField(label="Program", required=False, help_text="The term's program, such as C27 Films.")
    new_program = forms.CharField(label="Name of the new program", required=False, max_length=128,
                                  widget=forms.TextInput(attrs={'data-shown-for': 'program:%s' % NEW}),
                                  help_text="Made with the showings. A name already in the list uses that one.")
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    service = forms.ModelChoiceField(
        queryset=Service.objects.filter(category__is_projection=True, enabled_event2019=True).order_by('longname'),
        required=False, help_text="Booked on each showing, at today's price list. Leave it empty to add services on "
                                  "each event later.")
    series = forms.CharField(
        label="Name of the showings", required=False, max_length=100,
        widget=forms.TextInput(attrs={'data-shown-for': 'listing:unlisted'}),
        help_text="Only the name, without a film, such as CS Social Movie.")
    date_first = forms.DateField(label="Date of first film")
    date_second = forms.DateField(label="Date of last film")
    days = forms.MultipleChoiceField(
        choices=[(name, label) for name, label, offset in DAYS], initial=['friday', 'saturday', 'sunday'],
        widget=forms.CheckboxSelectMultiple)
    time = forms.TimeField()
    auto_approve = forms.BooleanField(label="Confirm them now", initial=True, required=False)


class DateEntryFormSetBase(forms.Form):
    """Step two: one week, Monday to Sunday, by its Saturday. A film, read as ``projection.film_showings.new_run`` reads it, or
    nothing (or ``TBD``) for a title not known yet, and a tick for each day it is shown, the days chosen in step one
    that are within its dates to start."""

    # Each day's distance in days from the week's Saturday. The names match the tick boxes below.
    days = {name: offset for name, label, offset in DAYS}

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.template = 'formset_crispy_generic.html'
        self.helper.layout = Layout(
            Field('date'),
            Field('name'),
            *self.days
        )

        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs['aria-label'] = field.label  # its column's heading says it only to people who can see it

    # Nobody types the week's Saturday: the page writes it out, and this box only sends it back.
    date = forms.DateField(label="Saturday", widget=forms.HiddenInput)
    name = forms.CharField(required=False, label="Film")

    monday = forms.BooleanField(required=False, label="Mon")
    tuesday = forms.BooleanField(required=False, label="Tue")
    wednesday = forms.BooleanField(required=False, label="Wed")
    thursday = forms.BooleanField(required=False, label="Thu")
    friday = forms.BooleanField(required=False, initial=True, label="Fri")
    saturday = forms.BooleanField(required=False, initial=True, label="Sat")
    sunday = forms.BooleanField(required=False, initial=True, label="Sun")

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if not name or film_showings.is_tbd(film_showings.read_name(name)['title']):
            return ''
        film_showings.new_run(name)  # only to check there is a title, and that it fits
        return name

    def save_objects(self, user, basics, ip=None, program=None):
        """Make an event for each ticked day, from what step one was told (``basics``, its ``cleaned_data``), at its
        time. The week's showings go in a group, under ``program`` if there is one. LNL's own bill nobody and book only
        the film's format. Otherwise they are billed together to the payer, with the service, if one was chosen, on each
        and the rights, if LNL gets them, on the first. They are confirmed if that was asked and allowed. A week with no
        day ticked makes nothing.

        With a title, the week is a run: a new film showing (``film_showings.run_for``), its showings attached and named
        from it, numbered from 1 when there is more than one (``LNL Presents: Die Hard in 35mm #1``). With none, they
        are placeholders named ``Film TBD #1`` and so on, for the film list's Waiting for a title section. A batch not
        on the films page (step one's name for the showings) makes film showings that are not advertised, presented by
        that name: its events are ``CS Social Movie: Jaws``, or ``CS Social Movie: TBD`` until the title is known."""
        if not self.is_valid():
            return []
        title, series = self.cleaned_data['name'], (basics.get('series') or '').strip()
        nights = sorted(datetime.timedelta(days=days) for name, days in self.days.items() if self.cleaned_data[name])
        if not nights:
            return []
        lnl_own, payer = basics.get('showing') == BulkCreateForm.LNL, basics.get('billing')
        film = EventKind.for_purpose(EventKind.Purpose.FILM)
        start = datetime.datetime.combine(self.cleaned_data['date'], basics.get('time') or showing_time(film))
        end = start + showing_length(film)
        film_showing = film_showings.run_for(title, series) if title else None

        out = []
        with transaction.atomic():
            if film_showing is not None:
                film_showing.save()
            group = EventGroup.objects.create(
                name=_group_name(film_showing, series)[:film_showings.GROUP_NAME_MAX], program=program, payer=None if lnl_own else payer,
                lnl_own=lnl_own, location=basics['location'])
            for n, offset in enumerate(nights, start=1):
                event = prepare(Event2019(
                    kind=film, event_name=_night_name(film_showing, series, n if len(nights) > 1 else None),
                    contact=basics['contact'], location=basics['location'], program=program,
                    lnl_own=lnl_own, is_sga_funded=bool(basics.get('sga_funded')) and not lnl_own, send_survey=False,
                    datetime_start=timezone.make_aware(start + offset), datetime_end=timezone.make_aware(end + offset)),
                    user, ip)
                event.save()
                if film_showing is not None:
                    Night.objects.create(event=event, film_showing=film_showing)
                    film_showings.book_format(film_showing, [event])
                if payer is not None:
                    event.org.add(payer)
                if not lnl_own:
                    _charge_client(event, basics, film_showing, first=n == 1)
                settle(event, user, group)
                # Confirmed here, since there is no way to confirm many events at once.
                if basics.get('auto_approve') and user.has_perm('events.approve_event'):
                    move(event, State.CONFIRMED, user, note='Added by the bulk film form.', quiet=True)
                out.append(event)
        return out


def _group_name(film_showing, series):
    """What a week's group is called: its film, or the batch's own name (``series``) with the film after it."""
    if series:
        return film_showings.series_name(series, film_showing and film_showing.title)
    return film_showing.title if film_showing else film_showings.TBD_NAME


def _night_name(film_showing, series, n):
    """What one night's event is called. ``n`` is its number in the week, None when it is the only one."""
    if film_showing is not None:
        return film_showings.night_name(film_showing, n)
    if series:
        return film_showings.series_name(series)
    return film_showings.TBD_NAME + (' #%d' % n if n else '')


def _charge_client(event, basics, film_showing, first):
    """What another organization pays for on a night: the service, if one was chosen, and on the first the rights."""
    if basics.get('service') and not event.serviceinstance_set.filter(service=basics['service']).exists():
        event.serviceinstance_set.create(service=basics['service'])
    if basics.get('gets_rights') and first:
        # Passed on at cost, so with no LNL fee on it
        event.rentals.create(name=film_showings.rights_name(film_showing or film_showings.TBD_NAME),
                             cost=basics['rights_cost'], rental_fee_applied=False)


class PITRequestForm(SinceOpened, forms.ModelForm):
    """A member asks for a PIT level, with a preferred time."""
    KEEP_OTHERS = True
    #: The boxes after the level and the time. The Head Projectionist's version has one.
    more = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Field('level'),
            Field('scheduled_for', css_class="form-control"),
            *self.more,
            FormActions(Submit('save', 'Save changes' if self.instance.pk else 'Request PIT')))

    level = forms.ModelChoiceField(queryset=PITLevel.objects.all(), empty_label=None, label="PIT")
    scheduled_for = SplitDateTimeField(label="Preferred time", required=False)

    class Meta:
        model = PitRequest
        fields = ('level', 'scheduled_for')


class PITRequestAdminForm(PITRequestForm):
    """The Head Projectionist's version: also approve and schedule. It approves what is on the page, so anything the
    trainee changed since comes back first."""
    KEEP_OTHERS = False
    more = ('approved',)

    scheduled_for = SplitDateTimeField(label="Date and time", required=True)
    approved = forms.BooleanField(label="Approve", required=False,
            help_text='Approves the request and schedules the PIT.')

    class Meta(PITRequestForm.Meta):
        fields = ('level', 'scheduled_for', 'approved')


class FilmShowingForm(SinceOpened, forms.ModelForm):
    """A film's details, poster and whether it is advertised (``docs/plans/films.md``)."""
    KEEP_OTHERS = True

    class Meta:
        model = FilmShowing
        fields = ('title', 'year', 'format', 'presents', 'rating', 'runtime', 'blurb', 'poster', 'advertised')
        widgets = {'blurb': forms.Textarea(attrs={'rows': 4})}

    rename = forms.BooleanField(
        label="Rename its nights to match", required=False, initial=True,
        help_text="Each night not yet closed or billed is named from the film and numbered soonest first: LNL "
                  "Presents: Jaws in 35mm #1. Untick to keep names changed by hand.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['format'].queryset = film_showings.formats().order_by('longname')
        # A format no longer offered can't be picked again, but it stays until another is
        current = self.instance.format
        self.retired = current if current is not None and current not in self.fields['format'].queryset else None
        self.fields['format'].empty_label = "%s (no longer offered)" % self.retired if self.retired else "Not chosen yet"
        shown = list(self.Meta.fields)
        if self.instance.pk and self.instance.nights.exists():
            shown.append('rename')  # a new film has no showings to rename yet
        else:
            del self.fields['rename']
        self.helper = FormHelper()
        self.helper.layout = Layout(
            *([HTML("{% include 'partials/_since_opened.html' %}")] if self.instance.pk else []),
            *shown, form_footer("Save changes" if self.instance.pk else "Add film showing"))

    def save(self, commit=True):
        if self.instance.format is None:
            self.instance.format = self.retired
        return super().save(commit)


#: How far from an event the film showings offered for it have a night, unless every one is asked for.
NEAR_DAYS = 60


class FilmShowingChoiceField(forms.ModelChoiceField):
    """A film showing with the days of the nights the viewer may see, so the same film shown in two years reads
    differently."""

    def label_from_instance(self, film_showing):
        days = [day(night.event.datetime_start) for night in film_showing.nights.all()]
        if len(days) > 3:
            days = days[:3] + ['%d more' % (len(days) - 3)]
        if not days:
            n = film_showing.count
            days = ["%d night%s you can't see" % (n, '' if n == 1 else 's') if n else 'no nights yet']
        return ' · '.join([str(film_showing)] + days)


class EventFilmShowingForm(forms.Form):
    """The film an event shows, chosen on the event's page: those with a night near it or none yet, the one whose next
    night comes soonest first, or with ``every``, all of them, newest first. The one it shows now is always offered.
    Only the nights ``user`` may see count as near it, set the order and give their day."""
    film_showing = FilmShowingChoiceField(queryset=FilmShowing.objects.none())

    def __init__(self, *args, user, event=None, every=False, current=None, **kwargs):
        super().__init__(*args, **kwargs)
        seen = visible_to(user, Night.objects.all(), 'event__')
        shown = FilmShowing.objects.annotate(
            next=Min('nights__event__datetime_start', filter=Q(
                nights__in=seen, nights__event__datetime_start__gte=timezone.now())),
            last=Max('nights__event__datetime_start', filter=Q(nights__in=seen)), count=Count('nights', distinct=True)
        ).prefetch_related(Prefetch('nights', queryset=seen.select_related('event').order_by('event__datetime_start')))
        field = self.fields['film_showing']
        if every:
            field.queryset = shown.order_by(F('last').desc(nulls_first=True), 'title')
            field.help_text = mark_safe('Every film showing, newest first. <a href="?">Only those near this event</a>')
        else:
            near = (event.datetime_start - datetime.timedelta(days=NEAR_DAYS),
                    event.datetime_start + datetime.timedelta(days=NEAR_DAYS))
            field.queryset = shown.filter(Q(nights__isnull=True)
                                          | Q(nights__in=seen, nights__event__datetime_start__range=near)
                                          | Q(pk=current)).distinct().order_by(
                F('next').asc(nulls_last=True), F('last').desc(nulls_last=True), 'title')
            field.help_text = format_html(
                'Those with a night within {} days of this event, or none yet. <a href="?every=1">Show every film '
                'showing</a>', NEAR_DAYS)
        self.helper = FormHelper()
        self.helper.layout = Layout('film_showing', form_footer("Attach"))


class NightForm(forms.ModelForm):
    """A showing's MyWPI link."""

    class Meta:
        model = Night
        fields = ('mywpi_url',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('mywpi_url', form_footer("Save changes"))
