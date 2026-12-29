"""devdata's clients, price list and events (``data/devdata.py``). The prices are invented: the real price list is
never committed."""
from datetime import time, timedelta
from decimal import Decimal

from data.devdata import MARKER
from events.models import (CalendarFollow, CallAnswer, CallChoice, CallOption, CallQuestion, CallReply, Category,
                           CCReport, ClientCategory, CrewCall, CrewInvite, CrewNote, CrewSignup, Discount,
                           DiscountPrice, Event2019, EventDiscount, EventFee, EventGroup, EventKind, EventLocation,
                           EventOccurrence, Extra, ExtraInstance, ExtraPrice, Fee, FeePrice, Hours, Location,
                           LocationRole, OfficeHour, OptionAnswer, OrgBillingVerificationEvent, Organization, Position,
                           PositionInterest, PostEventSurvey, Pricelist, Program, PullItem, Rental, ReportReminder,
                           Service, ServiceAnswer, ServiceInstance, ServicePrice, ServicePrompt, SlideDeck,
                           StatusChange, SurveyAnswer, SurveyQuestion, SurveyResponse, Term)
from events.states import AGREED, OVER, State

PRICELIST = 'Sample prices'

#: Invented clients: name, client category, and the Workday fund a student organization pays from.
CLIENTS = (
    ('Sample Theater Guild', 'WPI Student Organization', 810),
    ('Sample Robotics Club', 'WPI Student Organization', 810),
    ('Sample Admissions Office', 'WPI Department', None),
    ('Sample Arts Council', 'External', None),
)

#: Invented events, one or more in every status: name, status, days from today, client, kind's purpose (the default
#: kind when empty), and the categories of the services booked.
EVENTS = (
    ('Sample Career Fair', State.EXPECTED, 45, 'Sample Admissions Office', '', ('Sound',)),
    ('Sample Spring Concert', State.REQUESTED, 21, 'Sample Theater Guild', '', ('Lighting', 'Sound')),
    ('Sample Robotics Showcase', State.ACCEPTED, 14, 'Sample Robotics Club', '', ('Sound',)),
    ('Sample Dance Showcase', State.CONFIRMED, 7, 'Sample Theater Guild', '', ('Lighting', 'Sound')),
    ('Sample Movie Night', State.CONFIRMED, 3, 'Sample Robotics Club', EventKind.Purpose.FILM, ('Projection',)),
    ('Sample Comedy Night', State.HAPPENED, -3, 'Sample Theater Guild', '', ('Sound',)),
    ('Sample Charity Gala', State.REVIEWED, -20, 'Sample Arts Council', '', ('Lighting', 'Sound')),
    ('Sample Fall Concert', State.CLOSED, -60, 'Sample Theater Guild', '', ('Lighting', 'Sound')),
    ('Sample Open House', State.CLOSED, -90, 'Sample Admissions Office', '', ('Sound',)),
    ('Sample Lecture Series', State.CANCELLED, 10, 'Sample Admissions Office', '', ('Sound',)),
    ('Sample Poetry Slam', State.DECLINED, -30, 'Sample Arts Council', '', ('Sound',)),
    ('Sample Lighting Test', State.HAPPENED, -1, None, EventKind.Purpose.TEST, ('Lighting',)),
)


def price_list():
    """The sample price list, made the default: every service, extra, fee and discount at an invented price."""
    pricelist, _ = Pricelist.objects.get_or_create(name=PRICELIST, defaults={'is_default_pricelist': True})
    for number, service in enumerate(Service.objects.order_by('pk')):
        ServicePrice.objects.get_or_create(service=service, pricelist=pricelist,
                                           defaults={'cost': Decimal(25 * (1 + number % 8))})
    for number, extra in enumerate(Extra.objects.order_by('pk')):
        ExtraPrice.objects.get_or_create(extra=extra, pricelist=pricelist,
                                         defaults={'cost': Decimal(5 * (1 + number % 6))})
    for number, fee in enumerate(Fee.objects.order_by('pk')):
        FeePrice.objects.get_or_create(fee=fee, pricelist=pricelist, defaults={'percent': Decimal(10 + 5 * number)})
    for number, discount in enumerate(Discount.objects.order_by('pk')):
        DiscountPrice.objects.get_or_create(discount=discount, pricelist=pricelist,
                                            defaults={'percent': Decimal(10 + 5 * number)})
    return pricelist


def clients(made):
    """The invented clients, by name, with the sample client's contact in charge."""
    contact = made.people['client']
    found = {}
    for name, category, fund in CLIENTS:
        found[name], _ = Organization.objects.get_or_create(name=name, defaults=dict(
            phone='508-555-0100', exec_email='%s@example.com' % name.lower().replace(' ', '-'), user_in_charge=contact,
            category=ClientCategory.objects.filter(name=category).first(), workday_fund=fund, notes=MARKER))
        found[name].associated_users.add(contact)
    return found


