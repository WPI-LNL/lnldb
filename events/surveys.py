"""The survey a client gets after an event: who may answer it, what it asks, and what the answers come to.

A group with ``one_survey`` (the default) has one survey for all its events instead (G5 to G8 in
``docs/plans/group-tabs.md``): each requester of its events is sent one, once the last is over, and the answers are kept
on its last event, marked with the group, so the dashboard and the event pages count it once. The ``group_*``
functions below are its rules.

The questions are rows (``SurveyQuestion``), edited in the admin. A rating counts toward the one of the dashboard's four
scores (VP, crew, price list, LNL) that its ``area`` names, or toward none, on the scale it was answered on, 0 to 4.
Answers from before questions were rows are in ``PostEventSurvey``, one column per question. A question that carries on
an old one names its column, so both count together here and nothing had to be copied.
"""
import datetime
from collections import defaultdict

from django.core.signing import Signer
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from events.models import (Event2019, EventGroup, EventRules, Position, PostEventSurvey, SurveyAnswer, SurveyQuestion, SurveyResponse,
                           has_row)
from events.states import OFF, OVER


def send_since():
    """The survey of an event that ended before this is no longer sent."""
    return timezone.now() - datetime.timedelta(days=EventRules.load().survey_send_days)


def key_for(event):
    """The part of the survey's link that says it came from the email. It never runs out by itself: the survey closes
    instead (``is_open``)."""
    return Signer(salt='events.survey').signature(str(event.pk))


def may_answer(user, event, key=''):
    """The requester and the client's people can answer, and anyone signed in who has the emailed link, since the
    requester may pass it on to whoever ran the event."""
    if key and constant_time_compare(key, key_for(event)):
        return True
    return event.contact_id == user.pk or event.org.filter(
        Q(user_in_charge=user) | Q(associated_users=user)).exists()


def may_see_results(user, event):
    """Officers with the permission see every event's answers, and a crew chief sees their own events'."""
    return user.has_perm('events.view_posteventsurveyresults') or has_row(
        event.positions, tier=Position.CHIEF, person_id=user.pk)


def is_open(event, now=None):
    """Whether the survey still takes answers: once the event is over, for ``EventRules.survey_open_days``."""
    return event.state in OVER and (now or timezone.now()) - event.datetime_end \
        < datetime.timedelta(days=EventRules.load().survey_open_days)


def has_answered(user, event):
    """Whether they answered already, on this survey or the one before it."""
    return SurveyResponse.objects.filter(event=event, person=user).exists() \
        or PostEventSurvey.objects.filter(event=event, person=user).exists()


def answered(event):
    """Whether anyone has answered, on this survey or the one before it."""
    return SurveyResponse.objects.filter(event=event).exists() or PostEventSurvey.objects.filter(event=event).exists()


def questions_for(event):
    """The questions to ask about this event. One about a kind of service is only asked if it was booked, and one about
    the price is left out for a client who pays nothing."""
    categories = {category.pk for category in event.categories}
    free = event.lnl_own or not event.kind.billable or event.cost_total == 0
    return [question for question in SurveyQuestion.objects.filter(active=True)
            if (question.category_id is None or question.category_id in categories)
            and not (free and question.skip_if_free)]


def due():
    """The events whose survey should go out now. Only an event that has just happened: an old one whose box was never
    unticked would only puzzle its client. A rental of LNL's gear (a kind priced item by item) gets none: there was no
    crew or show to rate."""
    return asked(Event2019.objects.filter(
        state__in=OVER, survey_sent=False, lnl_own=False, kind__client_facing=True, kind__priced_by_gear=False,
        datetime_end__gte=send_since(), datetime_end__lt=timezone.now(), contact__is_active=True)
        .exclude(group__one_survey=True).exclude(group__survey_sent=True)).select_related('contact')


def asked(events):
    """Those of some events whose requester is asked: the Send survey box is on, there is a requester with an email
    address, and it wasn't canceled with its costs billed. ``due`` and the Surveys page's response rate both ask this."""
    return events.filter(pk__in=Event2019.objects.filter(
        send_survey=True, costs_billed=False, contact__isnull=False).exclude(contact__email=''))


