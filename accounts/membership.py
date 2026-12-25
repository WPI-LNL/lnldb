"""Who is due a change of membership: the Secretary's suggestions to activate, deactivate, associate or take off Away.
The Secretary's dashboard (``views.secretary_dashboard``) lists them and Home counts them."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.utils import timezone

from events.models import Category, Hours
from meetings.models import Meeting
from projection.models import PITLevel, PitInstance


def missing_activation_categories(members, since):
    """For each member, the names of the categories activation asks for that they have no hours in since a date. Hours
    count in their own category, or their service's when they have none of their own."""
    missing = {member.pk: [] for member in members}
    categories = Category.objects.filter(required_for_activation=True)
    # One query for every category, however many are ticked: who has hours in which
    done = set(Hours.objects.annotate(counts_in=Coalesce('category', 'service__category'))
               .filter(counts_in__in=categories, user__in=missing, hours__gt=0, event__datetime_start__gte=since,
                       event__kind__counts_for_activity=True).values_list('user', 'counts_in'))
    for category in categories:
        for pk, names in missing.items():
            if (pk, category.pk) not in done:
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
    activation" in the admin (today lighting, sound and projection). An event counts for a category when they have hours on
    it there. Associates who meet the events and meetings but not a category are listed with what is missing, and those
    with everything but PIT 1 as waiting on PIT 1.

    An Active member who isn't on Away is suggested for deactivation when, in the last 8 weeks, they have fewer than 4
    entries of hours and came to fewer than 4 General meetings. Someone in no group with any hours or meeting in those
    weeks is suggested for associate.

    Hours and attendance are counted apart: in one query each meeting would be joined to every hour. A row with no hours
    in it, as an old check-in left, is no work and counts for nothing.
    """
    semester_ago = timezone.now() - timedelta(weeks=17)
    term_ago = timezone.now() - timedelta(weeks=8)

    worked = Hours.objects.filter(hours__gt=0)
    hours = worked.filter(event__kind__counts_for_activity=True)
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
                             *worked.filter(event__datetime_start__gte=term_ago).values_list('user', flat=True)})
    members_on_away = get_user_model().objects.filter(groups__name='Away').order_by('away_exp', 'pk')

    return {'members_to_activate': members_to_activate, 'members_waiting_on_pit1': members_waiting_on_pit1,
            'members_missing_categories': members_missing_categories, 'members_to_deactivate': members_to_deactivate,
            'members_to_associate': members_to_associate, 'members_on_away': members_on_away}