def event(made, name, state, days, client, purpose, categories, pricelist, location):
    """One invented event, with a service of each category, a crew chief and a crew member, and how it got its status.
    An event already there is left as it is."""
    found = Event2019.objects.filter(event_name=name).first()
    if found:
        return found
    kind = EventKind.for_purpose(purpose or EventKind.Purpose.DEFAULT)
    happened = state in (State.HAPPENED, State.REVIEWED, State.CLOSED)
    event = Event2019(
        event_name=name, kind=kind, state=state, location=location, submitted_ip='127.0.0.1',
        submitted_by=made.people['client'] if client else made.people['officer'],
        contact=made.people['client'] if client else None, lnl_contact=made.people['officer'],
        datetime_setup_complete=made.at(days, 18), datetime_start=made.at(days, 19), datetime_end=made.at(days, 21),
        description='An invented event for developing on.', internal_notes=MARKER, pricelist=pricelist,
        billing_org=client, costs_billed=state == State.CLOSED and happened,
        cancelled_reason='The client called it off.' if state == State.CANCELLED else None,
        workday_fund=client.workday_fund if client else None)
    if state in AGREED:
        event.publish()
    event.save()
    if client:
        event.org.add(client)
    for category in categories:
        service = Service.objects.filter(category__name=category, enabled_event2019=True).order_by('pk').first()
        if service:
            ServiceInstance.objects.create(event=event, service=service, detail='As usual.')
    department = Category.objects.filter(name=categories[0]).first()
    chief = made.people['projectionist'] if purpose == EventKind.Purpose.FILM else made.people['active']
    for person, tier in ((chief, Position.CHIEF), (made.people['officer'], Position.ASSIGNED)):
        position = Position.objects.create(event=event, person=person, tier=tier, call_time=event.datetime_setup_complete)
        if department:
            position.areas.create(category=department, is_lead=tier == Position.CHIEF)
    StatusChange.objects.create(event=event, to_state=State.REQUESTED, by=event.submitted_by,
                                at=made.at(min(days, 0) - 30))
    if state != State.REQUESTED:
        StatusChange.objects.create(event=event, from_state=State.REQUESTED, to_state=state,
                                    by=made.people['officer'], at=made.at(min(days, 0) - 1))
    return event


def make(made):
    pricelist = price_list()
    made.clients = clients(made)
    location = Location.objects.filter(show_in_wo_form=True).order_by('building__name', 'name').first()
    if location is None:
        from events.models import Building
        building, _ = Building.objects.get_or_create(name='Sample Hall', shortname='SH')
        location, _ = Location.objects.get_or_create(name='Sample Hall Stage', building=building)
    made.events = {name: event(made, name, state, days, made.clients.get(client), purpose, categories, pricelist,
                               location)
                   for name, state, days, client, purpose, categories in EVENTS}
    series(made, location)
    for found in made.events.values():
        details(made, found, location)
        if found.state in OVER:
            afterwards(made, found)
    crew_call(made)
    office_hours(made, location)
    for client in made.clients.values():
        if not client.verifications.exists():
            OrgBillingVerificationEvent.objects.create(org=client, date=made.today - timedelta(days=30),
                                                       verified_by=made.people['officer'], note='Fund checked.')
    SlideDeck.objects.get_or_create(title='Sample general meeting slides',
                                    defaults={'made_by': made.people['officer'], 'shared': True})


def series(made, location):
    """A program with a group of two of the events, which share a payer and one survey."""
    program, _ = Program.objects.get_or_create(name='Sample Concert Season', defaults=dict(
        lnl_contact=made.people['officer'], default_payer=made.clients['Sample Theater Guild'], notes=MARKER))
    group, _ = EventGroup.objects.get_or_create(name='Sample Concert Series', defaults=dict(
        program=program, payer=made.clients['Sample Theater Guild'], location=location, notes=MARKER))
    for name in ('Sample Spring Concert', 'Sample Fall Concert'):
        found = made.events[name]
        if found.group_id is None:
            found.group, found.program = group, program
            found.save()


