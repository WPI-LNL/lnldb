"""People: profiles, the member lists, adding and editing people, radio (MDC) lists, radios (LNL's own and members') and
the repeater guidelines, the Secretary's *Membership* page, Preferences, officer photos, passwords and login. The
Secretary's *Terms and meetings* is ``secretary.py``, and the new member wizard ``onboarding.py``."""
import csv
import logging
import math

from crispy_forms.helper import FormHelper
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.views import LoginView, PasswordResetView as DjangoPasswordResetView
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Count, Sum
from django.forms import modelformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils.formats import date_format
from django.views import generic
from django_saml2_auth.views import signin as saml_login

from data.backends import WAIT, count_try, too_many_tries
from data.forms import DangerSubmit, DeclineSubmit, form_footer
from data.models import ClubDetails
from data.search import text_matches
from data.templatetags.lnldb_tags import form_sections, what_to_fix
from emails import letters
from events import office_hours, reports
from events.crew import chiefs_of
from events.models import Category, Event2019, HAS_PROJECTION
from events.states import State
from events.visibility import visible_to
from meetings import terms as meeting_terms
from helpers import mixins, challenges
from helpers.challenges import Role
from helpers.moves import VERBS, narrow_log
from helpers.util import own_page
from projection.models import Projectionist
from slack.api import find_user, lookup_user, check_presence, user_add, user_kick

from . import forms, radios as radio_moves
from .forms import RadioFormSet
from .mdc import (MDC_WHO, XPR_CONTACT_COLUMNS, not_agreed, people_with_mdc, radios_with_mdc, revoked, shared_mdcs,
                  waiting_for_mdc, xpr_contact_row)
from .membership import membership_changes
from .perms import may_open_profile
from .models import Officer, ProfilePhoto, Radio, RadioChange, RadioMove, UserPreferences

logger = logging.getLogger(__name__)


class UserAddView(mixins.SetFormMsgMixin, mixins.HasPermMixin, mixins.ConditionalFormMixin, generic.CreateView):
    """Add a new user by hand. Rarely needed: someone's first WPI login makes their account."""
    form_class = forms.UserAddForm
    model = get_user_model()
    perms = 'accounts.add_user'
    template_name = 'form_crispy.html'
    msg = "Add user"

    def get_success_url(self):
        return reverse('accounts:detail', args=(self.object.id,))


