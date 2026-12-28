"""
What the Home page ("my work") shows each person.

Home lists only what the person looking at it can act on, each with a link
straight to the task. Who sees a section follows the same permissions as the
page it links to, so Home never offers a door that then refuses you. Hidden
and test events show only to those the event lists would show them to
(events.visibility.visible_to).

* Everyone in LNL: a check-in bar while an event is on, the events they are
  crewing or chiefing next, what they owe after an event they chiefed (a crew
  chief report, crew hours) until it is reviewed, their next meeting,
  their own tally for the term, and what the club has on in the next few days.
* Anyone who may chief: upcoming events that still need a chief.
* Officers who approve events: events waiting for approval, soonest first,
  because the date is what makes one urgent.
* Billing reviewers, billers and the Treasurer: how many events wait at each
  step that is theirs to take. Steps waiting on someone else (a client, an
  approval in Workday) are left out: there is nothing to do about them here.
* Clients: their own upcoming requests.

On top of those rules, the admin's Home sections (data.HomeSection) can take a
section off Home, change its order within its column, or keep it to some
groups. A section with no row there shows, in its default place.

A section tied to officer positions there is that role's work: it shows only
to the people who hold those positions or stand in for them (an interim or an
officer-elect, ``Officer.stands_in_for``), in a block of its own at the top of
Home. One tied to a role group (``role_groups``, such as the Repeater Manager's)
does the same for the people in the group. Neither shows to anybody else,
whatever their permissions. The page it links to stays open to everyone allowed
it (docs/plans/home-by-role.md).
"""
import datetime

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import localize

from data.models import HOME_SECTIONS, HomeSection
from data.templatetags.lnldb_tags import day
from events import reports
from events.crew import open_chiefs
from events.models import HAS_PROJECTION, BaseEvent, EventKind, EventRules, Position, with_bills
from events.lists import LISTS, events_url
from events.progress import span
from events.states import NOT_OFF, UNDER_WAY, State
from events.visibility import visible_to
from helpers.challenges import Role, still_here, with_role

#: How many rows a section shows before it points to the full list.
SHOW = 5
#: How far ahead "needs a chief" looks. Further out, there is time; nearer, it matters.
CHIEF_HORIZON = datetime.timedelta(days=21)
#: How far ahead the Head Projectionist's film nights look.
FILM_NIGHTS_HORIZON = datetime.timedelta(days=7)
#: How far ahead "next meeting" looks.
MEETING_HORIZON = datetime.timedelta(days=14)
#: Meetings attended this far back tell which kinds of meeting someone goes to.
MEETING_HISTORY = datetime.timedelta(days=180)


class Section:
    """ One block of Home: a heading, its rows, and where the full list is. """

    def __init__(self, key, title, rows=(), total=None, more_url=None, more_label=None, empty=None, counts=None,
                 note=None, money=False, opens=()):
        self.key = key
        self.money = money
        self.title = title
        self.rows = list(rows)
        self.total = len(self.rows) if total is None else total
        self.more_url = more_url
        self.more_label = more_label
        self.empty = empty
        self.counts = counts or []          # [(label, number, url)] for a section of tallies
        self.note = note                    # a line under a tally's heading
        self.opens = opens                  # the crew chiefs whose names link to their profiles (crew.open_chiefs)
        self.calls = []                     # Crew wanted's open calls: [(title, answers, url)]
        self.place = 'main'
        self.block = None                   # a role group's name, for a section in its role block
        self.order = 0

    @property
    def hidden(self):
        return max(self.total - len(self.rows), 0)


def _first(events):
    """ The first few events, and how many there are in all, counted only when there may be more of them. """
    rows = list(events[:SHOW])
    return {'rows': rows, 'total': len(rows) if len(rows) < SHOW else events.count()}


def _top(rows):
    """ The first few of a list already read, and how many there are in all. """
    return {'rows': rows[:SHOW], 'total': len(rows)}


