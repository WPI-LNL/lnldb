"""Training pages: sessions, recording and editing them, one person's record, revoke and restore, and the CPD
authorization list. ``docs/reference/members.rst`` says who can do what."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.http import require_GET, require_POST

from accounts.perms import open_profiles
from helpers.challenges import still_here
from helpers.util import own_page

from .forms import AddPeopleForm, ReasonForm, TraineeForm, TrainingEditForm, TrainingForm
from .models import TrainingType, Training, Trainee, current_standing

#: Part of the name of the groups the CPD authorization page lists as callers, beside the officers. Whoever is in a
#: group whose name holds the first is called a Facilities Liaison there.
FACILITIES_LIAISON = "Facilities Liaison"
AUTHORIZED_CALLER = "Authorized Caller"


@login_required
@permission_required('members.view_training', raise_exception=True)
@require_GET
def training_list(request):
    """ Who holds which training: one row per person, one column per type, showing the record that counts.

    ``?who=active`` (the default) lists active members only; ``?who=all`` everyone with a training on record. The
    switch above the table shows how many each choice lists.
    """
    everyone = request.GET.get('who') == 'all'
    trained = get_user_model().objects.filter(trainings__isnull=False).distinct()
    active = trained.filter(still_here(), groups__name="Active")
    users = list(trained if everyone else active)
    training_types = list(TrainingType.objects.all())
    standing = current_standing(
        Trainee.objects.filter(person__in=users).select_related('training__training_type'))
    rows = [(user, [standing.get((user.pk, t.pk)) for t in training_types]) for user in users]
    return render(request, 'traininglist.html', {
        'training_types': training_types, 'training_data': rows, 'everyone': everyone,
        'opens': open_profiles(request.user, users),
        'active_count': len(users) if not everyone else active.count(),
        'everyone_count': len(users) if everyone else trained.count()})


@require_GET
def training_list_all(request):
    """ The old address of the everyone list """
    return HttpResponseRedirect(reverse('members:training:list') + '?who=all')


def _next_or(request, default):
    """ Where to go after an action: the page it was started from (``next``, if on this site), else ``default`` """
    return own_page(request, request.POST.get('next') or request.GET.get('next'), default)


def _session_url(training):
    """The session's page."""
    return reverse('members:training:session', args=(training.pk,))


def _back_label(back, trainee):
    """What the way back is called: the session, or else the person, whose profile has the same buttons."""
    return trainee.training if back == _session_url(trainee.training) else trainee.person


def _sent(request):
    """What a form was sent, or None when its page is only being opened. A form sent with nothing in it is still
    checked, so it comes back saying what is missing."""
    return request.POST if request.method == 'POST' else None


@login_required
@permission_required('members.add_training', raise_exception=True)
def enter_training(request):
    """ Record a session and the people trained in it; each person gets the session's expiry """
    form = TrainingForm(_sent(request))
    if form.is_valid():
        training = Training.objects.create(
            training_type=form.cleaned_data['training_type'],
            date=form.cleaned_data['date'],
            trainer=form.cleaned_data['trainer'],
            expiration_date=form.cleaned_data['expiration_date'],
            notes=form.cleaned_data['notes'],
            recorded_by=request.user
        )
        for person in get_user_model().objects.filter(pk__in=form.cleaned_data['trainees']):
            Trainee.objects.create(training=training, person=person,
                                   expiration_date=training.expiration_date)
        messages.success(request, 'Training recorded.')
        return HttpResponseRedirect(_session_url(training))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Record a training",
                                                'back_url': reverse('members:training:sessions'),
                                                'back_label': "Training sessions"})


@login_required
@permission_required('members.view_training', raise_exception=True)
@require_GET
def session_list(request):
    """ Every training session, newest first, in pages. ``?q=`` keeps those with every word in what their row shows. """
    # A query with an aggregate ignores Meta.ordering, so the order is given again here
    sessions = Training.objects.select_related('training_type', 'trainer').annotate(
        people=Count('trainees')).order_by('-date', '-recorded_on', '-pk')
    words = request.GET.get('q', '').lower().split()
    if words:  # against the dates as they are written, which the database can't do
        def text(session):
            days = (date_format(day) for day in (session.date, session.expiration_date) if day)
            return ' '.join((str(session.training_type), str(session.trainer or ''), *days)).lower()
        sessions = [session for session in sessions if all(word in text(session) for word in words)]
    return render(request, 'training_sessions.html', {
        'sessions': Paginator(sessions, 50).get_page(request.GET.get('page'))})