class UserUpdateView(mixins.HasPermOrTestMixin, mixins.ConditionalFormMixin, generic.UpdateView):
    """Update user profile. Open to the person themselves and to whoever may change any part of it
    (``forms.UserEditForm``)."""
    slug_field = "username"
    slug_url_kwarg = "username"
    model = get_user_model()
    queryset = get_user_model().objects.prefetch_related('groups')  # the form and its rules read them several times
    form_class = forms.UserEditForm
    template_name = "form_crispy.html"
    perms = 'accounts.change_user'

    def get_object(self, queryset=None):
        """The person, read once: who may change them is asked before the form is made."""
        if getattr(self, 'object', None) is None:
            self.object = super().get_object(queryset)
            self.saved_name = str(self.object)  # a form that comes back has put what was typed on the person
        return self.object

    def user_passes_test(self, request, *args, **kwargs):
        person = self.get_object()
        return request.user == person or any(request.user.has_perm(perm, person)
                                             for perm in ('accounts.edit_mdc', 'accounts.change_membership'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(what_to_fix(form_sections(context['form'])), msg="Edit profile", back_label=self.saved_name)
        return context

    def get_form(self, form_class=None):
        return super().get_form(form_class).sent_by(self.request)

    def form_valid(self, form):
        if form.held_back():
            self.object = self.queryset.get(pk=self.object.pk)  # as saved, without what was typed
            again = self.form_class(request_user=self.request.user, instance=self.object)
            return self.render_to_response(self.get_context_data(form=again, changed_since=again.put_back(form)),
                                           status=409)
        if 'groups' in form.changed_data and 'groups' in form.cleaned_data:
            old, new = form.initial['groups'], form.cleaned_data['groups']
            if not old and self.object.is_active:
                if challenges.any_has_role(new, Role.ASSOCIATE):
                    self.send_welcome()
                elif challenges.missing_roles(Role.ASSOCIATE):
                    messages.warning(self.request, "No group is set as Associate, so no welcome email was sent.")
            if challenges.missing_roles(Role.OFFICER):  # nobody would look like an officer
                messages.warning(self.request, "No group is set as Officer, so officer titles, staff status and exec's "
                                               "Slack channel were left as they are.")
            else:
                self.follow_officers(old, new)
            # Not done: putting new active members in the active Slack channel (and taking others out) waits for the Slack
            # integration, a long-term project (docs/plans/deploy.md).

        messages.success(self.request, "Profile saved.", extra_tags='success')
        answer = super().form_valid(form)
        title = form.cleaned_data.get('title')
        if title and 'title' in form.changed_data and not challenges.any_has_role(self.object.groups.all(), Role.OFFICER):
            messages.warning(self.request, "%s is %s but isn't in the Officer group, so has no officer permissions. "
                                           "Tick Officer on their profile if they should." % (self.object, title))
        return answer

    def send_welcome(self):
        """Email someone who was unaffiliated and is now an associate member: the Secretary's words
        (``emails/letters.py``), with the term's meetings as the Secretary set them."""
        if not self.object.email:
            messages.warning(self.request, "%s has no email, so no welcome email was sent." % self.object)
            return
        email = letters.email('welcome', letters.welcome_values(self.object, meeting_terms.public_meetings()),
                              [self.object.email], bcc=[ClubDetails.load().secretary_email],
                              reply_to=[ClubDetails.load().secretary_email])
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
        was, stays = challenges.any_has_role(old, Role.OFFICER), challenges.any_has_role(new, Role.OFFICER)
        if not stays:
            position = Officer.objects.filter(user=self.object).first()
            if position:
                position.vacate()
            if was and self.object.is_staff and not self.object.is_superuser:
                self.object.is_staff = False
                messages.info(self.request, "%s can no longer open the admin. Tick Staff status there if they still "
                                            "need it." % self.object)
            slack_user = lookup_user(self.object.email)
            if slack_user and was:
                user_kick(settings.SLACK_TARGET_EXEC, slack_user)
        elif not was:
            slack_user = self.object.is_active and lookup_user(self.object.email)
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
        return may_open_profile(request.user, self.get_object())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['u'] = u = self.object
        hours = u.hours.filter(hours__isnull=False).select_related('event', 'service__category', 'category')
        chiefed = chiefs_of(u).select_related('event__group__program', 'from_group').order_by('-event__datetime_start')
        chiefed_2012 = u.crewchiefx.all()
        # The totals count everything, but only someone's own page names the events hidden from whoever is looking
        context['hour_total'] = u.hours.filter(hours__isnull=False).aggregate(
            hours=Sum('hours'), events=Count('event', distinct=True))
        if u.is_lnl:  # only a member's page has Stats, where these two are shown
            context['chiefed_count'] = chiefed.values('event').distinct().count() + chiefed_2012.count()
            context['filmsccd'] = Event2019.objects.filter(
                HAS_PROJECTION, pk__in=chiefs_of(u).values('event'), kind__counts_in_stats=True).count()
        if self.request.user != u:
            hours = visible_to(self.request.user, hours, path='event__')
            chiefed = visible_to(self.request.user, chiefed, path='event__')
            chiefed_2012 = visible_to(self.request.user, chiefed_2012)
        # Someone who led two departments has two rows on the event. An event whose report is the group's says so, as
        # the Hall of Shame counts that group once.
        led = {}
        for chief in chiefed:
            event = led.setdefault(chief.event.pk, chief.event)
            if reports.writes_for_group(chief):
                event.group_chief = True
        context.update(hours=hours, chiefed=list(led.values()) + list(chiefed_2012.order_by('-datetime_start')))
        context['meetings'] = list(u.meeting_set.select_related('meeting_type').order_by('-datetime')
                                   .defer('agenda', 'minutes', 'minutes_private'))
        context['trainings'] = u.trainings.select_related(
            'person', 'revoked_by', 'training__training_type', 'training__trainer').order_by(
            'training__training_type__name', '-training__date')
        context['tells_why'] = any(trainee.tells_why(self.request.user) for trainee in context['trainings'])
        # Their highest valid PIT, as the projectionist lists show it (#724).
        if self.request.user.has_perm('projection.view_pits'):
            context['projectionist'] = Projectionist.objects.filter(user=u).prefetch_related(
                'pitinstances__pit_level').first()

        # Whose pages whoever is looking can open as one of their people, as on the event list
        context['own_clients'] = set(self.request.user.all_orgs.values_list('pk', flat=True))
        context['pending_reports'] = reports.missing(person=u, event__state=State.HAPPENED)
        context['active'] = u.is_active
        # Office hours are shown for people on exec (office_hours.showing), so nobody else's are looked for
        context['office_hours'] = [(hour.get_day, hour.hour_start, hour.hour_end) for hour in
                                   office_hours.showing().filter(officer=u).order_by('day', 'hour_start')
                                   ] if hasattr(u, 'exec_position') else []
        return context


class BaseUserList(mixins.HasPermMixin, generic.ListView):
    """One list of people: everyone with ``role``, or in a ``queryset`` of the list's own."""
    model = get_user_model()
    context_object_name = 'users'
    template_name = 'users.html'
    perms = ['accounts.view_member']
    name = "User List"
    role = None
    positions = False
    #: Whether the list is a record that keeps deactivated accounts, marked in a column of their own. The others say
    #: who is in the club now, and leave them out.
    accounts_disabled_column = False
    #: Whether the list offers "Still a student", which leaves out those whose class year has passed.
    student_filter = False
    #: How many people to a page, for a list too long for one. Its find box (``?q=``) then looks through every page.
    paginate_by = None
    FIND_IN = ('first_name', 'last_name', 'nickname', 'username', 'email', 'class_year')

    def students_only(self):
        return self.student_filter and self.request.GET.get('student') == '1'

    def get_queryset(self):
        # By surname, the way people look each other up. Only what the page shows, since a list can hold thousands.
        people = super().get_queryset().order_by('last_name', 'first_name', 'username')
        if self.role:
            people = people.filter(challenges.with_role(self.role))
        if not self.accounts_disabled_column:
            people = people.filter(challenges.still_here())
        if self.students_only():
            from data.search import People
            people = people.filter(People.still_students())
        if self.paginate_by:
            people = text_matches(people, self.request.GET.get('q', '').split(), self.FIND_IN)
        shown = ['first_name', 'last_name', 'nickname', 'username', 'email', 'class_year', 'is_active']
        return people.select_related('exec_position').only(*shown, 'exec_position') if self.positions \
            else people.only(*shown)

    def paginate_queryset(self, queryset, page_size):
        """As every paged list on the site: a page past the last is the last, not an error."""
        page = self.get_paginator(queryset, page_size).get_page(self.request.GET.get('page'))
        return page.paginator, page, page.object_list, page.has_other_pages()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['h2'] = self.name
        context['missing_roles'] = challenges.missing_roles(self.role) if self.role else []
        context['accounts_disabled_column'] = self.accounts_disabled_column
        context['positions_column'] = self.positions
        context['student_filter'], context['students_only'] = self.student_filter, self.students_only()
        return context


class OfficerList(BaseUserList):
    """Lists LNL officers"""
    role = Role.OFFICER
    name = "Officers"
    positions = True


class ActiveList(BaseUserList):
    """Lists active LNL members"""
    role = Role.ACTIVE
    name = "Active members"


class AwayList(BaseUserList):
    """Lists LNL members on away status"""
    role = Role.AWAY
    name = "Away"


class AssociateList(BaseUserList):
    """Lists associate LNL members"""
    role = Role.ASSOCIATE
    name = "Associate members"
    student_filter = True


class AlumniList(BaseUserList):
    """Lists LNL alumni"""
    role = Role.ALUMNI
    name = "Alumni"
    accounts_disabled_column = True


class InactiveList(BaseUserList):
    """Lists inactive LNL members"""
    role = Role.INACTIVE
    name = "Inactive members"
    accounts_disabled_column = True


class AllMembersList(BaseUserList):
    """Lists everyone in any group"""
    queryset = get_user_model().objects.filter(groups__isnull=False).distinct()
    name = "All members"
    accounts_disabled_column = True
    paginate_by = 100


class LimboList(BaseUserList):
    """Lists unassociated users"""
    perms = ['accounts.view_user']
    queryset = get_user_model().objects.filter(groups__isnull=True)
    name = "Unaffiliated"
    accounts_disabled_column = True
    paginate_by = 100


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
        'users': people_with_mdc(who).order_by('last_name', 'first_name', 'mdc'),
        'who': who if who in MDC_WHO else '',
        'radios': Radio.objects.lnl(),
        'shared': shared_mdcs(),
        'waiting_for_mdc': waiting_for_mdc().order_by('first_name', 'last_name'),
        'not_agreed': not_agreed().order_by('first_name', 'last_name'),
        'revoked': revoked().order_by('first_name', 'last_name'),
        'h2': "Radio IDs"})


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
    log, narrowed = narrow_log(log, request, 'radio')
    return render(request, 'users_radio_checkout.html', {
        'rows': rows, 'log': log, 'narrowed': narrowed, 'revoked': radio_moves.refused(request.user)})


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
                                                    'ASKED': Radio.ASKED,
                                                    'revoked': radio_moves.refused(request.user)})