def _my_next_events(user, now):
    """ Events this person chiefs, crews or signed up for that have not ended yet, their strike included, soonest
    first. """
    events = BaseEvent.objects.filter(NOT_OFF, Q(datetime_end__gte=now) | Q(occurrences__end__gte=now))\
        .exclude(state=State.CLOSED).filter(
            Q(positions__person=user) | Q(hours__user=user) | Q(signups__person=user)).distinct()\
        .select_related('location', 'kind').order_by('datetime_start')
    first = _first(events)
    rows = []
    jobs = {}
    for position in user.positions.filter(event__in=first['rows']):  # someone in two departments has two rows
        jobs.setdefault(position.event_id, []).append(position.job)
    for event_id in user.crew_signups.filter(event__in=first['rows']).values_list('event', flat=True):
        jobs.setdefault(event_id, ['Stagehand'])  # as My calls says it
    for event in first['rows']:
        rows.append({'event': event, 'role': ', '.join(dict.fromkeys(jobs.get(event.pk, ['Crew']))),
                     'on_now': event.datetime_start <= now})
    return rows, first['total']


def _owed_after_events(user, now):
    """
    What this person still owes the events they led, oldest first: a report, or
    their crew's hours. One report for a group is one row. An event leaves the
    list once it is reviewed, when the reminders and their own page are enough.
    """
    rows = {}
    for duty in reports.missing(person=user, event__state=State.HAPPENED):
        rows[duty.event.pk if duty.event else duty.group] = {
            'event': duty.event, 'group': duty.group, 'report': duty.url, 'hours': False, 'ended': duty.ended}
    # Only where the reminders ask for hours too (events.jobs): a kind that needs crew, and not a test
    led = BaseEvent.objects.filter(state=State.HAPPENED, positions__tier=Position.CHIEF, positions__person=user,
                                   kind__needs_crew=True).exclude(kind__purpose=EventKind.Purpose.TEST) \
        .annotate(worked=Count('hours', filter=Q(hours__hours__gt=0), distinct=True)).filter(worked=0).distinct()
    for event in led:
        rows.setdefault(event.pk, {'event': event, 'group': None, 'report': None, 'ended': event.datetime_end})
        rows[event.pk]['hours'] = True
    return sorted(rows.values(), key=lambda row: row['ended'])


def _needs_chief(user, now, ahead=CHIEF_HORIZON):
    """ The Needs a chief list (events/lists.py), limited to the next three weeks, or as far as ``ahead``. """
    events = LISTS['needs-chief'].events().filter(datetime_start__gte=now, datetime_start__lte=now + ahead)
    return visible_to(user, events).select_related('location', 'kind').order_by('datetime_start')


def _missing_chief_soon(user, now, days):
    """ The VP's Needs a chief, limited to as many days as the daily email looks ahead (``EventRules``) and Event
    Production's side: a film's chief is the Head
    Projectionist's to find, and a film is one by its kind, so an event that books projection stays here. Each
    event's ``gaps`` say what is missing. """
    from events.crew import CHIEFS_AND_SERVICES, chief_gaps
    events = list(_needs_chief(user, now, datetime.timedelta(days=days)).exclude(HAS_PROJECTION)
                  .prefetch_related(*CHIEFS_AND_SERVICES))
    for event in events:
        event.gaps = chief_gaps(event)
    return events


def _crew_wanted(user):
    """ The VP's crew gaps: Event Production's events with wanted crew rows nobody fills yet (the Crew wanted page). """
    from events import interest
    rows = []
    for each in interest.openings(user, 'hide'):
        wanted = [opening for opening in each['openings'] if opening.position is not None]
        if wanted:
            rows.append({'event': each['event'], 'jobs': [o.job for o in wanted],
                         'asked': sum(o.interested for o in wanted)})
    return rows


#: How far ahead the Secretary's meeting notices look (or as far as the nudge email, if that is further), and how far
#: back attendance and minutes still to do are listed. Both only for meeting types that need notice (General and Exec).
NOTICE_AHEAD = datetime.timedelta(days=7)
MEETING_LOOKBACK = datetime.timedelta(days=30)


def _secretarys_meetings(now):
    """ The Secretary's three lists of meetings of a type that needs notice: coming in the next week with no notice
    written or scheduled (``nudge-meeting-notices``' rule, further ahead), and from the last 30 days with nobody marked
    present, or with no open minutes. """
    from meetings.models import Meeting
    from meetings.notices import without_notice
    meetings = Meeting.objects.filter(meeting_type__notice_hours__isnull=False).select_related('meeting_type', 'location')
    past = meetings.filter(datetime__gte=now - MEETING_LOOKBACK, datetime__lt=now).order_by('-datetime')
    return (without_notice(meetings, now, NOTICE_AHEAD).order_by('datetime'),
            past.filter(attendance__isnull=True),
            past.filter(Q(minutes__isnull=True) | Q(minutes='')))