@login_required
@permission_required('members.view_training', raise_exception=True)
@require_GET
def session_detail(request, pk):
    """ One session: its details and everyone trained in it, with where each person stands """
    training = get_object_or_404(Training.objects.select_related('training_type', 'trainer', 'recorded_by'), pk=pk)
    trainees = training.trainees.select_related('person', 'revoked_by').order_by('person__last_name',
                                                                                 'person__first_name')
    people = [trainee.person for trainee in trainees] + [training.trainer]
    return render(request, 'training_session.html', {'training': training, 'trainees': trainees,
                                                     'tells_why': [trainee for trainee in trainees
                                                                   if trainee.tells_why(request.user)],
                                                     'opens': open_profiles(request.user, people),
                                                     'today': timezone.localdate()})


@login_required
@permission_required('members.change_training', raise_exception=True)
def session_edit(request, pk):
    """ Change a session's details """
    training = get_object_or_404(Training, pk=pk)
    form = TrainingEditForm(_sent(request), instance=training).sent_by(request)
    changed_since = None
    if form.is_valid() and form.held_back():
        training = Training.objects.get(pk=pk)  # as saved, without what was typed
        sent, form = form, TrainingEditForm(instance=training)
        changed_since = form.put_back(sent)
    elif form.is_valid():
        form.save()
        messages.success(request, 'Session saved.')
        return HttpResponseRedirect(_session_url(training))
    return render(request, 'form_crispy.html', {'form': form, 'msg': 'Edit {}'.format(training),
                                                'back_url': _session_url(training), 'back_label': training,
                                                'changed_since': changed_since}, status=409 if changed_since else 200)


@login_required
@permission_required('members.change_training', raise_exception=True)
def session_add_people(request, pk):
    """ Add people to a session that was already recorded """
    training = get_object_or_404(Training, pk=pk)
    form = AddPeopleForm(_sent(request), training=training)
    if form.is_valid():
        for person in form.cleaned_data['people']:
            Trainee.objects.create(training=training, person=person,
                                   expiration_date=form.cleaned_data['expiration_date'])
        messages.success(request, 'People added.')
        return HttpResponseRedirect(_session_url(training))
    return render(request, 'form_crispy.html', {'form': form, 'msg': 'Add people to {}'.format(training),
                                                'back_url': _session_url(training), 'back_label': training})


@login_required
@permission_required('members.delete_training', raise_exception=True)
def session_delete(request, pk):
    """ Delete a session recorded by mistake, with everyone's record in it (asks first) """
    training = get_object_or_404(Training, pk=pk)
    if request.method == 'POST':
        training.delete()
        messages.success(request, 'Session deleted.')
        return HttpResponseRedirect(reverse('members:training:sessions'))
    return render(request, 'training_session_delete.html', {'training': training,
                                                            'count': training.trainees.count()})


@login_required
def trainee_edit(request, pk):
    """ One person's expiry (``change_trainee``) and notes (``edit_trainee_notes``) """
    trainee = get_object_or_404(Trainee.objects.select_related('training', 'person'), pk=pk)
    can_edit_expiry = request.user.has_perm('members.change_trainee')
    can_edit_notes = request.user.has_perm('members.edit_trainee_notes')
    if not (can_edit_expiry or can_edit_notes):
        raise PermissionDenied
    back = _next_or(request, _session_url(trainee.training))
    form = TraineeForm(_sent(request), instance=trainee, can_edit_expiry=can_edit_expiry,
                       can_edit_notes=can_edit_notes).sent_by(request)
    changed_since = None
    if form.is_valid() and form.held_back():
        trainee = Trainee.objects.select_related('training', 'person').get(pk=pk)  # as saved, without what was typed
        sent, form = form, TraineeForm(instance=trainee, can_edit_expiry=can_edit_expiry, can_edit_notes=can_edit_notes)
        changed_since = form.put_back(sent)
    elif form.is_valid():
        form.save()
        messages.success(request, 'Saved.')
        return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {'form': form, 'back_url': back,
                                                'back_label': _back_label(back, trainee),
                                                'msg': '{}: {}'.format(trainee.person, trainee.training),
                                                'changed_since': changed_since}, status=409 if changed_since else 200)


