"""Trainings: the kinds, the sessions, and each person's record in a session with their own expiry.
``docs/reference/members.rst`` explains the rules."""
from datetime import date, timedelta

import reversion
from django.conf import settings
from django.db import models
from django.utils import dateformat, timezone


@reversion.register()
class TrainingType(models.Model):
    """A kind of training, such as lift or truss. ``external`` types are run outside LNL and need no trainer;
    ``authorizes_above_stage`` puts valid holders on the CPD authorization page."""
    name = models.CharField(max_length=64, unique=True)
    external = models.BooleanField(default=False)
    description = models.TextField()
    authorizes_above_stage = models.BooleanField(
        default=False, verbose_name='Authorizes above-stage access',
        help_text='People with a valid training of this type are listed on the CPD authorization page as allowed '
                  'above the Alden stage.')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


@reversion.register(follow=['trainees'])
class Training(models.Model):
    """ A training session: one type, one date, one trainer, and the people trained in it """
    training_type = models.ForeignKey(TrainingType, on_delete=models.PROTECT, related_name='trainings')
    date = models.DateField()
    trainer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='trainings_run')
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, editable=False, related_name='trainings_entered')
    recorded_on = models.DateTimeField(auto_now_add=True)
    expiration_date = models.DateField(
        null=True, blank=True, verbose_name='Default expiry',
        help_text='Filled in for each person recorded in this session. Each person\'s own expiry is the one that counts.')
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-date', '-recorded_on']

    def __str__(self):
        return '{} on {}'.format(self.training_type, dateformat.format(self.date, 'M j, Y'))


@reversion.register()
class Trainee(models.Model):
    """ One person's record in a training session: their own expiry, and whether it was revoked """
    training = models.ForeignKey(Training, on_delete=models.CASCADE, related_name='trainees')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='trainings')
    expiration_date = models.DateField(null=True, blank=True, verbose_name='Expiry')
    revoked = models.BooleanField(default=False)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='trainings_revoked')
    revoked_on = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        order_with_respect_to = 'training'
        permissions = (
            ('revoke_training', 'Revoke a member\'s training'),
            ('edit_trainee_notes', 'Edit training notes on a person'),
        )

    def __str__(self):
        return str(self.person) + ' for ' + str(self.training)

    def tells_why(self, viewer):
        """Whether ``viewer`` reads why it was revoked and the notes on the person: the person themselves, and whoever
        may revoke a training or edit the notes. Everyone else sees that it was revoked, when and by whom."""
        return viewer.pk == self.person_id or self.reads_every_why(viewer)

    @staticmethod
    def reads_every_why(viewer):
        """Whether ``viewer`` reads why and the notes on everyone's records: whoever may revoke a training or edit the
        notes."""
        return viewer.has_perm('members.revoke_training') or viewer.has_perm('members.edit_trainee_notes')

    def is_expired(self):
        """ Past this person's own expiry (the day of expiry itself still counts as valid) """
        return self.expiration_date is not None and timezone.localdate() > self.expiration_date

    def is_valid(self):
        """Not revoked and not past this person's own expiry."""
        return not self.revoked and not self.is_expired()

    def was_valid_on(self, day):
        """Whether the record counted on a given day: on or after the session, not yet expired, not yet revoked.
        Used to check that a trainer was qualified on the day they trained someone."""
        if day < self.training.date:
            return False
        if self.expiration_date is not None and day > self.expiration_date:
            return False
        if self.revoked and (self.revoked_on is None or day >= timezone.localdate(self.revoked_on)):
            return False
        return True

    def expire_now(self):
        """End this person's training now: its expiry becomes yesterday, the last day it counted."""
        self.expiration_date = timezone.localdate() - timedelta(days=1)
        self.save()

    def revoke(self, by, reason):
        """Revoke it, keeping who did, when and why."""
        self.revoked, self.revoked_by, self.revoked_on, self.revoked_reason = True, by, timezone.now(), reason
        self.save()

    def restore(self, by, reason):
        """Undo a revocation. Both reasons go into the person's notes, since the revoked fields are cleared."""
        revoked_on = timezone.localtime(self.revoked_on).date() if self.revoked_on else None
        line = 'Revoked {} by {}: {}. Restored {} by {}: {}.'.format(
            dateformat.format(revoked_on, 'M j, Y') if revoked_on else 'on an unknown date',
            self.revoked_by or 'unknown', self.revoked_reason or 'no reason given',
            dateformat.format(timezone.localdate(), 'M j, Y'), by, reason)
        self.notes = (self.notes.rstrip() + '\n' + line).strip()
        self.revoked, self.revoked_by, self.revoked_on, self.revoked_reason = False, None, None, ''
        self.save()


def standing_key(trainee):
    """ Sort key for 'which of a person's records of one type counts': the largest key wins.

    A valid record beats an invalid one. Among valid records, one with no expiry beats any with one, then the latest
    expiry wins. Among invalid records, the most recent session wins. Ties go to the later session.
    """
    valid = trainee.is_valid()
    return (
        valid,
        valid and trainee.expiration_date is None,
        trainee.expiration_date if valid and trainee.expiration_date else date.min,
        trainee.training.date,
        trainee.pk,
    )


def current_standing(trainees):
    """ The record that counts for each (person, training type) among the given Trainee rows.

    Returns a dict keyed by ``(person_id, training_type_id)``. Pass a queryset with ``select_related('training')``
    to keep it to one query.
    """
    best = {}
    for trainee in trainees:
        key = (trainee.person_id, trainee.training.training_type_id)
        if key not in best or standing_key(trainee) > standing_key(best[key]):
            best[key] = trainee
    return best
