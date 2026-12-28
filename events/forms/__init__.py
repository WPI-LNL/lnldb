"""Forms for events, clients, crew, hours, reports, check-in and the post-event survey.

Many forms here are ``FieldAccessForm`` (``data/forms.py``): each inner ``FieldAccess`` level is a test on the user
and the object, and says which fields it enables (editable) or excludes (hidden). A field no level enables is shown
read-only. That is how one event form serves a crew chief, the VP and the Treasurer.

``InternalEventForm`` edits a 2012 ``Event`` and ``InternalEventForm2019`` an ``Event2019``.

The package is split by subject, and this file brings every name back together, so ``from events.forms import X``
works for all of them:

- ``basics.py``: what several forms share: the date and time boxes, the check on far-off days
  (``ask_about_far_days``), the services an event offers, the place picker, and the worktag and length checks.
- ``calendars.py``: terms, calendar notes, an event's parts and office hours.
- ``clients.py``: clients, what one counts as, checking its billing, handing it over, and the Workday form.
- ``steps.py``: approving, canceling, reopening and reviewing an event.
- ``event.py``: adding, editing and duplicating an event, and its programs, groups and places.
- ``crew.py``: crew rows, sign-ups, check-in and check-out, hours, crew chief reports and crew notes.
- ``services.py``: the services page, extras, rentals and repricing.
- ``files.py``: quotes and documents, attachments and the pull list.
- ``surveys.py``: the client's survey.
- ``calls.py``: calls for crew chief interest and the GBM slide decks.
"""
from events.forms.basics import (
    get_qs_from_event,
    services_offered,
    keep_place,
    check_worktag,
    LONGEST_TEXT,
    limit_length,
    may_move,
    CustomAutoCompleteSelectMultipleField,
    check_order,
    _far_off,
    ask_about_far_days,
    Times,
)
from events.forms.calendars import (
    TermForm,
    TermYearForm,
    not_the_last_year,
    CalendarNoteForm,
    EventOccurrenceForm,
    OfficeHoursForm,
)
from events.forms.clients import (
    IOrgForm,
    CountsAsForm,
    IOrgVerificationForm,
    AddToClientsForm,
    ExternalOrgUpdateForm,
    OrgXFerForm,
    SelfServiceOrgRequestForm,
    WorkdayForm,
)
from events.forms.steps import (
    EventApprovalForm,
    StepForm,
    CancelForm,
    ReopenForm,
    EventReviewForm,
)
from events.forms.event import (
    CrewAssign,
    ProgramForm,
    EventGroupForm,
    EventLocationForm,
    EventLocationFormSet,
    KindAndVisibility,
    KindAccess,
    EventAccess,
    InternalEventForm,
    InternalEventForm2019,
    CopyForm,
)
from events.forms.crew import (
    ReportEditor,
    LOCAL_COPY,
    report_prompts,
    ReportForm,
    CrewNoteForm,
    MKHoursForm,
    HoursFormSet,
    EditHoursForm,
    _part_name,
    PositionForm,
    CrewFormSet,
    PostPositionForm,
    PostStagehandsForm,
    ChooseForm,
    SignupForm,
    CrewCheckinForm,
    CrewCheckoutForm,
    CheckoutHoursForm,
    BulkCheckinForm,
)
from events.forms.services import (
    NOTES_PLACEHOLDER,
    ServicesForm,
    RepriceForm,
    RentalForm,
    ExtraForm,
    NewServiceForm,
)
from events.forms.files import (
    MakeDocumentForm,
    AcceptQuoteForm,
    AttachmentForm,
    PullItemForm,
)
from events.forms.surveys import (
    SurveyCustomRadioSelect,
    SurveyForm,
)
from events.forms.calls import (
    CrewCallForm,
    CallOptionForm,
    CallChoiceForm,
    CallQuestionForm,
    CallChoiceFormSet,
    OptionQuestionFormSet,
    CallQuestionFormSet,
    _question_field,
    CallAnswerForm,
    SlideDeckForm,
    DeckSlideForm,
)

__all__ = [
    'get_qs_from_event',
    'services_offered',
    'keep_place',
    'check_worktag',
    'LONGEST_TEXT',
    'limit_length',
    'may_move',
    'CustomAutoCompleteSelectMultipleField',
    'check_order',
    '_far_off',
    'ask_about_far_days',
    'Times',
    'TermForm',
    'TermYearForm',
    'not_the_last_year',
    'CalendarNoteForm',
    'EventOccurrenceForm',
    'OfficeHoursForm',
    'IOrgForm',
    'CountsAsForm',
    'IOrgVerificationForm',
    'AddToClientsForm',
    'ExternalOrgUpdateForm',
    'OrgXFerForm',
    'SelfServiceOrgRequestForm',
    'WorkdayForm',
    'EventApprovalForm',
    'StepForm',
    'CancelForm',
    'ReopenForm',
    'EventReviewForm',
    'CrewAssign',
    'ProgramForm',
    'EventGroupForm',
    'EventLocationForm',
    'EventLocationFormSet',
    'KindAndVisibility',
    'KindAccess',
    'EventAccess',
    'InternalEventForm',
    'InternalEventForm2019',
    'CopyForm',
    'ReportEditor',
    'LOCAL_COPY',
    'report_prompts',
    'ReportForm',
    'CrewNoteForm',
    'MKHoursForm',
    'HoursFormSet',
    'EditHoursForm',
    '_part_name',
    'PositionForm',
    'CrewFormSet',
    'PostPositionForm',
    'PostStagehandsForm',
    'ChooseForm',
    'SignupForm',
    'CrewCheckinForm',
    'CrewCheckoutForm',
    'CheckoutHoursForm',
    'BulkCheckinForm',
    'NOTES_PLACEHOLDER',
    'ServicesForm',
    'RepriceForm',
    'RentalForm',
    'ExtraForm',
    'NewServiceForm',
    'MakeDocumentForm',
    'AcceptQuoteForm',
    'AttachmentForm',
    'PullItemForm',
    'SurveyCustomRadioSelect',
    'SurveyForm',
    'CrewCallForm',
    'CallOptionForm',
    'CallChoiceForm',
    'CallQuestionForm',
    'CallChoiceFormSet',
    'OptionQuestionFormSet',
    'CallQuestionFormSet',
    '_question_field',
    'CallAnswerForm',
    'SlideDeckForm',
    'DeckSlideForm',
]
