from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.db.models import Q

from .forms import TrainingForm, TraineeNotesForm
from .models import TrainingType, Training, Trainee, current_standing


def _training_table(users):
    """ Rows of (person, [the record that counts for each training type, or None]) for the training lists """
    training_types = list(TrainingType.objects.all())
    users = list(users)
    standing = current_standing(
        Trainee.objects.filter(person__in=users).select_related('training'))
    rows = [(user, [standing.get((user.pk, t.pk)) for t in training_types]) for user in users]
    return {'training_types': training_types, 'training_data': rows}


@login_required
@permission_required('members.view_training', raise_exception=True)
@require_GET
def training_list_all(request):
    """ Everyone with a training on record, and where they stand on each type """
    users = get_user_model().objects.filter(trainings__isnull=False).distinct()
    return render(request, 'traininglist_all.html', _training_table(users))


@login_required
@permission_required('members.view_training', raise_exception=True)
@require_GET
def training_list_active_only(request):
    """ Active members with a training on record, and where they stand on each type """
    users = get_user_model().objects.filter(trainings__isnull=False, groups__name="Active").distinct()
    return render(request, 'traininglist_activeonly.html', _training_table(users))

@login_required
@permission_required('members.add_training', raise_exception=True)
def enter_training(request):
    """ Update training records """
    if request.method == 'POST':
        form = TrainingForm(request.POST)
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
            return HttpResponseRedirect(reverse('members:training:list'))
    else:
        form = TrainingForm()
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Record a training"})


@login_required
@permission_required('members.edit_trainee_notes', raise_exception=True)
def trainee_notes(request, pk):
    """ Update trainee records for a particular individual (must not be expired) """
    trainee = get_object_or_404(Trainee, pk=pk)
    if trainee.is_expired():
        messages.add_message(request, messages.ERROR, 'Cannot add notes to an expired training.')
        return HttpResponseRedirect(reverse('accounts:detail', args=(trainee.person.pk,)))

    if request.method == 'POST':
        form = TraineeNotesForm(request.POST, instance=trainee)
        if form.is_valid():
            form.save()
            return HttpResponseRedirect(reverse('accounts:detail', args=(trainee.person.pk,)))
    else:
        form = TraineeNotesForm(instance=trainee)
    return render(request, 'form_crispy.html', {'form': form, 'msg':"Edit training notes"})


@login_required
@permission_required('members.revoke_training', raise_exception=True)
@require_POST
def revoke_training(request, pk):
    """ Revoke training for a particular user """
    trainee = get_object_or_404(Trainee, pk=pk)
    if trainee.revoked:
        messages.add_message(request, messages.ERROR, 'Cannot revoke a training that is already revoked.')
        return HttpResponseRedirect(reverse('accounts:detail', args=(trainee.person.pk,)))
    if not trainee.is_valid():
        messages.add_message(request, messages.ERROR, 'Cannot revoke a training that is not currently valid.')
        return HttpResponseRedirect(reverse('accounts:detail', args=(trainee.person.pk,)))
    trainee.revoked = True
    trainee.revoked_by = request.user
    trainee.revoked_on = timezone.now()
    trainee.save()
    return HttpResponseRedirect(reverse('accounts:detail', args=(trainee.person.pk,)))

@login_required
#@permission_required('members.view_authorization', raise_exception=True)
@require_GET
def authorization(request):
    """ Authorized callers, and everyone with a valid training of a type that authorizes above-stage access """
    context = {}
    standing = current_standing(
        Trainee.objects.filter(training__training_type__authorizes_above_stage=True)
        .select_related('training', 'person'))
    # One row per person: if several types authorize, the first valid one found is shown
    authorized = {}
    for trainee in standing.values():
        if trainee.is_valid():
            authorized.setdefault(trainee.person_id, trainee)
    context['batten_users'] = sorted(authorized.values(),
                                     key=lambda t: (t.person.last_name.lower(), t.person.first_name.lower()))
    context['callers'] = get_user_model().objects.filter(Q(is_active=True, groups__name="Officer") | 
                                                         Q(is_active=True, groups__name__contains="Facilities Liaison") |
                                                         Q(is_active=True, groups__name__contains="Authorized Caller")
                                                         ).distinct()
    context['fl'] = get_user_model().objects.filter(is_active=True, groups__name__contains="Facilities Liaison").distinct()
    return render(request, 'traininglist_authorization.html', context)