@login_required
def radio_add(request):
    """A member adding their own radio, for the Repeater Manager to approve."""
    _member_only(request)
    if radio_moves.refused(request.user):
        messages.error(request, radio_moves.REVOKED)
        return HttpResponseRedirect(reverse('accounts:radio-mine'))
    form = forms.MemberRadioForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if not request.user.repeater_ok:
            radio_moves.record_agreement(request.user, request.user.AGREED)
        radio = radio_moves.add(form.save(commit=False), request.user, form.cleaned_data['note'])
        messages.success(request, "%s added. The Repeater Manager will approve it." % radio)
        return HttpResponseRedirect(reverse('accounts:radio-mine'))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Add radio",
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
        form = forms.RadioNoteForm(request.POST or None, button='Retire radio', kind=DangerSubmit)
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
        'intro': "The Repeater Manager approves a transfer, since the radio is reprogrammed with the new owner's MDC."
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
    """Approve or decline a member's radio, or a transfer of one, with a note the owner is sent."""
    radio = get_object_or_404(Radio.objects.members(), pk=pk)
    back = reverse('accounts:radio-requests')
    approve = decision == 'approve'
    form = forms.RadioNoteForm(request.POST or None) if approve else forms.RadioNoteForm(
        request.POST or None, button='Decline', kind=DeclineSubmit)
    if request.method == 'POST' and form.is_valid():
        try:
            radio_moves.decide(radio, request.user, approve, form.cleaned_data['note'])
            messages.success(request, "%s %s." % (radio, 'approved' if approve else 'declined'))
        except ValueError as error:
            messages.error(request, str(error))
        return HttpResponseRedirect(back)
    what = ("the transfer of %s from %s to %s" % (radio, radio.owner, radio.transfer_to)) if radio.transfer_to_id \
        else "%s's %s" % (radio.owner, radio)
    return render(request, 'form_crispy.html', {
        'form': form, 'msg': "%s %s" % ('Approve' if approve else 'Decline', what), 'back_url': back,
        'back_label': "Radio requests",
        'sub': "Serial %s%s" % (
            radio.serial or 'not given', ' · needs help programming' if radio.needs_help else ''),
        'intro': "The owner is sent your note."})


