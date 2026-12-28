"""Events: what LNL is asked to do, and everything recorded about doing it.

An event is a ``BaseEvent`` row with one of two subclasses, through django-polymorphic:

- ``Event2019`` is every event made since the 2019 price list. Its services are ``ServiceInstance`` rows, and it is
  priced from a ``Pricelist`` with extras, fees, discounts and rentals.
- ``Event`` (shown as "2012 Event") is the model before that. It is kept only so old events still open; nothing makes
  new ones. Its services are three fixed foreign keys (``lighting``, ``sound``, ``projection``) plus ``otherservices``.

``BaseEvent.objects`` returns the subclass, so code that reads an event usually doesn't need to know which one it has.
Code that only works for one (pricing, the Workday fields, check-in) checks ``isinstance(event, Event2019)``.

Around the event: clients (``Organization``), places (``Building``, ``Location``), crew (``Position``),
hours (``Hours``), check-in (``CrewAttendanceRecord``), crew chief reports (``CCReport``), attachments, quotes,
the post-event survey, and officers' office hours. Bills are in ``finance`` (``finance.models``), which reads these
models; see ``docs/plans/events-overhaul-dependencies.md`` before changing them.

The package is split by subject, and this file brings every name back together, so ``from events.models import X``
works for all of them:

- ``basics.py``: small shared helpers (a relation's loaded rows, a fund's name, the site's address) and the 2012
  events' manager.
- ``kinds.py``: kinds of event and their subtypes, and the numbers events go by (``EventRules``).
- ``event.py``: ``BaseEvent``, ``Event`` and ``Event2019``, programs and groups, the status log, and the filters that
  say which events are films (``HAS_PROJECTION``).
- ``places.py``: buildings, locations, and the places an event is in.
- ``calendars.py``: WPI's terms, calendar notes, an event's parts, and officers' office hours.
- ``services.py``: services, extras, fees, discounts and price lists, and the lines an event books (services, extras,
  rentals, one-off charges).
- ``clients.py``: clients (``Organization``), their categories, transfers and billing checks.
- ``crew.py``: crew rows and their departments, sign-ups, invites, check-in, hours, crew chief reports and crew notes.
- ``files.py``: documents, quotes, attachments and the pull list.
- ``surveys.py``: the client's survey after an event.
- ``calls.py``: calls for crew chief interest and the GBM slide decks.
"""
from events.models.basics import (
    fund_name,
    get_host,
    rows_of,
    loaded,
    keep_last_purpose,
    has_row,
    OptimizedEventManager,
)
from events.models.kinds import (
    EventKind,
    EventSubtype,
    days_in_order,
    EventRules,
)
from events.models.event import (
    Program,
    picture_name,
    EventGroup,
    BaseEvent,
    HAS_PROJECTION,
    BOOKS_PROJECTION,
    projection_filter,
    projection_q,
    with_bills,
    with_2012,
    events_with_projection,
    Event,
    Event2019,
    StatusChange,
)
from events.models.places import (
    Building,
    Location,
    LocationRole,
    EventLocation,
)
from events.models.calendars import (
    Term,
    CalendarNote,
    EventOccurrence,
    DAYS_OF_WEEK,
    OfficeHour,
)
from events.models.services import (
    _on_list,
    categories_covered,
    EventFee,
    EventDiscount,
    ExtraInstance,
    NO_LIST,
    Extra,
    Rental,
    Category,
    Service,
    ServicePrompt,
    Fee,
    Discount,
    Pricelist,
    ServicePrice,
    ExtraPrice,
    FeePrice,
    DiscountPrice,
    Lighting,
    Sound,
    Projection,
    ServiceInstance,
    ServiceAnswer,
    EventArbitrary,
)
from events.models.clients import (
    ClientCategory,
    Organization,
    OrganizationTransfer,
    OrgBillingVerificationEvent,
)
from events.models.crew import (
    ReportPrompt,
    CCReport,
    CrewNote,
    Hours,
    Position,
    CrewInvite,
    CalendarFollow,
    PositionArea,
    PositionInterest,
    CrewSignup,
    ReportReminder,
    CrewAttendanceRecord,
)
from events.models.files import (
    document_file_name,
    Document,
    Quote,
    attachment_file_name,
    EventAttachment,
    PullItem,
)
from events.models.surveys import (
    AGREEMENT_CHOICES,
    EXCELLENCE_CHOICES,
    SurveyQuestion,
    SurveyResponse,
    SurveyAnswer,
    PostEventSurvey,
)
from events.models.calls import (
    call_picture_name,
    CrewCall,
    CallOption,
    CallChoice,
    CallQuestion,
    CallAnswer,
    CallReply,
    OptionAnswer,
    slide_picture_name,
    SlideDeck,
    DeckSlide,
)

__all__ = [
    'fund_name',
    'get_host',
    'rows_of',
    'loaded',
    'keep_last_purpose',
    'has_row',
    'OptimizedEventManager',
    'EventKind',
    'EventSubtype',
    'days_in_order',
    'EventRules',
    'Program',
    'picture_name',
    'EventGroup',
    'BaseEvent',
    'HAS_PROJECTION',
    'BOOKS_PROJECTION',
    'projection_filter',
    'projection_q',
    'with_bills',
    'with_2012',
    'events_with_projection',
    'Event',
    'Event2019',
    'StatusChange',
    'Building',
    'Location',
    'LocationRole',
    'EventLocation',
    'Term',
    'CalendarNote',
    'EventOccurrence',
    'DAYS_OF_WEEK',
    'OfficeHour',
    '_on_list',
    'categories_covered',
    'EventFee',
    'EventDiscount',
    'ExtraInstance',
    'NO_LIST',
    'Extra',
    'Rental',
    'Category',
    'Service',
    'ServicePrompt',
    'Fee',
    'Discount',
    'Pricelist',
    'ServicePrice',
    'ExtraPrice',
    'FeePrice',
    'DiscountPrice',
    'Lighting',
    'Sound',
    'Projection',
    'ServiceInstance',
    'ServiceAnswer',
    'EventArbitrary',
    'ClientCategory',
    'Organization',
    'OrganizationTransfer',
    'OrgBillingVerificationEvent',
    'ReportPrompt',
    'CCReport',
    'CrewNote',
    'Hours',
    'Position',
    'CrewInvite',
    'CalendarFollow',
    'PositionArea',
    'PositionInterest',
    'CrewSignup',
    'ReportReminder',
    'CrewAttendanceRecord',
    'document_file_name',
    'Document',
    'Quote',
    'attachment_file_name',
    'EventAttachment',
    'PullItem',
    'AGREEMENT_CHOICES',
    'EXCELLENCE_CHOICES',
    'SurveyQuestion',
    'SurveyResponse',
    'SurveyAnswer',
    'PostEventSurvey',
    'call_picture_name',
    'CrewCall',
    'CallOption',
    'CallChoice',
    'CallQuestion',
    'CallAnswer',
    'CallReply',
    'OptionAnswer',
    'slide_picture_name',
    'SlideDeck',
    'DeckSlide',
]
