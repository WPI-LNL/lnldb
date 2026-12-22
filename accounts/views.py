"""People: profiles, the member lists, adding and editing people, radio (MDC) lists, radios (LNL's own and members') and
the repeater guidelines, the Secretary's *Membership* page, Preferences, officer photos, passwords and login. The
Secretary's *Terms and meetings* is ``secretary.py``, and the new member wizard ``onboarding.py``."""
from datetime import timedelta
import csv
import logging
import math

from crispy_forms.helper import FormHelper
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.models import Group
from django.contrib.auth.views import LoginView, PasswordResetView as DjangoPasswordResetView
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Count, Sum
from django.forms import modelformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views import generic
from django_saml2_auth.views import signin as saml_login

from data.backends import WAIT, count_try, too_many_tries
from data.forms import form_footer
from emails import letters
from events import office_hours, reports
from events.crew import chiefs_of
from events.models import Category, Event2019, HAS_PROJECTION, Hours
from events.states import State
from events.visibility import visible_to
from meetings import terms as meeting_terms
from meetings.models import Meeting
from helpers import mixins, challenges
from helpers.util import own_page
from projection.models import PITLevel, PitInstance, Projectionist
from slack.api import find_user, lookup_user, check_presence, user_add, user_kick

from . import forms, radios as radio_moves
from .forms import RadioFormSet
from .models import Officer, ProfilePhoto, Radio, RadioChange, RadioMove, UserPreferences, mdc_key

logger = logging.getLogger(__name__)


class UserAddView(mixins.SetFormMsgMixin, mixins.HasPermMixin, mixins.ConditionalFormMixin, generic.CreateView):
    """Add a new user by hand. Rarely needed: someone's first WPI login makes their account."""
    form_class = forms.UserAddForm
    model = get_user_model()
    perms = 'accounts.add_user'
    template_name = 'form_crispy.html'
    msg = "Add user manually"

    def get_success_url(self):
        return reverse('accounts:detail', args=(self.object.id,))