#: What an advertised film showing needs before its nights: what the public films page shows, but the blurb.
FILM_DETAILS = (('poster', 'poster'), ('year', 'release year'), ('runtime', 'runtime'), ('rating', 'rating'))


def _coming_film_showings(user, now):
    """ Each film showing with nights still to come and not called off that this person may see (as the Film showings
    page lists them), with the first of those nights, soonest first. """
    from projection.models import Night
    from events.states import OFF
    first = {}
    for night in visible_to(user, Night.objects.filter(event__datetime_end__gte=now), 'event__') \
            .exclude(event__state__in=OFF) \
            .select_related('film_showing', 'event').order_by('event__datetime_start'):
        first.setdefault(night.film_showing, night)
    return list(first.items())


def _films_needing_details(user, now):
    """ The Head Projectionist's films to finish: each week still waiting for a title (for those who fill them in),
    and each coming advertised film showing missing something the films page shows. """
    rows = []
    if user.has_perm('projection.add_bulk_events'):
        from projection.film_showings import placeholders
        for week in placeholders(user, now):
            rows.append({'event': week[0], 'title': 'A film to choose', 'url': reverse('projection:fill-in'),
                         'missing': ['title'],
                         'meta': 'No title yet' + (' · %d nights' % len(week) if len(week) > 1 else '')})
    for film_showing, night in _coming_film_showings(user, now):
        missing = [label for field, label in FILM_DETAILS if not getattr(film_showing, field)]
        if film_showing.advertised and missing:
            rows.append({'event': night.event, 'title': str(film_showing), 'missing': missing,
                         'meta': 'No ' + ', '.join(missing),
                         'url': reverse('projection:film-showing-edit', args=[film_showing.pk])})
    return sorted(rows, key=lambda row: row['event'].datetime_start)


def _projectionists_needed(user, now):
    """ The Head Projectionist's crew gaps: confirmed films in the next three weeks missing a chief (``chief_gaps``)
    or with wanted crew rows nobody fills yet. """
    from events.crew import CHIEFS_AND_SERVICES, chief_gaps
    from events.interest import describe
    events = visible_to(user, BaseEvent.objects.filter(
        HAS_PROJECTION, state=State.CONFIRMED, datetime_start__gte=now, datetime_start__lte=now + CHIEF_HORIZON)) \
        .select_related('location', 'kind').prefetch_related(*CHIEFS_AND_SERVICES).order_by('datetime_start')
    rows = []
    for event in events:
        missing = chief_gaps(event) + [describe(position) for position in event.positions.all()
                                       if position.person_id is None and not position.is_chief]
        if missing:
            rows.append({'event': event, 'jobs': missing})
    return rows


def _film_nights_this_week(user, now):
    """ Films in the next seven days, with their chiefs, as Happening soon shows them. """
    return visible_to(user, BaseEvent.objects.filter(
        HAS_PROJECTION, datetime_start__gte=now, datetime_start__lte=now + FILM_NIGHTS_HORIZON).filter(UNDER_WAY)) \
        .select_related('location', 'kind').prefetch_related('org', 'positions__areas__category', 'positions__person') \
        .order_by('datetime_start')


def _not_advertised(user, now):
    """ Coming film showings with a Public night that are off the films page: Advertise was left unticked. A
    members-only showing has no Public night, so it isn't here. """
    from projection.models import Night
    from events.visibility import public
    shown = set(public(Night.objects.filter(event__datetime_end__gte=now, film_showing__advertised=False), 'event__')
                .values_list('film_showing', flat=True))
    return [{'event': night.event, 'title': str(film_showing), 'meta': 'Advertise is off',
             'url': reverse('projection:film-showing-edit', args=[film_showing.pk])}
            for film_showing, night in _coming_film_showings(user, now) if film_showing.pk in shown]


