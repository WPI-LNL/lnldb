"""The front pages: the public landing page, Home (``admin``, after login), and the survey dashboard.

Home is built from sections in ``events/home.py``; this view only sends new members through onboarding first.
"""
import datetime
import os

from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render, reverse
from django.utils import timezone

from events import surveys
from events.charts import SurveyChart
from data.models import QuickLink
from events import home
from events.models import BaseEvent, SurveyQuestion
from events.states import OVER
from helpers.challenges import is_officer
from pages.models import OnboardingScreen, OnboardingRecord


def index(request):
    """The public landing page."""
    context = {}

    is_off = is_officer(request.user)
    context['is_officer'] = is_off
    return render(request, 'index.html', context)


@login_required
def admin(request, msg=None):
    """Home, the first page after login.

    A new LNL member who hasn't been onboarded is sent to the new-member page first (on their first visit only), then
    through each onboarding screen meant for them that they haven't seen yet. Each screen links back here, and the
    referring address says which screen to mark as seen.
    """
    context = {'msg': msg}

    referer = request.META.get('HTTP_REFERER', '')
    if not request.user.last_login:
        request.user.last_login = timezone.now()
        request.user.save()
    if request.user.is_lnl and not request.user.onboarded and \
            request.user.last_login > timezone.now() + timezone.timedelta(minutes=-1):
        request.user.last_login = timezone.now() + timezone.timedelta(minutes=-1)
        request.user.save()
        return HttpResponseRedirect(reverse("pages:new-member"))
    visited, created = OnboardingRecord.objects.get_or_create(user=request.user)
    prev_page = referer.replace('/', '').split('onboarding')
    try:
        prev_screen = OnboardingScreen.objects.filter(slug=prev_page[1]).first()
        if prev_screen:
            visited.screens.add(prev_screen)
    except IndexError:
        pass
    screens = OnboardingScreen.objects.filter(Q(users__in=[request.user]) | Q(groups__in=request.user.groups.all()))\
        .exclude(id__in=visited.screens.all())
    next_screen = screens.first()
    if next_screen:
        return HttpResponseRedirect(reverse('pages:onboarding-screen', args=[next_screen.slug]))

    # What this person can act on: see events/home.py for who sees what, and why,
    # and the admin's Home sections (data.HomeSection) for what is switched off or limited.
    sections = home.build(request.user, timezone.now())
    for place in ('banner', 'main', 'side', 'foot'):
        context[place] = [s for s in sections if s.place == place]
    context['quick_links'] = QuickLink.objects.visible_to(request.user)

    return render(request, 'admin.html', context)


@login_required
@permission_required('events.event_view_granular', raise_exception=True)
def dbg_land(request):
    """Debug page: the request's headers, for people with ``events.event_view_granular``."""
    context = {}
    context['env'] = os.environ
    context['meta'] = request.META
    return HttpResponse("<pre>-%s</pre>" % request.META.items())


@login_required
@permission_required('events.view_posteventsurveyresults', raise_exception=True)
def survey_dashboard(request):
    """ Dashboard for post-event survey results """
    now = timezone.now()
    eligible = BaseEvent.objects.filter(
        state__in=OVER, kind__counts_in_stats=True, kind__client_facing=True, kind__priced_by_gear=False, lnl_own=False,
        datetime_start__gte=now - datetime.timedelta(days=365), datetime_end__lt=now)
    events = list(eligible.filter(Q(surveys__isnull=False) | Q(survey_responses__isnull=False)).distinct())
    answers = surveys.ratings(events)
    scores = [(event, surveys.composites(answers[event.pk])) for event in events]
    asked = eligible.count()
    return render(request, 'survey_dashboard.html', {
        'num_eligible_events': asked, 'num_events': len(events),
        'response_rate': len(events) / asked * 100 if asked else 0, 'survey_composites': scores,
        'areas': [{'label': label, 'chart': SurveyChart(area, events, answers),
                   'average': surveys.average([s[area] for _, s in scores if s[area] is not None])}
                  for area, label in SurveyQuestion.Area.choices]})