class UserUpdateView(mixins.HasPermOrTestMixin, mixins.ConditionalFormMixin, generic.UpdateView):
    """Update user profile. Open to the person themselves and to whoever may change any part of it
    (``forms.UserEditForm``)."""
    slug_field = "username"
    slug_url_kwarg = "username"
    model = get_user_model()
    form_class = forms.UserEditForm
    template_name = "form_crispy.html"
    perms = 'accounts.change_user'

    def user_passes_test(self, request, *args, **kwargs):
        person = self.get_object()
        return request.user == person or any(request.user.has_perm(perm, person)
                                             for perm in ('accounts.edit_mdc', 'accounts.change_membership'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['msg'] = "Edit profile: %s" % self.object
        return context

    def form_valid(self, form):
        if 'groups' in form.changed_data and 'groups' in form.cleaned_data:
            old, new = form.initial['groups'], form.cleaned_data['groups']
            if not old and Group.objects.get(name='Associate') in new:
                self.send_welcome()
            self.follow_officers(old, new)
            # Not done: putting new active members in the active Slack channel (and taking others out) waits for the Slack
            # integration, a long-term project (docs/plans/deploy.md).

        messages.success(self.request, "Profile saved.", extra_tags='success')
        return super().form_valid(form)

    def send_welcome(self):
        """Email someone who was unaffiliated and is now an associate member: the Secretary's words
        (``emails/letters.py``), with the term's meetings as the Secretary set them."""
        email = letters.email('welcome', letters.welcome_values(self.object, meeting_terms.public_meetings()),
                              [self.object.email], bcc=[settings.EMAIL_TARGET_S],
                              reply_to=[settings.EMAIL_TARGET_S])
        try:
            email.send()
        except OSError:
            logger.exception("The welcome email could not be sent")
            messages.warning(self.request, "The membership is saved, but the welcome email couldn't be sent. Send %s "
                                           "a welcome yourself." % self.object.email)
        else:
            messages.success(self.request, "Welcome email sent.")

    def follow_officers(self, old, new):
        """Only an officer holds a position and is in exec's Slack channel, and their staff status came with the office,
        so keep all three in step with their groups."""
        exec_group = Group.objects.get(name="Officer")
        if exec_group not in new:
            position = Officer.objects.filter(user=self.object).first()
            if position:
                position.user = position.img = None
                position.save()
            if exec_group in old and self.object.is_staff and not self.object.is_superuser:
                self.object.is_staff = False
                messages.info(self.request, "%s can no longer open the admin. Tick Staff status there if they still "
                                            "need it." % self.object)
            slack_user = lookup_user(self.object.email)
            if slack_user and exec_group in old:
                user_kick(settings.SLACK_TARGET_EXEC, slack_user)
        elif exec_group not in old:
            slack_user = lookup_user(self.object.email)
            if slack_user:
                user_add(settings.SLACK_TARGET_EXEC, slack_user)

    def get_success_url(self):
        return reverse('accounts:detail', args=(self.object.id,))


class UserDetailView(mixins.HasPermOrTestMixin, generic.DetailView):
    """View user profile"""
    slug_field = "username"
    slug_url_kwarg = "username"
    queryset = get_user_model().objects.select_related('exec_position').prefetch_related('groups')
    template_name = "userdetail.html"
    perms = ['accounts.view_user']

    def get_object(self, queryset=None):
        """The person, read once: who may look is asked before the page is drawn."""
        if getattr(self, 'object', None) is None:
            self.object = super().get_object(queryset)
        return self.object

    def user_passes_test(self, request, *args, **kwargs):
        # members looking at other members is fine, and you should always be able to look at yourself.
        person = self.get_object()
        if request.user == person:
            return True
        if person.is_lnl:
            return request.user.has_perm('accounts.view_member')
        return request.user.has_perm('accounts.view_user', person)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['u'] = u = self.object
        hours = u.hours.filter(hours__isnull=False).select_related('event', 'service__category', 'category')
        chiefed = chiefs_of(u).select_related('event').order_by('-event__datetime_start')
        chiefed_2012 = u.crewchiefx.all()
        # The totals count everything, but only someone's own page names the events hidden from whoever is looking
        context['hour_total'] = u.hours.filter(hours__isnull=False).aggregate(
            hours=Sum('hours'), events=Count('event', distinct=True))
        context['chiefed_count'] = chiefed.values('event').distinct().count() + chiefed_2012.count()
        if self.request.user != u:
            hours = visible_to(self.request.user, hours, path='event__')
            chiefed = visible_to(self.request.user, chiefed, path='event__')
            chiefed_2012 = visible_to(self.request.user, chiefed_2012)
        # Someone who led two departments has two rows on the event
        context.update(hours=hours, chiefed=list(dict.fromkeys(chief.event for chief in chiefed))
                       + list(chiefed_2012.order_by('-datetime_start')))
        context['meetings'] = list(u.meeting_set.select_related('meeting_type').order_by('-datetime')
                                   .defer('agenda', 'minutes', 'minutes_private'))
        context['trainings'] = u.trainings.select_related(
            'person', 'revoked_by', 'training__training_type', 'training__trainer').order_by(
            'training__training_type__name', '-training__date')
        # Their highest valid PIT, as the projectionist lists show it (#724).
        if self.request.user.has_perm('projection.view_pits'):
            context['projectionist'] = Projectionist.objects.filter(user=u).prefetch_related(
                'pitinstances__pit_level').first()

        slack_user = find_user(u.email)
        if slack_user:
            context['slack_id'] = slack_user['id']
            context['slack_username'] = slack_user['name']
            context['slack_active'] = check_presence(slack_user['id'])

        context['pending_reports'] = reports.missing(person=u, event__state=State.HAPPENED)
        context['active'] = u.is_active
        context['filmsccd'] = Event2019.objects.filter(
            HAS_PROJECTION, pk__in=chiefs_of(u).values('event'), kind__counts_in_stats=True).count()
        context['office_hours'] = [(hour.get_day, hour.hour_start, hour.hour_end) for hour in
                                   office_hours.showing().filter(officer=u).order_by('day', 'hour_start')]
        return context


class BaseUserList(mixins.HasPermMixin, generic.ListView):
    """One list of people: everyone in ``group``, or in a ``queryset`` of the list's own."""
    model = get_user_model()
    context_object_name = 'users'
    template_name = 'users.html'
    perms = ['accounts.view_member']
    name = "User List"
    group = None
    positions = False
    accounts_disabled_column = False
    #: Whether the list offers "Still a student", which leaves out those whose class year has passed.
    student_filter = False

    def students_only(self):
        return self.student_filter and self.request.GET.get('student') == '1'

    def get_queryset(self):
        # By surname, the way people look each other up. Only what the page shows, since a list can hold thousands.
        people = super().get_queryset().order_by('last_name', 'first_name', 'username')
        if self.group:
            people = people.filter(groups__name=self.group)
        if self.students_only():
            from data.search import People
            people = people.filter(People.still_students())
        shown = ['first_name', 'last_name', 'nickname', 'username', 'email', 'class_year', 'is_active']
        return people.select_related('exec_position').only(*shown, 'exec_position') if self.positions \
            else people.only(*shown)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['h2'] = self.name
        context['accounts_disabled_column'] = self.accounts_disabled_column
        context['positions_column'] = self.positions
        context['student_filter'], context['students_only'] = self.student_filter, self.students_only()
        return context


class OfficerList(BaseUserList):
    """Lists LNL officers"""
    group = "Officer"
    name = "Officers"
    positions = True


class ActiveList(BaseUserList):
    """Lists active LNL members"""
    group = "Active"
    name = "Active members"


class AwayList(BaseUserList):
    """Lists LNL members on away status"""
    group = name = "Away"


class AssociateList(BaseUserList):
    """Lists associate LNL members"""
    group = "Associate"
    name = "Associate members"
    student_filter = True


class AlumniList(BaseUserList):
    """Lists LNL alumni"""
    group = name = "Alumni"


class InactiveList(BaseUserList):
    """Lists inactive LNL members"""
    group = "Inactive"
    name = "Inactive members"
    accounts_disabled_column = True


class AllMembersList(BaseUserList):
    """Lists everyone in any group"""
    queryset = get_user_model().objects.filter(groups__isnull=False).distinct()
    name = "All members"


class LimboList(BaseUserList):
    """Lists unassociated users"""
    perms = ['accounts.view_user']
    queryset = get_user_model().objects.filter(groups__isnull=True)
    name = "Unaffiliated users"


class MeDirectView(mixins.LoginRequiredMixin, generic.RedirectView):
    """Redirects to a user's profile page"""
    def get_redirect_url(self, *args, **kwargs):
        return super().get_redirect_url(self.request.user.pk, *args, **kwargs)


def smart_login(request):
    """
    The login page. Someone already logged in goes on to the page they asked for if it is on this site, else Home
    (which also makes this a check for an active session). With Microsoft SSO on, ``?force_saml=true`` or the
    ``prefer_saml`` cookie goes straight to it. Everyone else gets the page itself, which offers SSO when it is on and
    Django's own login form.
    """
    if request.user.is_authenticated:
        return HttpResponseRedirect(own_page(request, request.GET.get('next'), reverse('home')))
    if settings.SAML2_ENABLED and "true" in (request.GET.get('force_saml'), request.COOKIES.get('prefer_saml')):
        return saml_login(request)
    return LoginView.as_view(template_name='registration/login.html', authentication_form=forms.LoginForm,
                             extra_context={'background_img': settings.LOGIN_BACKGROUND})(request)


class PasswordResetView(DjangoPasswordResetView):
    """Asks for a password reset email. One address can ask for the same email ten times in 15 minutes."""

    def form_valid(self, form):
        email = form.cleaned_data['email']
        if too_many_tries('reset', self.request, email):
            form.add_error(None, WAIT)
            return self.form_invalid(form)
        count_try('reset', self.request, email)
        return super().form_valid(form)


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def mdc(request):
    """The radio IDs (MDCs) of members and of LNL's own radios, and any MDC two of them share. Whoever may edit MDCs
    also sees who agreed to the repeater guidelines and has none, and who hasn't answered."""
    who = request.GET.get('who')
    return render(request, 'users_mdc.html', {
        'users': _with_mdc(who).order_by('last_name', 'first_name', 'mdc'),
        'who': who if who in MDC_WHO else '',
        'radios': Radio.objects.lnl(),
        'shared': shared_mdcs(),
        'waiting_for_mdc': waiting_for_mdc().order_by('first_name', 'last_name'),
        'not_agreed': not_agreed().order_by('first_name', 'last_name'),
        'h2': "Radio IDs"})


#: Whose radio IDs the page and the two files can be kept to (``?who=``), and the groups each choice keeps (#888).
#: Anything else is everyone. LNL's own radios are always listed.
MDC_WHO = {'active': ('Active', 'Officer'), 'alumni': ('Alumni',)}


def _with_mdc(who=None):
    users = get_user_model().objects.exclude(mdc__isnull=True).exclude(mdc='')
    if who in MDC_WHO:
        users = users.filter(pk__in=get_user_model().objects.filter(groups__name__in=MDC_WHO[who]).values('pk'))
    return users


def _radios_with_mdc():
    """LNL's own radios that have a radio ID. One saved in the admin may have none yet."""
    return Radio.objects.lnl().exclude(mdc__isnull=True).exclude(mdc='')


def _members():
    return get_user_model().objects.filter(groups__name__in=['Officer', 'Active', 'Away']).distinct()


def waiting_for_mdc():
    """Officers, Active and Away members who agreed to the repeater guidelines and have no radio ID yet: the
    Repeater Manager's to do, on Radio IDs and Home (docs/plans/radios.md, Phase 3)."""
    User = get_user_model()
    return _members().filter(Q(mdc__isnull=True) | Q(mdc=''), repeater_agreement__in=(User.AGREED, User.ON_PAPER))


def not_agreed():
    """Officers, Active and Away members never asked about the repeater guidelines, or who haven't answered. Someone
    who chose Not now isn't listed (R12)."""
    return _members().filter(repeater_agreement='')


def shared_mdcs():
    """Each MDC that more than one member or radio has, as ``(mdc, [names])``. Radios can't tell them apart."""
    holders = {}
    everyone = [*((user.name, user.mdc) for user in _with_mdc()),
                *((radio.name, radio.mdc) for radio in _radios_with_mdc())]
    for name, mdc in everyone:
        holders.setdefault(mdc_key(mdc), []).append(name)
    return sorted((mdc, names) for mdc, names in holders.items() if len(names) > 1)


@login_required
@permission_required('accounts.edit_mdc', raise_exception=True)
def radios(request):
    """Add, change or remove LNL's own radios: those that aren't any one member's, and which can be checked out."""
    rows = modelformset_factory(Radio, form=forms.RadioForm, can_delete=True, formset=RadioFormSet)
    formset = rows(request.POST or None, queryset=Radio.objects.lnl(), prefix='radios')
    if request.method == 'POST' and formset.is_valid():
        formset.save()
        messages.success(request, "Saved LNL's radios.")
        return HttpResponseRedirect(reverse('accounts:radio-checkout'))
    return render(request, 'users_mdc_radios.html', {'formset': formset})


@login_required
@permission_required('accounts.use_radio', raise_exception=True)
def radio_checkout(request):
    """LNL's radios that can be checked out: where each is, with Check out, Check in and Hand off; and the radio log,
    narrowed to one radio with ``?radio=<id>`` or one person with ``?person=<id>``."""
    missing = radio_moves.flagged()
    found = Radio.objects.lnl().filter(Q(checkout=True) | Q(holder__isnull=False)).select_related('holder')
    rows = sorted(((radio, radio in missing) for radio in found),
                  key=lambda row: (row[0].holder_id is None, not row[1]))  # out, then missing, then the rest
    log = RadioMove.objects.select_related('radio', 'by', 'to').prefetch_related('missing')
    radio_id, person_id = request.GET.get('radio', ''), request.GET.get('person', '')
    if radio_id.isdecimal():
        log = log.filter(radio=radio_id)
    if person_id.isdecimal():
        log = log.filter(Q(by=person_id) | Q(to=person_id))
    return render(request, 'users_radio_checkout.html', {
        'rows': rows, 'log': log[:100], 'narrowed': radio_id.isdecimal() or person_id.isdecimal()})


def _member_only(request):
    if not request.user.is_lnl:
        raise PermissionDenied


@login_required
def my_radios(request):
    """A member's own radios: each one's status and a transfer waiting, with Retire and Transfer, and the log of them
    (docs/plans/radios.md, R15)."""
    _member_only(request)
    mine = Radio.objects.filter(owner=request.user).select_related('transfer_to')
    log = RadioChange.objects.filter(Q(radio__owner=request.user) | Q(by=request.user) | Q(to=request.user))\
        .select_related('radio__owner', 'by', 'to').distinct()[:50]
    return render(request, 'users_my_radios.html', {'radios': mine, 'log': log, 'ACTIVE': Radio.ACTIVE,
                                                    'ASKED': Radio.ASKED})


@login_required
def radio_add(request):
    """A member adding their own radio, for the Repeater Manager to approve."""
    _member_only(request)
    form = forms.MemberRadioForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if not request.user.repeater_ok:
            radio_moves.record_agreement(request.user, request.user.AGREED)
        radio = radio_moves.add(form.save(commit=False), request.user, form.cleaned_data['note'])
        messages.success(request, "%s added. The Repeater Manager will approve it." % radio)
        return HttpResponseRedirect(reverse('accounts:radio-mine'))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Add your radio",
                                                'back_url': reverse('accounts:radio-mine')})