@login_required
@permission_required('members.change_trainee', raise_exception=True)
@require_POST
def trainee_expire(request, pk):
    """ End one person's training now (expiry set to yesterday), leaving the rest of the session alone """
    trainee = get_object_or_404(Trainee, pk=pk)
    if trainee.is_expired():
        messages.error(request, 'That training has already expired.')
    else:
        trainee.expire_now()
        messages.success(request, '{}\'s {} has expired.'.format(trainee.person, trainee.training.training_type))
    return HttpResponseRedirect(_next_or(request, _session_url(trainee.training)))


@login_required
@permission_required('members.change_training', raise_exception=True)
@require_POST
def trainee_remove(request, pk):
    """ Take a person out of a session they were recorded in by mistake """
    trainee = get_object_or_404(Trainee, pk=pk)
    training = trainee.training
    trainee.delete()
    messages.success(request, '{} removed from this session.'.format(trainee.person))
    return HttpResponseRedirect(_session_url(training))


@login_required
@permission_required('members.revoke_training', raise_exception=True)
def revoke_training(request, pk):
    """ Revoke one person's training, with a reason """
    trainee = get_object_or_404(Trainee.objects.select_related('training', 'person'), pk=pk)
    back = _next_or(request, _session_url(trainee.training))
    if trainee.revoked:
        messages.error(request, 'Cannot revoke a training that is already revoked.')
        return HttpResponseRedirect(back)
    if not trainee.is_valid():
        messages.error(request, 'Cannot revoke a training that is not currently valid.')
        return HttpResponseRedirect(back)
    form = ReasonForm(_sent(request), submit='Revoke',
                      help_text='Kept on their record. The training can be restored later.')
    if form.is_valid():
        trainee.revoke(request.user, form.cleaned_data['reason'])
        messages.success(request, 'Training revoked.')
        return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {'form': form, 'back_url': back,
                                                'back_label': _back_label(back, trainee),
                                                'msg': 'Revoke {}\'s {}'.format(trainee.person, trainee.training)})


@login_required
@permission_required('members.revoke_training', raise_exception=True)
def restore_training(request, pk):
    """ Undo a revocation, with a reason. The revocation and the restore are written into the person's notes. """
    trainee = get_object_or_404(Trainee.objects.select_related('training', 'person', 'revoked_by'), pk=pk)
    back = _next_or(request, _session_url(trainee.training))
    if not trainee.revoked:
        messages.error(request, 'That training is not revoked.')
        return HttpResponseRedirect(back)
    form = ReasonForm(_sent(request), submit='Restore',
                      help_text='The revocation and this reason are added to the notes.')
    if form.is_valid():
        trainee.restore(request.user, form.cleaned_data['reason'])
        messages.success(request, 'Training restored.')
        return HttpResponseRedirect(back)
    return render(request, 'form_crispy.html', {'form': form, 'back_url': back,
                                                'back_label': _back_label(back, trainee),
                                                'msg': 'Restore {}\'s {}'.format(trainee.person, trainee.training)})


@login_required
@require_GET
def authorization(request):
    """
    Authorized callers, and everyone with a valid training of a type that authorizes above-stage access.

    Open to any signed-in account on purpose: it is the list Campus Police and campus administrators are given, and
    they sign in with their own WPI accounts, which hold no LNL permissions. The menu lists it under Training
    (data/navigation.py).
    """
    standing = current_standing(
        Trainee.objects.filter(still_here('person__'), training__training_type__authorizes_above_stage=True)
        .select_related('training', 'person__exec_position'))
    # One row per person: if several types authorize, the first valid one found is shown
    authorized = {}
    for trainee in standing.values():
        if trainee.is_valid():
            authorized.setdefault(trainee.person_id, trainee)
    active = get_user_model().objects.filter(still_here())
    return render(request, 'traininglist_authorization.html', {
        'batten_users': sorted(authorized.values(),
                               key=lambda t: (t.person.last_name.lower(), t.person.first_name.lower())),
        'callers': active.filter(Q(groups__name="Officer") | Q(groups__name__contains=FACILITIES_LIAISON)
                                 | Q(groups__name__contains=AUTHORIZED_CALLER))
        .select_related('exec_position').distinct(),
        'fl': active.filter(groups__name__contains=FACILITIES_LIAISON).distinct()})
