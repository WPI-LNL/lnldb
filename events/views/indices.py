"""Home (``admin``, the first page after login) and the survey dashboard.

Home is built from sections in ``events/home.py``; this view only sends a new member to the welcome page first.
"""
import datetime

from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q, prefetch_related_objects
from django.http import HttpResponseRedirect
from django.shortcuts import render, reverse
from django.utils import timezone

from events import calls, surveys
from events.charts import SurveyChart
from data.models import QuickLink
from events import home
from events.models import BaseEvent, SurveyQuestion
from events.states import OVER
from events.visibility import visible_to
from helpers.challenges import missing_roles


@login_required
def admin(request):
    """Home, the first page after login.

    A new LNL member who hasn't been onboarded is sent to the new-member welcome page on the first visit after each
    login, until they finish. The minute test below stops it repeating within one session. The page leads to the
    profile wizard (``accounts/onboarding.py``).
    """
    context = {}
    prefetch_related_objects([request.user], 'groups')  # asked about below, and by the menus, again and again

    if not request.user.last_login:
        request.user.last_login = timezone.now()
        request.user.save()
    if request.user.is_lnl and not request.user.onboarded and \
            request.user.last_login > timezone.now() + datetime.timedelta(minutes=-1):
        request.user.last_login = timezone.now() + datetime.timedelta(minutes=-1)
        request.user.save()
        return HttpResponseRedirect(reverse("accounts:new-member"))

    # What this person can act on: see events/home.py for who sees what, and why,
    # and the admin's Home sections (data.HomeSection) for what is switched off or limited.
    sections = home.build(request.user, timezone.now())
    for place in ('banner', 'role', 'main', 'side', 'foot'):
        context[place] = [s for s in sections if s.place == place]
    # One block per role at the top: the officer position's first, then each role group's (data.HomeSection)
    position = home.position_of(request.user)
    blocks = [(position.title if position else '', [s for s in context['role'] if s.block is None])]
    for name in sorted({s.block for s in context['role'] if s.block}):
        blocks.append((name, [s for s in context['role'] if s.block == name]))
    context['roles'] = [(title, chunk) for title, chunk in blocks if chunk]
    context['quick_links'] = QuickLink.objects.visible_to(request.user)
    # Asked on every visit until they agree or choose Not now (docs/plans/radios.md, R17)
    context['ask_repeater'] = request.user.is_lnl and request.user.repeater_agreement == ''
    context['open_calls'] = calls.waiting(request.user)  # crew chief calls they may answer and haven't (C22)

    context['missing_roles'] = missing_roles() if request.user.is_superuser else []

    return render(request, 'admin.html', context)


@login_required
@permission_required('events.view_posteventsurveyresults', raise_exception=True)
def survey_dashboard(request):
    """ Dashboard for post-event survey results, over the events the person can see """
    now = timezone.now()
    eligible = visible_to(request.user, BaseEvent.objects.filter(
        state__in=OVER, kind__counts_in_stats=True, kind__client_facing=True, kind__priced_by_gear=False, lnl_own=False,
        datetime_start__gte=now - datetime.timedelta(days=365), datetime_end__lt=now))
    events = list(eligible.filter(Q(surveys__isnull=False) | Q(survey_responses__isnull=False)).distinct())
    questions = list(SurveyQuestion.objects.all())  # read once for the scores and for all four charts
    answers = surveys.ratings(events, questions)
    scores = [(event, surveys.composites(answers[event.pk])) for event in events]
    # The rate is out of the events whose client is asked (surveys.asked), and any other that was answered anyway. A
    # group with one survey is asked once, whichever of its events it is answered on.
    unanswered = surveys.asked(eligible).exclude(pk__in=[event.pk for event in events])
    answered_groups = {event.group_id for event in events if event.group_id}
    asked = (unanswered.exclude(group__one_survey=True).count() + len(events)
             + len(set(unanswered.filter(group__one_survey=True).values_list('group', flat=True)) - answered_groups))
    return render(request, 'survey_dashboard.html', {
        'num_eligible_events': asked, 'num_events': len(events),
        'response_rate': len(events) / asked * 100 if asked else 0, 'survey_composites': scores, 'events': events,
        'areas': [{'label': label, 'chart': SurveyChart(area, events, answers, questions),
                   'average': surveys.average([s[area] for _, s in scores if s[area] is not None])}
                  for area, label in SurveyQuestion.Area.choices]})