@login_required
def radio_mine_change(request, pk, change):
    """The owner retiring their radio at once, or asking to transfer it to another member."""
    _member_only(request)
    radio = get_object_or_404(Radio, pk=pk, owner=request.user)
    back = reverse('accounts:radio-mine')
    if change == 'transfer':
        form = forms.RadioTransferForm(radio, request.POST or None)
    else:
        form = forms.RadioNoteForm(request.POST or None, button='Retire it')
    if request.method == 'POST' and form.is_valid():
        try:
            if change == 'transfer':
                radio_moves.ask_transfer(radio, request.user, form.cleaned_data['to'], form.cleaned_data['note'])
                messages.success(request, "Transfer asked for. The Repeater Manager will approve it.")
            else:
                radio_moves.retire(radio, request.user, form.cleaned_data['note'])
                messages.success(request, "%s retired." % radio)
        except ValueError as error:
            messages.error(request, str(error))
        return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s %s" % ('Transfer' if change == 'transfer' else 'Retire', radio), 'back_url': back,
        'sub': "The Repeater Manager approves a transfer, since the radio is reprogrammed with the new owner's MDC."
        if change == 'transfer' else "It comes off the repeater's list now."})


@login_required
@permission_required('accounts.edit_mdc', raise_exception=True)
def radio_requests(request):
    """The Repeater Manager's queue: members' radios to approve and transfers waiting, then every member's radio in
    use, and the log."""
    in_use = Radio.objects.members().filter(status=Radio.ACTIVE).select_related('owner')\
        .order_by('owner__last_name', 'owner__first_name', 'pk')
    log = RadioChange.objects.select_related('radio__owner', 'by', 'to')[:100]
    return render(request, 'users_radio_requests.html', {'waiting': radio_moves.waiting(), 'in_use': in_use,
                                                         'log': log})