def _awaiting_approval(user, now):
    return visible_to(user, LISTS['requested'].events().filter(datetime_end__gte=now))\
        .select_related('location', 'kind').order_by('datetime_start')


def _checkin(user, now):
    """
    The check-in bar: Check out while this person is checked in to an event, else Check in while the check-in page
    has an event to offer them (events.crew.events_for, the page's own rule). None when there is neither.
    """
    record = user.event_records.filter(active=True).select_related('event').first()
    if record:
        return {'checked_in': record.event}
    from events.crew import events_for
    events = events_for(user, now)[:3]
    if events:
        return {'events': events}
    return None


def _next_meetings(user, now):
    """
    Meetings in the next two weeks of the kinds this person goes to: the types they attended in the last six
    months, or for someone who hasn't been to one yet the kind that keeps a member Active (``MembershipSettings``).
    """
    from accounts.models import MembershipSettings
    from meetings.models import Meeting
    types = set(Meeting.objects.filter(attendance=user, datetime__gte=now - MEETING_HISTORY)
                .values_list('meeting_type_id', flat=True))
    meetings = Meeting.objects.filter(datetime__gte=now - datetime.timedelta(hours=1),
                                      datetime__lte=now + MEETING_HORIZON)\
        .select_related('meeting_type', 'location').order_by('datetime')
    if not types:
        types = {MembershipSettings.load().meeting_type_id} - {None}
    if types:
        meetings = meetings.filter(meeting_type_id__in=types)
    return list(meetings[:2])


def _this_term(user, now):
    """ This person's events crewed, hours and meetings of the kind that keeps a member Active (``MembershipSettings``;
    General) in the current WPI term (``events/terms.py``), or ``(None, [])`` when no term typed in covers today. """
    from accounts.models import MembershipSettings
    from events.terms import term_for
    from meetings.models import Meeting
    term = term_for(timezone.localdate(now))
    if term is None:
        return None, []
    start = timezone.make_aware(datetime.datetime.combine(term.first, datetime.time.min))
    worked = user.hours.filter(event__datetime_start__gte=start, event__datetime_start__lte=now).aggregate(
        events=Count('event', distinct=True), hours=Sum('hours'))
    events, total = worked['events'], worked['hours'] or 0
    kind = MembershipSettings.load().meeting_type
    meetings = Meeting.objects.filter(attendance=user, datetime__gte=start, datetime__lte=now)
    if kind:
        meetings = meetings.filter(meeting_type=kind)
    profile = reverse('accounts:me')
    return term, [
        ('Events crewed', events, reverse('my:events')),
        ('Hours', float(total), profile),
        ('%s meetings' % kind if kind else 'Meetings', meetings.count(), profile),
    ]


def _soon(user, now):
    """ What the club has on from today until the end of the day LANDING_TIMEDELTA hours from now. """
    hours = settings.LANDING_TIMEDELTA or 48
    today_min = timezone.make_aware(datetime.datetime.combine(timezone.localdate(now), datetime.time.min))
    end = timezone.localtime(now + datetime.timedelta(hours=hours))
    end_max = timezone.make_aware(datetime.datetime.combine(end.date(), datetime.time.max))
    events = visible_to(user, BaseEvent.objects.filter(
        datetime_start__lte=end_max, datetime_end__gte=today_min))\
        .filter(UNDER_WAY)\
        .select_related('location', 'kind').prefetch_related('org', 'positions__areas__category', 'positions__person')\
        .order_by('datetime_start')
    return events, max(round(hours / 24), 2)


def position_of(user):
    """The officer position this person holds (an interim or officer-elect one included), or None."""
    return getattr(user, 'exec_position', None) if user.is_authenticated else None


def roles_of(user):
    """The positions whose role sections this person gets: the one they hold, and the one it stands in for."""
    own = position_of(user)
    return {pk for pk in (own.pk, own.stands_in_for_id) if pk} if own else set()


