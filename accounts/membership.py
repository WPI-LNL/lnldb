"""Who is due a change of membership: the Secretary's suggestions to activate, deactivate, associate or take off Away.
The Secretary's dashboard (``views.secretary_dashboard``) lists them and Home counts them."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.utils import timezone

from events.models import Category, Hours
from helpers.challenges import Role, still_here, with_role
from meetings.models import Meeting
from projection.models import PitInstance

from .models import MembershipSettings


#: The order of the Secretary's lists of people, as on the member lists.
BY_SURNAME = ('last_name', 'first_name', 'username')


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

    The numbers, the PIT level and the kind of meeting are the ``MembershipSettings`` in the admin, returned as ``rules``.

    An associate is suggested for activation when, in the last ``activation_weeks``, they have crewed
    ``activation_events`` different events (several hour entries on one event count once) and attended
    ``activation_meetings`` meetings, and they have a valid ``activation_level`` or any higher PIT. At least one of those
    events has to be in each category ticked "required for activation" in the admin (today lighting, sound and
    projection). An event counts for a category when they have hours on it there. Associates who meet the events and
    meetings but not a category are listed with what is missing, and those with everything but the PIT as waiting on it.

    An Active member who isn't on Away is suggested for deactivation when, in the last ``inactive_weeks``, they have fewer
    than ``inactive_hours`` entries of hours and came to fewer than ``inactive_meetings`` meetings of the
    ``meeting_type``. Someone in no group with any hours or meeting in those weeks is suggested for associate.

    Hours and attendance are counted apart: in one query each meeting would be joined to every hour. A row with no hours
    in it, as an old check-in left, is no work and counts for nothing. Nobody deactivated is suggested for anything.
    """
    rules = MembershipSettings.load()
    semester_ago = timezone.now() - timedelta(weeks=rules.activation_weeks)
    term_ago = timezone.now() - timedelta(weeks=rules.inactive_weeks)

    worked = Hours.objects.filter(hours__gt=0)
    hours = worked.filter(event__kind__counts_for_activity=True)
    attended = Meeting.attendance.through.objects

    people = get_user_model().objects.filter(still_here())
    activation_candidates = people.filter(
        with_role(Role.ASSOCIATE),
        pk__in=_with_at_least(rules.activation_events, hours.filter(event__datetime_start__gte=semester_ago), 'event')
        & _with_at_least(rules.activation_meetings, attended.filter(meeting__datetime__gte=semester_ago),
                         'meeting')).order_by(*BY_SURNAME)
    # Holding a higher level implies the one asked for. With none asked for, nobody waits on one.
    level = rules.activation_level
    holders = set(PitInstance.objects.filter(valid=True, pit_level__ordering__gte=level.ordering)
                  .values_list('projectionist__user', flat=True)) if level else {m.pk for m in activation_candidates}
    missing = missing_activation_categories(activation_candidates, semester_ago)
    members_to_activate, members_waiting_on_pit, members_missing_categories = [], [], []
    for member in activation_candidates:
        if missing[member.pk]:
            member.activation_missing = missing[member.pk] + ([] if member.pk in holders else [level.name_long])
            members_missing_categories.append(member)
        elif member.pk in holders:
            members_to_activate.append(member)
        else:
            members_waiting_on_pit.append(member)
    kept_active = attended.filter(meeting__datetime__gte=term_ago)
    if rules.meeting_type_id:
        kept_active = kept_active.filter(meeting__meeting_type=rules.meeting_type_id)
    members_to_deactivate = people.filter(with_role(Role.ACTIVE)).exclude(with_role(Role.AWAY)) \
        .exclude(pk__in=_with_at_least(rules.inactive_hours, hours.filter(event__datetime_start__gte=term_ago), 'pk')
                 | _with_at_least(rules.inactive_meetings, kept_active, 'meeting')).order_by(*BY_SURNAME)
    members_to_associate = people.filter(
        groups=None, pk__in={*attended.filter(meeting__datetime__gte=term_ago).values_list('user', flat=True),
                             *worked.filter(event__datetime_start__gte=term_ago).values_list('user', flat=True)}) \
        .order_by(*BY_SURNAME)
    members_on_away = people.filter(with_role(Role.AWAY)).order_by(*BY_SURNAME)

    return {'rules': rules, 'members_to_activate': members_to_activate,
            'members_waiting_on_pit': members_waiting_on_pit, 'members_missing_categories': members_missing_categories,
            'members_to_deactivate': members_to_deactivate, 'members_to_associate': members_to_associate,
            'members_on_away': members_on_away}
