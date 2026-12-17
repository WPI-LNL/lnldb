"""Projection: projectionists, their licences, Projectionist in Training (PIT) levels, PIT requests, and films with
their showings (``docs/plans/films.md``)."""
import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property

from data.images import CompressedImageField

# A licence this many days from expiring is shown as expiring.
EXPIRY_WARNING_DAYS = 30

# The old fixed PIT levels, from before PITLevel. Unused.
PIT_CHOICES = (
    ('P1', 'PIT1'),
    ('P2', 'PIT2'),
    ('P3', 'PIT3'),
    ('P4', 'PIT4'),
    ('P5', 'PIT5'),
    ('PP', 'Past Practical'),
    ('L', 'Licensed'),
)


class Projectionist(models.Model):
    """A member's projection record: their licence and the PIT levels they have passed."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    # pit_level = models.CharField(choices=PIT_CHOICES,max_length=2,null=True,blank=True)

    license_number = models.CharField(max_length=10, null=True, blank=True)
    license_expiry = models.DateField(null=True, blank=True)

    def __str__(self):
        return self.user.get_full_name()

    @property
    def level(self):
        """Their highest valid PIT."""
        return self.pitinstances.filter(valid=True) \
            .select_related('pit_level').order_by('-pit_level__ordering') \
            .first()

    @property
    def expiring(self):
        """True if the licence runs out within ``EXPIRY_WARNING_DAYS``; None with no licence."""
        if self.license_expiry is None:
            return None

        today = timezone.datetime.today().date()
        delta = today + timezone.timedelta(days=EXPIRY_WARNING_DAYS)
        if delta >= self.license_expiry > today:
            return True
        else:
            return False

    @property
    def expired(self):
        """True once the licence has run out; None with no licence."""
        if self.license_expiry is None:
            return None
        elif timezone.datetime.today().date() >= self.license_expiry:
            return True
        else:
            return False

    @cached_property
    def validlevels(self):
        """Short names of every valid PIT they hold."""
        return self.pitinstances.filter(valid=True) \
            .values_list('pit_level__name_short', flat=True)

    @property
    def is_alumni(self):
        """True if they are in the Alumni group."""
        return self.user.groups.filter(name="Alumni").exists()

    class Meta:
        permissions = (
            ('view_pits', 'View a projectionist\'s PITs'),
            ('edit_pits', 'Edit a projectionist\'s PITs'),
            ('add_bulk_events', 'Create a semester\'s worth of movies')
        )


class PITLevel(models.Model):
    """A Projectionist in Training (PIT) level, in order (``ordering``). Edited in the admin."""
    name_short = models.CharField(max_length=3)
    name_long = models.CharField(max_length=16)
    ordering = models.IntegerField(default=0)

    def __str__(self):
        return u'%s (%s)' % (self.name_long, self.name_short)


class PitInstance(models.Model):
    """A projectionist passing a PIT level on a date. ``valid`` is cleared to take it away."""
    projectionist = models.ForeignKey(Projectionist, on_delete=models.CASCADE, related_name="pitinstances")
    pit_level = models.ForeignKey(PITLevel, on_delete=models.PROTECT, related_name="pitinstances")
    created_on = models.DateField()
    valid = models.BooleanField(default=True)


# Once made every new account a projectionist; switched off.
# def create_projectionist(sender, instance, created, **kwargs):
#     if created:
#         Projectionist.objects.create(user=instance)
#
#
# post_save.connect(create_projectionist, sender=User)

class PitRequest(models.Model):
    """A member asking for their next PIT, which the Head Projectionist approves and schedules."""
    projectionist = models.ForeignKey(Projectionist, on_delete=models.CASCADE, related_name="pitrequest")
    level = models.ForeignKey(PITLevel, on_delete=models.PROTECT, related_name="pitrequest")
    requested_on = models.DateTimeField(auto_now_add=True)

    approved = models.BooleanField(default=False)
    scheduled_for = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.projectionist.user.get_full_name() + " - " + self.level.name_short


#: The largest poster that may be uploaded. Generous, since every upload is shrunk to WebP before it is stored.
POSTER_MAX_BYTES = 25 * 1024 * 1024


def poster_size(upload):
    """Refuse a poster over ``POSTER_MAX_BYTES``."""
    if upload.size > POSTER_MAX_BYTES:
        raise ValidationError("The poster is %.1f MB. Use one under %d MB." % (
            upload.size / 1024 / 1024, POSTER_MAX_BYTES // 1024 // 1024))


@reversion.register()
class Film(models.Model):
    """A film the club shows: what the public page says about it. Its showings are events of any kind, attached
    through ``Showing``; a movie on the quad stays an Event and can still be one. Only films with ``advertised`` set
    are on the public ``/movies`` page."""
    title = models.CharField(max_length=128)
    year = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Tells remakes apart, as in Dune (2021).")
    format = models.ForeignKey('events.Service', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
                               limit_choices_to={'category__is_projection': True, 'enabled_event2019': True},
                               help_text="How it is shown: one of the Projection services. Booked on each showing, "
                                         "and a film gauge (35mm) is in the showings' names.")
    presents = models.CharField(max_length=128, default="LNL Presents", verbose_name="Presents line",
                                help_text="Above the title on the movies page. For a showing with a client, say who: "
                                          "SocComm and LNL present.")
    poster = CompressedImageField(upload_to='films/', blank=True, max_size=(1100, 1700), validators=[poster_size],
                                  help_text="Portrait, 11x17, at least 660×1020 px, under 25 MB. It is shown on the "
                                            "public movies page.")
    blurb = models.TextField(blank=True, help_text="A few sentences about the film, for the public.")
    runtime = models.PositiveSmallIntegerField(null=True, blank=True, help_text="In minutes.")
    rating = models.CharField(max_length=16, blank=True, help_text="Such as PG-13.")
    advertised = models.BooleanField(default=True, verbose_name="Advertise",
                                     help_text="Show it on the public movies page. Only its Public showings are listed, "
                                               "so a members-only screening stays off either way. Untick it for a film "
                                               "whose licence doesn't allow advertising.")

    class Meta:
        ordering = ('title', 'year')

    def __str__(self):
        return '%s (%s)' % (self.title, self.year) if self.year else self.title

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('projection:film', args=[self.pk])


@reversion.register()
class Showing(models.Model):
    """An event that shows a film, and its MyWPI event for check-in. An event shows at most one film. Attaching one
    changes nothing about the event itself: its kind, colour, crew and bill stay as they are."""
    event = models.OneToOneField('events.BaseEvent', on_delete=models.CASCADE, related_name='showing')
    film = models.ForeignKey(Film, on_delete=models.CASCADE, related_name='showings')
    mywpi_url = models.URLField(blank=True, verbose_name="MyWPI link",
                                help_text="The showing's MyWPI event, where people check in.")

    def __str__(self):
        return '%s: %s' % (self.film, self.event)