def _allowed(user):
    """
    The admin's Home sections, as a test of whether a section key shows to this user and its order. A section with
    no row shows in its default order. A section tied to positions or to role groups shows only to their holders,
    stand-ins and members, and goes in the role block.
    """
    rows = {row.key: row for row in HomeSection.objects.prefetch_related('groups', 'positions', 'role_groups')}
    mine = {group.pk for group in user.groups.all()}
    roles = roles_of(user)
    default = {key: order for key, name, place, order in HOME_SECTIONS}
    places = {key: place for key, name, place, order in HOME_SECTIONS}

    def allowed(key):
        row = rows.get(key)
        if row is None:
            return True
        if not row.active:
            return False
        positions = {p.pk for p in row.positions.all()}
        if positions and not positions & roles:
            return False
        role_groups = {g.pk for g in row.role_groups.all()}
        if role_groups and not role_groups & mine:
            return False
        groups = {g.pk for g in row.groups.all()}
        return not groups or bool(groups & mine)

    def place(section):
        # ``block`` heads a role block: None for the officer position's, else the role group's name
        row = rows.get(section.key)
        section.block = None
        if row and row.positions.all():
            section.place = 'role'
        elif row and row.role_groups.all():
            section.place = 'role'
            section.block = sorted(g.name for g in row.role_groups.all() if g.pk in mine)[0]
        else:
            section.place = places.get(section.key, 'main')
        section.order = row.order if row else default.get(section.key, 0)
        return section

    return allowed, place


#: How far ahead Trainings expiring looks.
TRAINING_AHEAD = datetime.timedelta(days=30)


def _temp_ids_to_put_in():
    """ The Advisor's queue: approved temp IDs (not physical temp IDs) waiting to be put into WPI's system. """
    from access.models import TempIDRequest
    return [{'day': each.starts, 'title': str(each.person), 'url': each.get_absolute_url(),
             'meta': 'Until %s' % day(each.ends)}
            for each in TempIDRequest.objects.filter(status=TempIDRequest.APPROVED, physical=False)
            .select_related('person').order_by('starts')]


def _trainings_expiring(now):
    """ Active members whose training that counts (``members.models.current_standing``) runs out in the next 30
    days, soonest first. """
    from members.models import Trainee, current_standing
    today = timezone.localdate(now)
    standing = current_standing(Trainee.objects.filter(still_here('person__'), with_role(Role.ACTIVE, path='person__')).distinct()
                                .select_related('person', 'training__training_type'))
    soon = sorted((each for each in standing.values() if each.is_valid() and each.expiration_date
                   and each.expiration_date <= today + TRAINING_AHEAD), key=lambda each: each.expiration_date)
    return [{'day': each.expiration_date, 'title': str(each.person),
             'url': reverse('members:training:session', args=[each.training_id]),
             'meta': str(each.training.training_type)} for each in soon]


def _job_problems(now):
    """ Whether the scheduled jobs are running, and each job whose last run failed. """
    from data.jobs import quiet_since
    from data.models import JobRun
    url = reverse('admin:data_jobrun_changelist')
    rows, last = [], quiet_since(now)
    if last:
        rows.append({'title': 'The scheduled jobs have stopped', 'url': url,
                     'meta': 'They have never run here' if last == 'never'
                     else 'Last ran %s' % localize(timezone.localtime(last))})
    for run in JobRun.objects.filter(failed=True).order_by('-finished'):
        rows.append({'title': '%s failed' % run.name, 'url': url, 'meta': run.message.splitlines()[0][:120]
                     if run.message else 'No message'})
    return rows


def _members_missing_details():
    """ Active members and officers with no WPI ID, or no first name, last name or email, which card access
    requests and emails need. """
    from django.contrib.auth import get_user_model
    people = get_user_model().objects.filter(still_here(), with_role(Role.ACTIVE, Role.OFFICER)).filter(
        Q(student_id__isnull=True) | Q(first_name='') | Q(last_name='') | Q(email='')).distinct().order_by(
        'last_name', 'first_name')
    return [{'title': str(person), 'url': reverse('accounts:detail', args=[person.pk]), 'meta': 'No ' + ', '.join(
        name for name, gone in (('WPI ID', person.student_id is None), ('first name', not person.first_name),
                                ('last name', not person.last_name), ('email', not person.email)) if gone)}
            for person in people]


def build(user, now=None):
    """ Every section Home shows this user, sorted by column order. Each section's place says where it sits. """
    now = now or timezone.now()
    allowed, place = _allowed(user)
    sections = [place(section) for sections_for in (_for_members, _for_running_events, _for_treasurer, _for_projection,
                                                    _for_secretary, _for_other_officers, _for_billing, _for_clients)
                for section in sections_for(user, now, allowed)]
    sections.sort(key=lambda s: s.order)       # stable: sections with the same order keep the order above
    return sections


