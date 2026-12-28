"""Projection: projectionists, their licenses, Projectionist in Training (PIT) levels, PIT requests, and film showings
with their nights (``docs/plans/films.md``)."""
import datetime

import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property

from data.images import CompressedImageField
from events.models import keep_last_purpose, rows_of
from helpers.challenges import Role, has_role, with_role

# A license this many days from expiring is shown as expiring.
EXPIRY_WARNING_DAYS = 30

#: Picks the retired out of a queryset of projectionists: alumni.
ALUMNI = with_role(Role.ALUMNI, path='user__')


def grid_levels():
    """The PIT levels that are columns of the grid and the PDF, in order."""
    return PITLevel.objects.filter(purpose='').order_by('ordering')


def holding(projectionists, *purposes):
    """Those of a queryset of projectionists with a valid PIT at a level with one of these purposes."""
    return projectionists.filter(pitinstances__pit_level__purpose__in=purposes, pitinstances__valid=True).distinct()


@reversion.register()
class Projectionist(models.Model):
    """A member's projection record: their license and the PIT levels they have passed. A page that shows their levels
    prefetches ``pitinstances__pit_level``."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    license_number = models.CharField(max_length=10, null=True, blank=True)
    license_expiry = models.DateField(null=True, blank=True)

    def __str__(self):
        return self.user.get_full_name()

    @property
    def is_alumni(self):
        """Whether they have retired: a lapsed license is no problem then. A page of many prefetches ``user__groups``."""
        return has_role(self.user, Role.ALUMNI)

    def grant(self, level, on):
        """Record that they passed a PIT level ``on`` a date. One taken away before counts again and keeps its row and
        date, and bulk entry can have made two."""
        if not PitInstance.objects.filter(projectionist=self, pit_level=level).update(valid=True):
            PitInstance.objects.create(projectionist=self, pit_level=level, created_on=on)

    @property
    def level(self):
        """Their highest valid PIT."""
        return max((pit for pit in rows_of(self.pitinstances, 'pit_level') if pit.valid),
                   key=lambda pit: pit.pit_level.ordering, default=None)

    @property
    def expiring(self):
        """True if the license runs out within ``EXPIRY_WARNING_DAYS``; None with no license."""
        if self.license_expiry is None:
            return None
        today = timezone.localdate()
        return today <= self.license_expiry <= today + datetime.timedelta(days=EXPIRY_WARNING_DAYS)

    @property
    def expired(self):
        """True once the license has run out, the day after its last; None with no license."""
        if self.license_expiry is None:
            return None
        return timezone.localdate() > self.license_expiry

    @cached_property
    def validlevels(self):
        """Short names of every valid PIT they hold."""
        return [pit.pit_level.name_short for pit in rows_of(self.pitinstances, 'pit_level') if pit.valid]

    class Meta:
        permissions = (
            ('view_pits', 'View a projectionist\'s PITs'),
            ('edit_pits', 'Edit a projectionist\'s PITs'),
            ('add_bulk_events', 'Create a semester\'s worth of films')
        )


@reversion.register()
class PITLevel(models.Model):
    """A Projectionist in Training (PIT) level, in order (``ordering``). Edited in the admin. Code reads ``purpose``, never
    the names. Several may have the same one, such as two licenses."""
    class Purpose(models.TextChoices):
        LICENSE = 'license', 'License'
        PRACTICAL = 'practical', 'Passed the practical'

    name_short = models.CharField("Short name", max_length=3)
    name_long = models.CharField("Name", max_length=16)
    ordering = models.IntegerField("Order", default=0)
    purpose = models.CharField(
        max_length=16, choices=Purpose.choices, blank=True,
        help_text="Leave it empty for a level that is a column of the grid. A license puts whoever holds it on the "
                  "licensed list instead, and either one puts an alum on the PDF's alumni list.")

    def clean(self):
        keep_last_purpose(self)

    class Meta:
        verbose_name = 'PIT level'

    def __str__(self):
        return u'%s (%s)' % (self.name_long, self.name_short)


class PitInstance(models.Model):
    """A projectionist passing a PIT level on a date. ``valid`` is cleared to take it away."""
    projectionist = models.ForeignKey(Projectionist, on_delete=models.CASCADE, related_name="pitinstances")
    pit_level = models.ForeignKey(PITLevel, on_delete=models.PROTECT, related_name="pitinstances")
    created_on = models.DateField()
    valid = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'PIT record'

    def __str__(self):
        return '%s: %s' % (self.projectionist, self.pit_level)


class PitRequest(models.Model):
    """A member asking for their next PIT, which the Head Projectionist approves and schedules."""
    projectionist = models.ForeignKey(Projectionist, on_delete=models.CASCADE, related_name="pitrequest")
    level = models.ForeignKey(PITLevel, on_delete=models.PROTECT, related_name="pitrequest")
    requested_on = models.DateTimeField(auto_now_add=True)

    approved = models.BooleanField(default=False)
    scheduled_for = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'PIT request'

    def __str__(self):
        return self.projectionist.user.get_full_name() + " - " + self.level.name_short


#: The largest poster that may be uploaded. Generous, since every upload is shrunk to WebP before it is stored.
POSTER_MAX_BYTES = 25 * 1024 * 1024


def poster_size(upload):
    """Refuse a poster over ``POSTER_MAX_BYTES``. Every save of a film asks, so a poster whose file has gone from the disk
    passes, or nothing about the film could be changed."""
    try:
        size = upload.size
    except FileNotFoundError:
        return
    if size > POSTER_MAX_BYTES:
        raise ValidationError("The poster is %.1f MB. Use one under %d MB." % (
            size / 1024 / 1024, POSTER_MAX_BYTES // 1024 // 1024))


@reversion.register()
class FilmShowing(models.Model):
    """One run of a film the club shows, such as Interstellar in 35mm this spring: what the public page says about it.
    Showing the same film again later is a new film showing (F22). Its nights are events of any kind, attached through
    ``Night``; a film on the quad stays an Event and can still be one. Only film showings with ``advertised`` set are
    on the public ``/films`` page."""
    title = models.CharField(max_length=128)
    year = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Release year")
    format = models.ForeignKey('events.Service', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                               limit_choices_to={'category__is_projection': True, 'enabled_event2019': True},
                               help_text="Sets the services and name on each event.")
    presents = models.CharField(max_length=128, default="LNL Presents", verbose_name="Presents line",
                                help_text="Above the title on the films page. For one with a client, say who: "
                                          "SocComm and LNL present.")
    poster = CompressedImageField(upload_to='films/', blank=True, max_size=(1100, 1700), validators=[poster_size],
                                  help_text="Portrait, 11x17, at least 660×1020 px, under 25 MB. It is shown on the "
                                            "public films page.")
    blurb = models.TextField(blank=True, help_text="A few sentences about the film, for the public.")
    runtime = models.PositiveSmallIntegerField(null=True, blank=True, help_text="In minutes.")
    rating = models.CharField(max_length=16, blank=True, help_text="Such as PG-13.")
    advertised = models.BooleanField(default=True, verbose_name="Advertised",
                                     help_text="Show it on the public films page. Only its Public nights are listed, "
                                               "so a members-only screening stays off either way.")

    class Meta:
        ordering = ('title', 'year')

    def __str__(self):
        return '%s (%s)' % (self.title, self.year) if self.year else self.title

    def get_absolute_url(self):
        return reverse('projection:film-showing', args=[self.pk])


@reversion.register()
class Night(models.Model):
    """One event of a film showing, and its MyWPI event for check-in. An event is a night of at most one film showing.
    Attaching one adds the film showing's format as a service and changes nothing else about the event: its kind,
    color, crew and bill stay as they are."""
    event = models.OneToOneField('events.BaseEvent', on_delete=models.CASCADE, related_name='night')
    film_showing = models.ForeignKey(FilmShowing, on_delete=models.CASCADE, related_name='nights')
    mywpi_url = models.URLField(blank=True, verbose_name="MyWPI link",
                                help_text="The night's MyWPI event, where people check in.")

    def __str__(self):
        return '%s: %s' % (self.film_showing, self.event)