def details(made, event, location):
    """What any event has: a rehearsal, a rain plan, gear, a fee and a discount, a service's answer, a crew note, and
    for one still to come, a sign-up, an interest in its crew chief row, a follow and a calendar invite."""
    if event.occurrences.exists():
        return
    EventOccurrence.objects.create(event=event, name='Rehearsal', start=event.datetime_start - timedelta(days=1),
                                   end=event.datetime_start - timedelta(days=1, hours=-2), location=location)
    role = LocationRole.objects.order_by('pk').first()
    rain = Location.objects.filter(show_in_wo_form=True).exclude(pk=location.pk).order_by('pk').first()
    if role and rain:
        EventLocation.objects.create(event=event, location=rain, role=role)
    extra = Extra.objects.order_by('pk').first()
    if extra:
        ExtraInstance.objects.create(event=event, extra=extra, quant=2)
    Rental.objects.create(event=event, name='Hired haze machine', cost=Decimal(80))
    PullItem.objects.create(event=event, item='Speaker stands', quantity=2, source=location)
    fee, discount = Fee.objects.order_by('pk').first(), Discount.objects.order_by('pk').first()
    if fee:
        EventFee.objects.create(event=event, fee=fee)
    if discount:
        EventDiscount.objects.create(event=event, discount=discount)
    line = ServiceInstance.objects.filter(event=event).order_by('pk').first()
    if line:
        prompt, _ = ServicePrompt.objects.get_or_create(service=line.service, question='How many performers?')
        ServiceAnswer.objects.create(line=line, prompt=prompt, text='About ten.')
    CrewNote.objects.create(event=event, author=made.people['officer'], text='Load in through the side door.')
    if event.state in AGREED and event.datetime_start > made.at(0):
        person = made.people['associate']
        CrewSignup.objects.create(event=event, person=person, note='Happy to help with load out.')
        CalendarFollow.objects.create(person=person, event=event)
        chief = event.positions.filter(tier=Position.CHIEF).first()
        if chief:
            PositionInterest.objects.create(position=chief, person=made.people['officer'], note='If nobody else can.')
            CrewInvite.objects.create(person=chief.person, event=event, uid='devdata-%d@lnldb' % event.pk,
                                      summary=event.event_name, start=event.datetime_setup_complete,
                                      end=event.datetime_end, sent='devdata')


def afterwards(made, event):
    """What an event that happened has: hours, the crew chief's report or a reminder for one, and on a closed one the
    client's survey."""
    if Hours.objects.filter(event=event).exists():
        return
    for position in event.positions.all():
        area = position.areas.first()
        Hours.objects.create(event=event, user=position.person, position=position, hours=Decimal(4),
                             category=area.category if area else None, typed_by=made.people['officer'])
    chief = event.positions.filter(tier=Position.CHIEF).first()
    if chief and event.state == State.HAPPENED:
        ReportReminder.objects.create(event=event, crew_chief=chief.person)
    elif chief:
        report = CCReport.objects.create(event=event, crew_chief=chief.person,
                                         report='Everything went to plan. One cable needs replacing.')
        area = chief.areas.first()
        if area:
            report.for_service_cat.add(area.category)
    if event.state == State.CLOSED and event.contact_id:
        response = SurveyResponse.objects.create(event=event, person=event.contact)
        for question in SurveyQuestion.objects.all():
            rated = question.type in (SurveyQuestion.Type.RATING, SurveyQuestion.Type.AGREEMENT)
            SurveyAnswer.objects.create(response=response, question=question, score=3 if rated else None,
                                        text='' if rated else 'The crew was great.')
        PostEventSurvey.objects.create(
            event=event, person=event.contact, services_quality=3, lighting_quality=3, sound_quality=4,
            work_order_method=1, communication_responsiveness=4, pricelist_ux=2, setup_on_time=4,
            crew_respectfulness=4, price_appropriate=3, customer_would_return=4, comments='We will be back.')


def crew_call(made):
    """An open call for crew chief interest over the events still to come, answered by the sample Active member."""
    call, created = CrewCall.objects.get_or_create(title='Sample crew chief call', defaults=dict(
        intro='Say which of these you would chief.', status='open', closes=made.at(5), made_by=made.people['officer']))
    if not created:
        return
    answer = CallAnswer.objects.create(call=call, person=made.people['active'])
    for question in CallQuestion.objects.filter(active=True):
        CallReply.objects.create(answer=answer, question=question, text='Yes.')
    coming = [found for found in made.events.values()
              if found.state in AGREED + (State.ACCEPTED,) and found.datetime_start > made.at(0)]
    for order, found in enumerate(coming):
        option = CallOption.objects.create(call=call, event=found, order=order)
        department = Category.objects.filter(crew_areas__position__event=found).first() or \
            Category.objects.order_by('pk').first()
        choice = CallChoice.objects.create(option=option, department=department, role='Crew chief',
                                           pitch='A good first show to chief.')
        OptionAnswer.objects.create(answer=answer, option=option).choices.add(choice)


def office_hours(made, location):
    """The sample Officer's office hours this term, if this term is loaded."""
    term = Term.objects.filter(classes_start__lte=made.today, classes_end__gte=made.today).first()
    OfficeHour.objects.get_or_create(officer=made.people['officer'], term=term, day=2, defaults=dict(
        hour_start=time(14), hour_end=time(15), location=location))