# Each of these gives the sections of one kind of reader, in the order Home shows them unless the admin says otherwise.
# ``allowed`` is the admin's Home sections (``_allowed``); the permission beside it is the one the section's page asks for.

def _for_members(user, now, allowed):
    if not user.is_lnl:
        return
    if allowed('checkin'):
        checkin = _checkin(user, now)
        if checkin:
            yield Section('checkin', 'Check in', rows=[checkin])
    if allowed('owed'):
        owed = _owed_after_events(user, now)
        if owed:
            yield Section('owed', 'To do after your events', **_top(owed), more_url=reverse('my:events'),
                          more_label='All your events')
    if allowed('next'):
        rows, total = _my_next_events(user, now)
        yield Section('next', 'Your next events', rows, total=total, more_url=reverse('my:events'),
                      more_label='All your events', empty="You're not on a crew for anything coming up.")
    if allowed('meeting'):
        meetings = _next_meetings(user, now)
        if meetings:
            can_open = user.has_perm('meetings.view_mtg_attendance')
            yield Section('meeting', 'Next meeting' if len(meetings) == 1 else 'Next meetings',
                          [{'meeting': m, 'url': m.get_absolute_url() if can_open else None} for m in meetings])
    if allowed('term'):
        term, counts = _this_term(user, now)
        if term is not None:
            yield Section('term', 'This term', counts=counts,
                          note='%s term, since %s %d' % (term.code, term.first.strftime('%b'), term.first.day))
    if allowed('soon'):
        events, days = _soon(user, now)
        calendar = reverse('events:calendar') if user.has_perm('events.view_events') else None
        yield Section('soon', 'Happening in the next %d days' % days, events, more_url=calendar, more_label='Calendar',
                      empty='Nothing is on in the next %d days.' % days, opens=open_chiefs(user, events))


def _for_running_events(user, now, allowed):
    """ What coming events still need: an answer, a chief, crew, door access, a payer. """
    if allowed('chief') and user.has_perm('events.can_chief_event') and user.has_perm('events.view_events'):
        from events.interest import mark_postings
        first = _first(_needs_chief(user, now))
        mark_postings(user, first['rows'])
        yield Section('chief', 'Needs a chief in the next three weeks', **first,
                      more_url=events_url('needs-chief'), more_label='Every event that needs a chief',
                      empty='Every event in the next three weeks has its chiefs.')
    if allowed('approve') and user.has_perm('events.approve_event'):
        yield Section('approve', 'Requests waiting for an answer', **_first(_awaiting_approval(user, now)),
                      more_url=events_url('requested'), more_label='Requested events', empty='No requests waiting.')
    if allowed('chief-week') and user.has_perm('events.view_events'):
        days = EventRules.load().missing_chief_days
        within = 'this week' if days == 7 else 'in the next %s' % span(days)
        from events.interest import mark_postings
        top = _top(_missing_chief_soon(user, now, days))
        mark_postings(user, top['rows'])
        yield Section('chief-week', 'Missing a chief %s' % within, **top,
                      more_url=events_url('needs-chief'), more_label='Every event that needs a chief',
                      empty='Every event %s has its chiefs.' % within)
    if allowed('crew') and user.has_perm('events.view_events'):
        from events import calls
        section = Section('crew', 'Crew wanted', **_top(_crew_wanted(user)), more_url=reverse('events:open-positions'),
                          more_label='Crew wanted', empty='No crew is wanted on coming events.')
        # The open calls' answers so far, above the rows (docs/plans/cc-interest.md, C34)
        section.calls = [(call.title, answered, reverse('events:call-answers', args=[call.pk]))
                         for call, answered in calls.answer_counts(user)]
        yield section
    if allowed('access'):
        from access.bulk import waiting
        from access.models import TempIDRequest
        counts = []
        if user.has_perm('access.change_access'):
            counts.append(('Access to send to the SAO', waiting().count(), reverse('access:requests')))
        if user.has_perm('access.approve_tempidrequest'):
            counts.append(('Temp IDs to approve', TempIDRequest.objects.filter(status=TempIDRequest.ASKED).count(),
                           reverse('access:temp-ids')))
        if counts:
            yield Section('access', 'Card access', counts=counts)
    if allowed('payers') and user.has_perm('events.view_events'):
        from events.jobs import without_payer
        events = visible_to(user, without_payer(now)).select_related('location', 'kind')
        yield Section('payers', 'No payer yet', **_first(events),
                      empty='Every event in the next %s has someone to pay for it.' % span(
                          EventRules.load().missing_payer_days))