def plan(event):
    """What the event page says of an event's survey: "Sent", "Will be sent" or why it won't be. "Will be sent" only
    while ``due`` can still pick the event up, so the two keep the same rule: it wasn't called off, its requester has
    an email address, and it didn't end too long ago."""
    if not isinstance(event, Event2019):
        return "Will not be sent"
    if event.survey_sent:
        return "Sent"
    if event.group_id and event.group.one_survey:
        return "Asked with its group" if event.group.survey_sent else "Will be asked with its group"
    # The kind is read only once the survey is known to be switched on, so an event loaded without it asks no more
    if not (event.send_survey and event.kind.client_facing and not event.kind.priced_by_gear and not event.lnl_own
            and not event.cancelled and event.datetime_end >= send_since()):
        return "Will not be sent"
    if not (event.contact and event.contact.email):
        return "Will not be sent: the requester has no email address"
    if not event.contact.is_active:
        return "Will not be sent: the requester's account is deactivated"
    return "Will be sent"


def ratings(events, questions=None, old=None):
    """``{event id: {question: [scores]}}`` for some events, old answers included. "Not applicable" is left out.
    ``questions`` are every question and ``old`` the events' ``PostEventSurvey`` rows, from a page that has read them
    already."""
    ids = [event.pk for event in events]
    found = defaultdict(lambda: defaultdict(list))
    questions = list(SurveyQuestion.objects.all()) if questions is None else questions
    by_id = {question.pk: question for question in questions}
    for event, question, score in (SurveyAnswer.objects.filter(response__event__in=ids, score__gte=0)
                                   .values_list('response__event', 'question', 'score')):
        found[event][by_id[question]].append(score)
    for row in PostEventSurvey.objects.filter(event__in=ids) if old is None else old:
        for question, score in _old_scores(row, questions):
            found[row.event_id][question].append(score)
    return found


def _old_scores(row, questions):
    """``(question, score)`` for each rating an old ``PostEventSurvey`` row has, "Not applicable" left out."""
    for question in questions:
        if question.old_field and question.is_rating:
            score = getattr(row, question.old_field)
            if score is not None and score >= 0:
                yield question, score


def average(scores):
    """None when there are no scores, so nobody reads that as a zero."""
    return sum(scores) / len(scores) if scores else None


def composites(by_question):
    """The four scores for one event: each the average of its questions' averages. None for one nobody rated."""
    areas = defaultdict(list)
    for question, scores in by_question.items():
        if question.area and scores:
            areas[question.area].append(average(scores))
    return {area: average(areas[area]) for area in SurveyQuestion.Area.values}


def results(event):
    """Everything the event page shows about an event's survey, or None if nobody has answered."""
    return _results(list(SurveyResponse.objects.filter(event=event).select_related('person')),
                    list(PostEventSurvey.objects.filter(event=event).select_related('person')))


def _results(new, old):
    """What a Survey tab shows from some responses (``new``) and old survey rows (``old``), or None if there are none."""
    if not old and not new:
        return None
    questions = list(SurveyQuestion.objects.all())
    by_question = defaultdict(list)
    for question_id, score in SurveyAnswer.objects.filter(response__in=new, score__gte=0).values_list('question', 'score'):
        by_question[question_id].append(score)
    by_question = {question: by_question[question.pk] for question in questions if by_question[question.pk]}
    for row in old:
        for question, score in _old_scores(row, questions):
            by_question.setdefault(question, []).append(score)
    return {
        'people': [row.person for row in (*old, *new)],
        'composites': composites(by_question),
        'ratings': [{'question': question, 'average': average(by_question.get(question, [])),
                     'count': len(by_question.get(question, []))}
                    for question in questions
                    if question.is_rating and (question.active or by_question.get(question))],
        'written': _written(new, old, questions),
    }