@login_required
@permission_required('accounts.edit_mdc', raise_exception=True)
def radio_decide(request, pk, decision):
    """Approve or turn down a member's radio, or a transfer of one, with a note the owner is sent."""
    radio = get_object_or_404(Radio.objects.members(), pk=pk)
    back = reverse('accounts:radio-requests')
    approve = decision == 'approve'
    form = forms.RadioNoteForm(request.POST or None, button='Approve' if approve else 'Turn down')
    if request.method == 'POST' and form.is_valid():
        try:
            radio_moves.decide(radio, request.user, approve, form.cleaned_data['note'])
            messages.success(request, "%s %s." % (radio, 'approved' if approve else 'turned down'))
        except ValueError as error:
            messages.error(request, str(error))
        return HttpResponseRedirect(back)
    what = ("the transfer of %s from %s to %s" % (radio, radio.owner, radio.transfer_to)) if radio.transfer_to_id \
        else "%s's %s" % (radio.owner, radio)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s %s" % ('Approve' if approve else 'Turn down', what), 'back_url': back,
        'sub': "Serial %s.%s The owner is sent your note." % (
            radio.serial or 'not given', ' They need help programming it.' if radio.needs_help else '')})


@login_required
def repeater_agreement(request):
    """Agreeing to the LNL Repeater Guidelines, or not now, for anyone in LNL who skipped it at onboarding or joined
    before it was asked (docs/plans/radios.md, R12)."""
    _member_only(request)
    user = request.user
    answer = user.repeater_agreement if user.repeater_agreement in (user.AGREED, user.NOT_NOW) else None
    form = forms.RepeaterAgreementForm(request.POST or None, initial={'answer': answer})
    if request.method == 'POST' and form.is_valid():
        if not answer == form.cleaned_data['answer'] == user.AGREED:  # agreeing again keeps the date they first did
            radio_moves.record_agreement(user, form.cleaned_data['answer'])
        messages.success(request, "Thanks for agreeing to the repeater guidelines." if user.repeater_ok else "Saved.")
        return HttpResponseRedirect(reverse('accounts:radio-checkout') if user.repeater_ok and
                                    user.has_perm('accounts.use_radio') else reverse('home'))
    sub = {user.AGREED: "You agreed on %s." % (date_format(user.repeater_agreed_on)
                                                if user.repeater_agreed_on else 'an earlier date'),
           user.ON_PAPER: "You agreed on paper."}.get(user.repeater_agreement, '')
    return render(request, 'form_crispy.html', {'form': form, 'msg': "LNL Repeater Guidelines", 'sub': sub})