@login_required
def repeater_agreement(request):
    """Agreeing to the LNL Repeater Guidelines, or not now, for anyone in LNL who skipped it at onboarding or joined
    before it was asked (docs/plans/radios.md, R12)."""
    _member_only(request)
    user = request.user
    if radio_moves.refused(user):
        messages.error(request, radio_moves.REVOKED)
        return HttpResponseRedirect(reverse('home'))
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
    if kind == RadioMove.OUT and radio_moves.refused(request.user):
        messages.error(request, radio_moves.REVOKED)
        return HttpResponseRedirect(back)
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
        'form': form, 'msg': "%s %s" % (VERBS[kind], radio), 'back_url': back, 'back_label': "Radio checkout",
        'sub': "With %s" % radio.holder if radio.holder_id else "In the charger"})


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def mdc_raw(request):
    """Downloads the XTS/APX call list: members' radio MDCs, then LNL's own radios"""
    context = {'users': [*people_with_mdc(request.GET.get('who')).order_by('last_name'), *radios_with_mdc()]}

    response = render(request, 'users_mdc_raw.csv', context)
    response['Content-Disposition'] = 'attachment; filename="lnl_mdc.csv"'
    response['Content-Type'] = 'text/csv'
    return response


@login_required
@permission_required('accounts.view_member', raise_exception=True)
def mdc_xpr_raw(request):
    """Downloads members' radio MDCs, then LNL's own radios, for importing into Motorola CPS2 as XPR radio contacts"""
    users = people_with_mdc(request.GET.get('who')).order_by('first_name', 'last_name')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="lnl_xpr_mdc.csv"'
    writer = csv.writer(response)
    writer.writerow(key for key, _ in XPR_CONTACT_COLUMNS)
    writer.writerow(label for _, label in XPR_CONTACT_COLUMNS)
    for user in users:
        writer.writerow(xpr_contact_row(user.name, user.mdc))
    for radio in radios_with_mdc():
        writer.writerow(xpr_contact_row(radio.name, radio.mdc))
    return response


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
    num_active = get_user_model().objects.filter(challenges.still_here(), challenges.with_role(Role.ACTIVE)).count()
    context['missing_roles'] = challenges.missing_roles(Role.ACTIVE, Role.ASSOCIATE, Role.AWAY)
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