def _for_treasurer(user, now, allowed):
    if not user.has_perm('finance.view_subledger') or not (allowed('unpaid') or allowed('year')):
        return
    from finance.activity import Prices
    from finance.calculators import billing_receivables, billing_totals
    from finance.models import current_fiscal_year, dollars
    prices = Prices()  # one set of prices for both sections
    if allowed('unpaid'):
        rows = billing_receivables(prices=prices)
        owed = sum((row['owed'] for row in rows), 0)
        yield Section('unpaid', 'Unpaid bills', **_top(rows),
                      note='%s owed, longest first' % dollars(owed) if rows else None,
                      more_url=reverse('finance:events') + '?fy=all&flag=billed_not_received&show=all',
                      more_label='Every unpaid bill', empty='Every bill is paid.')
    if allowed('year'):
        # Each event counts in the year it ran in, multi-bill shares included (finance.calculators). Received is
        # what came in against the bills, so the three add up: money beyond a bill is on the finance pages.
        year = current_fiscal_year()
        totals = billing_totals(year, prices=prices)  # the sums alone, without loading a year of events
        billed, owed = totals['billed'], totals['owed']
        url = reverse('finance:events') + '?fy=%d' % year
        yield Section('year', 'This fiscal year', note='FY%s so far' % str(year)[-2:], money=True, counts=[
            ('Billed', billed, url), ('Received against bills', billed - owed, url), ('Still owed', owed, url)])


def _for_projection(user, now, allowed):
    if user.has_perm('projection.view_filmshowing'):
        if allowed('film-details'):
            yield Section('film-details', 'Films needing details', **_top(_films_needing_details(user, now)),
                          more_url=reverse('projection:film-showings'), more_label='Film showings',
                          empty='Every coming film has its title, poster, year, runtime and rating.')
        if allowed('unadvertised'):
            rows = _not_advertised(user, now)
            if rows:
                yield Section('unadvertised', 'Not on the films page yet', **_top(rows),
                              more_url=reverse('projection:film-showings'), more_label='Film showings')
    if user.has_perm('events.view_events'):
        if allowed('projectionists'):
            from events.interest import mark_postings
            top = _top(_projectionists_needed(user, now))
            mark_postings(user, [row['event'] for row in top['rows']])
            yield Section('projectionists', 'Projectionists needed in the next three weeks',
                          **top, more_url=reverse('events:open-positions'),
                          more_label='Crew wanted', empty='Every film in the next three weeks has its crew.')
        if allowed('film-week'):
            films = _first(_film_nights_this_week(user, now))
            yield Section('film-week', 'Film nights this week', **films, empty='No films this week.',
                          opens=open_chiefs(user, films['rows']))


def _for_secretary(user, now, allowed):
    notices, unattended, no_minutes = _secretarys_meetings(now)
    if allowed('notices') and user.has_perm('meetings.send_mtg_notice'):
        yield Section('notices', 'Meeting notices to write', notices, empty='Every meeting this week has its notice.')
    if user.has_perm('meetings.edit_mtg'):
        if allowed('attendance'):
            yield Section('attendance', 'Attendance to record', unattended, more_url=reverse('meetings:list'),
                          more_label='Meetings', empty='Every meeting in the last 30 days has its attendance.')
        if allowed('minutes'):
            yield Section('minutes', 'Minutes to write', no_minutes, more_url=reverse('meetings:list'),
                          more_label='Meetings', empty='Every meeting in the last 30 days has its minutes.')
    if allowed('membership') and user.has_perm('accounts.change_membership'):
        from accounts.membership import membership_changes
        changes = membership_changes()
        level = changes['rules'].activation_level
        url = reverse('accounts:secretary_dashboard')
        yield Section('membership', 'Active status changes', note='Suggested on the Membership page', counts=[
            (label, len(changes[key]), url) for label, key in (
                ('To activate', 'members_to_activate'),
                *([('Waiting on %s' % level.name_long, 'members_waiting_on_pit')] if level else []),
                ('Missing a required category', 'members_missing_categories'),
                ('To deactivate', 'members_to_deactivate'), ('To associate', 'members_to_associate'),
                ('On Away', 'members_on_away'))])