@login_required
@permission_required('accounts.use_radio', raise_exception=True)
def radio_move(request, pk, kind):
    """Check a radio out, in or hand it off, ticking the radios in the charger."""
    radio = get_object_or_404(Radio, pk=pk)
    back = reverse('accounts:radio-checkout')
    if kind == RadioMove.OUT and not request.user.repeater_ok:
        messages.info(request, "Agree to the repeater guidelines first, then check the radio out.")
        return HttpResponseRedirect(reverse('accounts:radio-agreement'))
    if not radio_moves.allowed(radio, kind):
        messages.error(request, radio_moves.where_it_is(radio))
        return HttpResponseRedirect(back)
    form = forms.RadioMoveForm(radio, kind, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            entry = radio_moves.move(radio, kind, request.user, data.get('in_charger', []), to=data.get('to'),
                                     shown=data.get('shown'))
        except ValueError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "%s %s." % (radio, entry.get_kind_display().lower()))
            if entry.missing.exists():
                messages.warning(request, "Not in the charger: %s. They show as missing until a check finds them." %
                                 ', '.join(str(gone) for gone in entry.missing.all()))
            return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s %s" % (radio_moves.VERBS[kind], radio), 'back_url': back,
        'sub': "With %s" % radio.holder if radio.holder_id else "In the charger"})


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def mdc_raw(request):
    """Downloads the XTS/APX call list: members' radio MDCs, then LNL's own radios"""
    context = {'users': [*_with_mdc(request.GET.get('who')).order_by('last_name'), *_radios_with_mdc()]}

    response = render(request, 'users_mdc_raw.csv', context)
    response['Content-Disposition'] = 'attachment; filename="lnl_mdc.csv"'
    response['Content-Type'] = 'text/csv'
    return response