def _written(new, old, questions):
    """``(question, what people wrote)`` for each question that isn't a rating, the ``old`` survey's answers included."""
    found, typed = [], defaultdict(list)
    for question_id, text in SurveyAnswer.objects.filter(response__in=new).exclude(text='').values_list(
            'question', 'text'):
        typed[question_id].append(text)
    for question in questions:
        if question.is_rating:
            continue
        words = typed[question.pk] + (_old_words(question.old_field, old) if question.old_field else [])
        if words or question.active:
            found.append((question, words))
    return found


def _old_words(column, old):
    """What people wrote in one column of the ``old`` survey's rows, a choice as its words."""
    choices = dict(PostEventSurvey._meta.get_field(column).choices or ())
    return [choices.get(value, value) for value in (getattr(row, column) for row in old) if value not in (None, '')]


# --- One survey for a group -----------------------------------------------------------------------------------------

def group_key_for(group):
    """The part of a group survey's link that says it came from the email."""
    return Signer(salt='events.group-survey').signature(str(group.pk))


def surveyed(group):
    """The group's events its survey is about: those not called off, in time order."""
    return sorted((event for event in group.events.all() if event.state not in OFF), key=lambda event: event.datetime_end)


def filed_on(group):
    """The event a group's answers are kept on: its last one not called off, or None."""
    events = surveyed(group)
    return events[-1] if events else None


def group_recipients(group):
    """Who is sent the group's survey: each different requester ``asked`` would ask about one of its events, active, but
    not one already sent a survey about one of its events (G8)."""
    events = Event2019.objects.filter(group=group, lnl_own=False, kind__client_facing=True, kind__priced_by_gear=False,
                                      contact__is_active=True).exclude(state__in=OFF)
    already = set(Event2019.objects.filter(group=group, survey_sent=True).values_list('contact', flat=True))
    people = {event.contact for event in asked(events).select_related('contact') if event.contact_id not in already}
    return sorted(people, key=lambda person: person.pk)


def group_due():
    """The groups whose one survey should go out now: every event is over or called off, and the last ended within the
    send window, as for an event (``due``)."""
    found = []
    for group in EventGroup.objects.filter(one_survey=True, survey_sent=False,
                                           events__datetime_end__gte=send_since()).distinct():
        events = list(group.events.all())
        last = filed_on(group)
        if last is None or any(event.state not in (*OVER, *OFF) for event in events):
            continue
        if send_since() <= last.datetime_end < timezone.now() and group_recipients(group):
            found.append(group)
    return found


def may_answer_group(user, group, key=''):
    """The requesters and the clients' people of its events, and anyone signed in with the emailed link."""
    if key and constant_time_compare(key, group_key_for(group)):
        return True
    return any(may_answer(user, event) for event in surveyed(group))


def group_is_open(group, now=None):
    """Whether the group's survey still takes answers: once all its events are over, for as long as an event's would."""
    last = filed_on(group)
    return last is not None and all(event.state in OVER for event in surveyed(group)) and is_open(last, now)


def group_has_answered(user, group):
    return SurveyResponse.objects.filter(group=group, person=user).exists()


def group_questions(group):
    """Its events' questions together: one about a kind of service if any of them booked it, and the price question
    unless every one was free."""
    asked_ids = set()
    for event in surveyed(group):
        asked_ids |= {question.pk for question in questions_for(event)}
    return [question for question in SurveyQuestion.objects.filter(active=True) if question.pk in asked_ids]


def group_plan(group):
    """What the group's Survey tab says of its one survey."""
    if group.survey_sent:
        return "Sent to its requesters."
    if not group_recipients(group):
        return "Will not be sent: none of its events has a requester to ask."
    return "Will be sent to each of its requesters once its last event is over."


def may_see_group_results(user, group):
    """Officers with the permission, and a crew chief on the group's crew."""
    return user.has_perm('events.view_posteventsurveyresults') or group.positions.filter(
        tier=Position.CHIEF, person_id=user.pk).exists()


def group_results(group):
    """What the group's Survey tab shows, or None if nobody has answered its one survey."""
    return _results(list(SurveyResponse.objects.filter(group=group).select_related('person')), [])