class PasswordSetView(mixins.LoginRequiredMixin, mixins.SetFormMsgMixin, generic.FormView):
    """Set an LNLDB password, the one the login page's own form takes."""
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
        if not self.request.user.may_set_password(self.user):
            raise PermissionDenied
        if self.request.user.is_superuser:
            return SetPasswordForm
        # A blank password is none at all, though Django calls it usable.
        return PasswordChangeForm if self.user.password and self.user.has_usable_password() else SetPasswordForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.user
        return kwargs

    def dispatch(self, request, pk, *args, **kwargs):
        # Nothing about an account is said to someone who hasn't signed in; the mixin sends them to sign in.
        if request.user.is_authenticated:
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
    context = {
        'form': form,
        # Crew chief requests go to every member through a mailing list: only someone not active can leave it.
        'cc_needed_optional': not challenges.has_role(request.user, Role.OFFICER, Role.ACTIVE, Role.ASSOCIATE, Role.AWAY),
    }
    return render(request, 'preferences.html', context)


@login_required
def slack_line(request, pk=None, username=None):
    """The Slack row of someone's profile, fetched once the page is shown (``static/js/profile-slack.js``), since it
    asks Slack twice and Slack may be slow. Empty when they aren't on Slack or Slack didn't answer."""
    person = get_object_or_404(get_user_model(), **({'pk': pk} if pk else {'username': username}))
    if not (request.user.has_perm('accounts.view_user') or may_open_profile(request.user, person)):
        raise PermissionDenied
    slack_user = find_user(person.email) if person.email else None
    if not slack_user:
        return HttpResponse('')
    return render(request, 'partials/_profile_slack.html', {
        'slack_id': slack_user['id'], 'slack_username': slack_user['name'],
        'slack_active': check_presence(slack_user['id'])})


@login_required
@permission_required('accounts.change_membership', raise_exception=True)
def officer_photos(request, pk=None):
    """Change an officer's headshot (displayed on the main LNL website about page)"""
    officer = get_object_or_404(get_user_model(), pk=request.user.pk if pk is None else pk)
    if not challenges.is_officer(officer):
        messages.error(request, 'Only officers have an officer photo.')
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
        'form': form, 'msg': "Change officer photo", 'officer': officer, 'back_url': profile, 'back_label': officer})