def _for_other_officers(user, now, allowed):
    """ The Advisor's, the Webmaster's, the trainers' and the Repeater Manager's. """
    if allowed('put-in') and user.has_perm('access.put_in_tempidrequest'):
        yield Section('put-in', "Temp IDs to put in", **_top(_temp_ids_to_put_in()), more_url=reverse('access:temp-ids'),
                      more_label='Temp IDs', empty="No temp ID is waiting to be put into WPI's system.")
    if allowed('trainings') and user.has_perm('members.view_training'):
        yield Section('trainings', 'Trainings expiring in the next month', **_top(_trainings_expiring(now)),
                      more_url=reverse('members:training:list'), more_label='Trainings',
                      empty="No active member's training runs out in the next month.")
    if allowed('jobs') and user.has_perm('data.view_jobrun'):
        yield Section('jobs', 'Scheduled jobs', _job_problems(now), empty='Every scheduled job is running as it should.')
    if allowed('member-details') and user.has_perm('accounts.view_member'):
        yield Section('member-details', 'Members missing details', **_top(_members_missing_details()),
                      empty='Every active member and officer has a WPI ID, name and email.')
    if allowed('radios') and user.has_perm('accounts.edit_mdc'):
        from accounts import radios
        from accounts.models import Radio
        from accounts.mdc import not_agreed, shared_mdcs, waiting_for_mdc
        checkout, ids = reverse('accounts:radio-checkout'), reverse('accounts:mdc')
        yield Section('radios', 'Radios', counts=[
            ("Members' radios to approve", radios.waiting().count(), reverse('accounts:radio-requests')),
            ('Out of the charger', Radio.objects.filter(holder__isnull=False).count(), checkout),
            ('Missing from the charger', len(radios.flagged()), checkout),
            ('Radio IDs two share', len(shared_mdcs()), ids),
            ('Agreed, waiting for a radio ID', waiting_for_mdc().count(), ids),
            ("Haven't agreed to the guidelines", not_agreed().count(), ids),
        ])


def _for_billing(user, now, allowed):
    if not allowed('money'):
        return
    counts = []
    if user.has_perm('events.review_event'):
        n = visible_to(user, LISTS['pending-review'].events()).count()
        counts.append(('Waiting for billing review', n, events_url('pending-review')))
    if user.has_perm('events.bill_event'):
        from finance.billing import CREATE_ISD, READY, billing_items, by_stage
        from finance.views.billing import billing_url
        stages = by_stage(billing_items(user))
        counts.append(('Ready to bill', len(stages[READY]), billing_url(READY)))
        counts.append(('ISDs to create', len(stages[CREATE_ISD]), billing_url(CREATE_ISD)))
        # Closing paid events is tidying up, not a task waiting on someone, and
        # years of it make a number that means nothing at a glance. It stays on
        # the Billing page's Paid tab.
    if user.has_perms(('finance.view_subledger', 'finance.edit_subledger')):     # what the Queue tab asks
        from finance.models import WorkdayTransaction
        counts.append(('Workday lines to settle', WorkdayTransaction.objects.unreconciled().count(),
                       reverse('finance:queue')))
    if counts:
        yield Section('money', 'Billing and money', counts=counts)


def _for_clients(user, now, allowed):
    if allowed('requests') and not user.is_lnl:
        theirs = Q(contact=user) | Q(org__user_in_charge=user) | Q(org__associated_users=user)
        requests = with_bills(BaseEvent.objects.filter(theirs, NOT_OFF, datetime_end__gte=now)).distinct()\
            .select_related('location').order_by('datetime_start')
        yield Section('requests', 'Your upcoming requests', requests[:10], total=requests.count(),
                      more_url=reverse('my:workorders'), more_label='My workorders',
                      empty='You have no upcoming events with LNL.')