# Motorola CPS2's contact import for XPR radios: every column of its Contacts sheet, as (column key, column label).
# CPS2 wants both header rows, and every column present even when empty.
XPR_CONTACT_COLUMNS = (
    ('ContactName', 'Contact Name'),
    ('Delete_Contact', 'Delete_Contact'),
    ('Rename_Contact', 'Rename_Contact'),
    ('Comments', 'Comments'),
    ('Delete_FiveToneCalls', 'Delete_FiveToneCalls'),
    ('FiveToneCalls-S5CLDLL_5TTELEGRAM', 'Five Tone Calls - Telegram'),
    ('FiveToneCalls-S5CLDLL_5TCALLADD', 'Five Tone Calls - Address'),
    ('Delete_MDCCalls', 'Delete_MDCCalls'),
    ('MDCCalls-AU_CALLLSTID', 'MDC Calls - Call ID (Hex)'),
    ('MDCCalls-AU_MDCSYS', 'MDC Calls - MDC System'),
    ('MDCCalls-AU_RVRTPERS_Zone', 'MDC Calls - Revert Channel Zone'),
    ('MDCCalls-AU_RVRTPERS', 'MDC Calls - Revert Channel'),
    ('MDCCalls-AU_SPTPLDPL', 'MDC Calls - Strip TPL/DPL'),
    ('MDCCalls-AU_CALLTYPE', 'MDC Calls - Call Type'),
    ('Delete_QuikCallIICalls', 'Delete_QuikCallIICalls'),
    ('QuikCallIICalls-QU_QCIISYS', 'Quik CallII Calls - Quik-Call II System'),
    ('QuikCallIICalls-QU_RVRTPERS_Zone', 'Quik CallII Calls - Revert Channel Zone'),
    ('QuikCallIICalls-QU_RVRTPERS', 'Quik CallII Calls - Revert Channel'),
    ('QuikCallIICalls-QU_CALLFORMAT', 'Quik CallII Calls - Call Format'),
    ('QuikCallIICalls-QU_TONEATXFRE', 'Quik CallII Calls - Tone A Freq (Hz)'),
    ('QuikCallIICalls-QU_CODEA', 'Quik CallII Calls - Tone A Code'),
    ('QuikCallIICalls-QU_TONEBTXFRE', 'Quik CallII Calls - Tone B Freq (Hz)'),
    ('QuikCallIICalls-QU_CODEB', 'Quik CallII Calls - Tone B Code'),
    ('QuikCallIICalls-QU_STRIPPLDPL', 'Quik CallII Calls - Strip TPL/DPL'),
    ('Delete_DigitalCalls', 'Delete_DigitalCalls'),
    ('DigitalCalls-DU_CALLLSTID', 'Digital Calls - Call ID'),
    ('DigitalCalls-DU_ROUTETYPE', 'Digital Calls - Route Type'),
    ('DigitalCalls-DU_CALLPRCDTNEN', 'Digital Calls - Call Receive Tone'),
    ('DigitalCalls-DU_RINGTYPE', 'Digital Calls - Ring Style'),
    ('DigitalCalls-DU_TXTMSGALTTNTP', 'Digital Calls - Text Message Alert Tone'),
    ('DigitalCalls-DU_CALLTYPE', 'Digital Calls - Call Type'),
    ('DigitalCalls-DU_OVCMCALL', 'Digital Calls - DU_OVCMCALL'),
    ('Delete_CapacityPlusCalls', 'Delete_CapacityPlusCalls'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLLSTID', 'Capacity Plus Calls - Call ID'),
    ('CapacityPlusCalls-CAPPLUSUCL_ROUTETYPE', 'Capacity Plus Calls - Route Type'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLPRCDTNEN', 'Capacity Plus Calls - Call Receive Tone'),
    ('CapacityPlusCalls-CAPPLUSUCL_RINGTYPE', 'Capacity Plus Calls - Ring Style'),
    ('CapacityPlusCalls-CAPPLUSUCL_TXTMSGALTTNTP', 'Capacity Plus Calls - Text Message Alert Tone'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLTYPE', 'Capacity Plus Calls - Call Type'),
    ('Delete_PhoneCalls', 'Delete_PhoneCalls'),
    ('PhoneCalls-PHNUCLELL_CALLID', 'Phone Calls - Number'),
    ('PhoneCalls-PHNUCLELL_RINGTYPE', 'Phone Calls - Ring Type'),
)
XPR_CONTACT_NAME_LENGTH = 16  # the longest contact name CPS2 accepts
XPR_MDC_SYSTEM = 'LNL MDC 1200'  # the MDC system's name in the XPR codeplug; contacts must name it exactly


def xpr_contact_row(name, mdc):
    """One row in the CPS2 contact import, for a member or one of LNL's radios: an MDC private call to its radio ID"""
    row = dict.fromkeys((key for key, _ in XPR_CONTACT_COLUMNS), '')
    for key in ('Delete_Contact', 'Delete_FiveToneCalls', 'Delete_MDCCalls', 'MDCCalls-AU_SPTPLDPL',
                'Delete_QuikCallIICalls', 'Delete_DigitalCalls', 'Delete_CapacityPlusCalls', 'Delete_PhoneCalls'):
        row[key] = 'FALSE'
    row.update({
        'ContactName': name.strip()[:XPR_CONTACT_NAME_LENGTH],
        'MDCCalls-AU_CALLLSTID': '0x' + mdc.strip()[:4],
        'MDCCalls-AU_MDCSYS': XPR_MDC_SYSTEM,
        'MDCCalls-AU_RVRTPERS_Zone': 'None',
        'MDCCalls-AU_RVRTPERS': 'Selected',
        'MDCCalls-AU_CALLTYPE': 'Private Call',
    })
    return [row[key] for key, _ in XPR_CONTACT_COLUMNS]


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def mdc_xpr_raw(request):
    """Downloads members' radio MDCs, then LNL's own radios, for importing into Motorola CPS2 as XPR radio contacts"""
    users = _with_mdc(request.GET.get('who')).order_by('first_name', 'last_name')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="lnl_xpr_mdc.csv"'
    writer = csv.writer(response)
    writer.writerow(key for key, _ in XPR_CONTACT_COLUMNS)
    writer.writerow(label for _, label in XPR_CONTACT_COLUMNS)
    for user in users:
        writer.writerow(xpr_contact_row(user.name, user.mdc))
    for radio in _radios_with_mdc():
        writer.writerow(xpr_contact_row(radio.name, radio.mdc))
    return response


def missing_activation_categories(members, since):
    """For each member, the names of the categories activation asks for that they have no hours in since a date. Hours
    count in their own category, or their service's when they have none of their own."""
    missing = {member.pk: [] for member in members}
    for category in Category.objects.filter(required_for_activation=True):
        done = set(Hours.objects.filter(Q(category=category) | Q(category__isnull=True, service__category=category),
                                        user__in=missing, hours__gt=0, event__datetime_start__gte=since,
                                        event__kind__counts_for_activity=True)
                   .values_list('user', flat=True))
        for pk, names in missing.items():
            if pk not in done:
                names.append(category.name)
    return missing


def _with_at_least(number, rows, of):
    """The people (their pks) with at least ``number`` different ``of`` among ``rows`` of hours or attendance."""
    return set(rows.values('user').annotate(number=Count(of, distinct=True)).filter(number__gte=number)
               .values_list('user', flat=True))


def membership_changes():
    """
    The Secretary's suggestions for who changes group: the dashboard lists them and Home counts them.

    An associate is suggested for activation when, in the last 17 weeks, they have crewed at least 5 different
    events (several hour entries on one event count once) and attended at least 3 meetings, and they have a valid
    PIT 1 or any higher PIT. At least one of those events has to be in each category ticked "required for
    activation" in the admin (lighting, sound and projection). An event counts for a category when they have hours on
    it there. Associates who meet the events and meetings but not a category are listed with what is missing, and those
    with everything but PIT 1 as waiting on PIT 1.

    An Active member who isn't on Away is suggested for deactivation when, in the last 8 weeks, they have fewer than 4
    entries of hours and came to fewer than 4 General meetings. Someone in no group with any hours or meeting in those
    weeks is suggested for associate.

    Hours and attendance are counted apart: in one query each meeting would be joined to every hour.
    """
    semester_ago = timezone.now() - timedelta(weeks=17)
    term_ago = timezone.now() - timedelta(weeks=8)

    hours = Hours.objects.filter(event__kind__counts_for_activity=True)
    attended = Meeting.attendance.through.objects

    activation_candidates = get_user_model().objects.filter(
        groups__name='Associate',
        pk__in=_with_at_least(5, hours.filter(event__datetime_start__gte=semester_ago), 'event')
        & _with_at_least(3, attended.filter(meeting__datetime__gte=semester_ago), 'meeting')).order_by('pk')
    # PIT 1 or anything above it, which implies PIT 1.
    pit1 = PITLevel.objects.filter(name_short='P1').order_by('ordering').first()
    holders = set(PitInstance.objects.filter(valid=True, pit_level__ordering__gte=pit1.ordering)
                  .values_list('projectionist__user', flat=True)) if pit1 else set()
    missing = missing_activation_categories(activation_candidates, semester_ago)
    members_to_activate, members_waiting_on_pit1, members_missing_categories = [], [], []
    for member in activation_candidates:
        if missing[member.pk]:
            member.activation_missing = missing[member.pk] + ([] if member.pk in holders else ['PIT 1'])
            members_missing_categories.append(member)
        elif member.pk in holders:
            members_to_activate.append(member)
        else:
            members_waiting_on_pit1.append(member)
    members_to_deactivate = get_user_model().objects.filter(groups__name='Active').exclude(groups__name='Away') \
        .exclude(pk__in=_with_at_least(4, hours.filter(event__datetime_start__gte=term_ago), 'pk')
                 | _with_at_least(4, attended.filter(meeting__datetime__gte=term_ago,
                                                     meeting__meeting_type__name='General'), 'meeting')).order_by('pk')
    members_to_associate = get_user_model().objects.filter(
        groups=None, pk__in={*attended.filter(meeting__datetime__gte=term_ago).values_list('user', flat=True),
                             *Hours.objects.filter(event__datetime_start__gte=term_ago).values_list('user', flat=True)})
    members_on_away = get_user_model().objects.filter(groups__name='Away', away_exp__isnull=False)

    return {'members_to_activate': members_to_activate, 'members_waiting_on_pit1': members_waiting_on_pit1,
            'members_missing_categories': members_missing_categories, 'members_to_deactivate': members_to_deactivate,
            'members_to_associate': members_to_associate, 'members_on_away': members_on_away}


@login_required
@permission_required('accounts.change_membership', raise_exception=True)
def secretary_dashboard(request):
    """
    Dashboard for the secretary. Lists important member counts used in voting and suggests users to activate,
    deactivate, associate, or take off away status (``membership_changes``).

    Above them, a line naming the terms whose meeting rooms still need booking, linking to *Terms and meetings*
    (``accounts/secretary.py``).
    """
    context = membership_changes()
    num_active = get_user_model().objects.filter(groups__name='Active').count()
    context['num_active'] = num_active
    context['simple_majority'] = num_active // 2 + 1
    context['two_thirds_majority'] = math.ceil(num_active * 2 / 3)
    context['required_categories'] = Category.objects.filter(required_for_activation=True)
    context['to_book'], context['typed_in_to'] = meeting_terms.rooms_to_book()

    return render(request, 'users_secretary_dashboard.html', context)


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def shame(request):
    """
    The Hall of Shame: active members who owe crew chief reports on events that are over (``events.reports.shame``).
    """
    return render(request, 'users_shame.html', {'members': reports.shame()})


class PasswordSetView(mixins.SetFormMsgMixin, generic.FormView):
    """Set an LNLDB password, the one the login page's own form takes."""
    model = get_user_model()
    user = None
    template_name = 'form_crispy.html'
    msg = "Set an LNLDB password"

    def form_valid(self, form):
        form.save()
        if self.user == self.request.user:
            update_session_auth_hash(self.request, self.user)  # or their own new password would sign them out
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('accounts:detail', args=[self.user.pk])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The header links back to their profile, which says whose password it is.
        context.update(back_url=self.get_success_url(), back_label=self.user)
        form = context['form']
        form.helper = FormHelper(form)
        form.helper.layout.fields.append(form_footer("Set password"))
        return context

    def get_form_class(self):
        if self.request.user.is_superuser:
            return SetPasswordForm
        if self.request.user != self.user:
            raise PermissionDenied
        # A blank password is none at all, though Django calls it usable.
        return PasswordChangeForm if self.user.password and self.user.has_usable_password() else SetPasswordForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.user
        return kwargs

    def dispatch(self, request, pk, *args, **kwargs):
        self.user = get_object_or_404(get_user_model(), pk=int(pk))
        return super().dispatch(request, pk, *args, **kwargs)


@login_required
def user_preferences(request):
    """ How LNLDB reaches this person (only they see it). Saving stays on the page. """
    prefs, created = UserPreferences.objects.get_or_create(user=request.user)
    form = forms.UserPreferencesForm(request.POST or None, instance=prefs)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Preferences saved.')
        return HttpResponseRedirect(reverse('accounts:preferences'))
    groups = request.user.group_str
    context = {
        'form': form,
        # Crew chief requests go to every member through a mailing list: only someone not active can leave it.
        'cc_needed_optional': 'Inactive' in groups or 'Unclassified' in groups,
    }
    return render(request, 'preferences.html', context)


@login_required
@permission_required('accounts.change_membership', raise_exception=True)
def officer_photos(request, pk=None):
    """Update officer headshot (displayed on the main LNL website about page)"""
    officer = get_object_or_404(get_user_model(), pk=request.user.pk if pk is None else pk)
    if not challenges.is_officer(officer):
        messages.error(request, 'This feature is not available for this user.')
        return HttpResponseRedirect(reverse("home"))

    profile = reverse("accounts:detail", args=[officer.pk])
    img = ProfilePhoto.objects.filter(officer=officer).first()
    form = forms.OfficerPhotoForm(request.POST or None, request.FILES or None, instance=img)
    if request.method == "POST":
        if request.POST.get('save') == "Remove":
            if img is not None:
                img.delete()
                messages.success(request, "Profile photo removed.", extra_tags='success')
            return HttpResponseRedirect(profile)
        if form.is_valid():
            form.instance.officer = officer
            photo = form.save()
            officer_info = Officer.objects.filter(user=officer).first()
            if officer_info:
                officer_info.img = photo
                officer_info.save()
            messages.success(request, "Profile photo saved.", extra_tags='success')
            return HttpResponseRedirect(profile)
    # The header links back to their profile, which says whose photo it is.
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "Update officer photo", 'officer': officer, 'back_url': profile, 'back_label': officer})
