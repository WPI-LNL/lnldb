"""Event URLs, under ``/db/events/``: the event list (and old list addresses that redirect to it), the event
page and its steps, crew, services, files and documents, check-in, programs and groups, and the Calendar page."""
from django.conf.urls import include
from django.urls import re_path, reverse_lazy
from django.utils.text import format_lazy
from django.views.generic import RedirectView

from ..lists import LISTS
from ..views import list as list_views, groups as group_views, crew as crew_views, documents as document_views, files as file_views, flow as flow_views, interest as interest_views, calls as call_views, decks as deck_views, lines as line_views, reports as report_views, steps as step_views, mkedrm as mkedrm_views, copies as copy_views
from ..views import notes as note_views
from pdfs import views as pdf_views


def generate_date_patterns(func, name):
    """The three addresses of an old list view: no dates, a start date, or a start and an end date."""
    return include([
        re_path(r'^$', func, name=name),
        re_path(r'^(?P<start>\d{4}-\d{2}-\d{2})/$', func, name=name),
        re_path(r'^(?P<start>\d{4}-\d{2}-\d{2})/(?P<end>\d{4}-\d{2}-\d{2})/$', func, name=name),
    ])


def old_list_addresses():
    """The addresses of the pages each list used to be (``EventList.old``), named as they were: the list, and its calendar
    under ``calendar/``."""
    found = []
    for status, which in LISTS.items():
        for name in which.old:
            found += [
                re_path(r'^%s/' % name, generate_date_patterns(list_views.old_list(status), name=name)),
                re_path(r'^%s/calendar/' % name, generate_date_patterns(list_views.old_list(status, calendar=True),
                                                                       name=name + '-cal'))]
    return found


def billing_tab(stage, anchor=''):
    """
    Where one of the old billing lists went: its tab on the finance app's
    Billing page. Dates in the old address, and its calendar, are dropped.
    """
    return RedirectView.as_view(url=format_lazy('{}?stage={}{}', reverse_lazy('finance:billing'), stage, anchor),
                                permanent=False)


app_name = 'lnldb'

# prefix: /db/events
urlpatterns = [
    # The one event list; see events.views.list.event_list.
    re_path(r'^$', list_views.event_list, name="list"),

    # The old lists' addresses, and their calendars', sent on to the matching view of the one list.
    *old_list_addresses(),

    # The billing lists, and their calendars, became the finance app's Billing page. Their old addresses, with or
    # without dates, open the matching tab.
    re_path(r'^unbilled/', billing_tab('ready')),
    re_path(r'^unbilledsemester/', billing_tab('ready', '#bulk')),
    re_path(r'^unpaid/', billing_tab('waiting-on-client')),
    re_path(r'^workday/', billing_tab('create-isd')),
    re_path(r'^unpaidworkday/', billing_tab('waiting-on-approval')),
    re_path(r'^paid/', billing_tab('paid')),

    # Actual event pages

    re_path(r'^view/(?P<id>[0-9]+)/$', flow_views.viewevent, name="detail"),
    re_path(r'^pdf/(?P<ids>\d+(,\d+)*)?/?$', pdf_views.generate_event_pdf_multi,
        name="pdf-multi"),
    re_path(r'^bills-pdf/(?P<ids>\d+(,\d+)*)?/?$', pdf_views.generate_event_bill_pdf_multi,
        name="bill-pdf-multi"),
    re_path(r'^view/(?P<id>[0-9]+)/pdf/$', pdf_views.generate_event_pdf, name="pdf"),
    re_path(r'^quote/(?P<id>[0-9]+)/$', pdf_views.view_quote, name="view-quote"),
    re_path(r'^new/$', mkedrm_views.eventnew, name="new"),
    re_path(r'^mk/$', RedirectView.as_view(pattern_name='events:new', permanent=True, query_string=True)),  # its address until 2026-12-17
    re_path(r'^load-pricelist/', mkedrm_views.load_pricelist, name="load-pricelist"),
    re_path(r'^edit/(?P<id>[0-9]+)/$', mkedrm_views.eventnew, name="edit"),
    re_path(r'^duplicate/(?P<id>[0-9]+)/$', copy_views.duplicate_event, name="duplicate"),
    re_path(r'^groups/duplicate/(?P<id>[0-9]+)/$', copy_views.duplicate_group, name="group-duplicate"),
    re_path(r'^approve/(?P<id>[0-9]+)/$', step_views.approval, name="approve"),
    re_path(r'^deny/(?P<id>[0-9]+)/$', step_views.denial, name="deny"),
    re_path(r'^review/(?P<id>[0-9]+)/$', step_views.review, name="review"),
    re_path(r'^review/(?P<id>[0-9]+)/remind/(?P<uid>[0-9]+)/$',
        report_views.reviewremind, name="remind"),
    re_path(r'^review/(?P<id>[0-9]+)/remind/$', report_views.remindall, name="remindall"),
    re_path(r'^cancel/(?P<id>[0-9]+)/$', step_views.cancel, name="cancel"),
    re_path(r'^reopen/(?P<id>[0-9]+)/$', step_views.reopen, name="reopen"),
    re_path(r'^status/(?P<id>[0-9]+)/(?P<to>[a-z]+)/$', step_views.step, name="step"),
    re_path(r'^not-ours/(?P<id>[0-9]+)/$', step_views.mark_not_ours, name="not-ours"),
    re_path(r'^crew/(?P<id>[0-9]+)/$', flow_views.assigncrew, name="add-crew"),
    re_path(r'^crew/(?P<id>[0-9]+)/remove/(?P<user>[0-9]+)/$', flow_views.rmcrew, name="remove-crew"),
    re_path(r'^(?P<id>[0-9]+)/hours/bulk/$', flow_views.hours_bulk_admin,
        name="add-bulk-crew"),
    re_path(r'^crewchief/(?P<id>[0-9]+)/$', crew_views.positions, name="chiefs"),
    re_path(r'^attachments/(?P<id>[0-9]+)/$', flow_views.assignattach,
        name="files"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/$', file_views.edit_pull_list, name="pull-list"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/add/$', file_views.add_to_pull_list, name="pull-list-add"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/copy/$', file_views.copy_pull_list, name="pull-list-copy"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/now/$', file_views.pull_list_now, name="pull-list-now"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/pulled/(?P<item>[0-9]+)/$', file_views.mark_pulled, name="pull-list-pulled"),
    re_path(r'^groups/(?P<id>[0-9]+)/pull-list/$', file_views.edit_pull_list, {'group': True}, name="group-pull-list"),
    re_path(r'^groups/(?P<id>[0-9]+)/pull-list/add/$', file_views.add_to_pull_list, {'group': True},
            name="group-pull-list-add"),
    re_path(r'^groups/(?P<id>[0-9]+)/pull-list/now/$', file_views.pull_list_now, {'group': True},
            name="group-pull-list-now"),
    re_path(r'^groups/(?P<id>[0-9]+)/pull-list/pulled/(?P<item>[0-9]+)/$', file_views.mark_pulled, {'group': True},
            name="group-pull-list-pulled"),
    re_path(r'^groups/(?P<id>[0-9]+)/files/$', file_views.group_files, name="group-files"),
    re_path(r'^groups/(?P<id>[0-9]+)/files/(?P<att_id>[0-9]+)/$', file_views.group_attachment, name="group-attachment"),
    re_path(r'^attachments/(?P<id>[0-9]+)/(?P<att_id>[0-9]+)/$', flow_views.download_attachment, name="attachment"),
    re_path(r'^extras/(?P<id>[0-9]+)/$', flow_views.extras, name="extras"),
    re_path(r'^oneoff/(?P<id>[0-9]+)/$', flow_views.oneoff, name="oneoffs"),
    re_path(r'^rentals/(?P<id>[0-9]+)/$', flow_views.rentals, name="rentals"),
    re_path(r'^view/(?P<id>[0-9]+)/counts-as/$', flow_views.set_counts_as, name="counts-as"),
    re_path(r'^occurrences/(?P<id>[0-9]+)/$', flow_views.occurrences, name="occurrences"),
    re_path(r'^places/(?P<id>[0-9]+)/$', flow_views.places, name="places"),
    re_path(r'^groups/(?P<id>[0-9]+)/positions/$', crew_views.group_positions, name="group-positions"),
    re_path(r'^calendar/$', list_views.calendar, name="calendar"),
    re_path(r'^calendar/notes/new/$', note_views.add_notes, name="calendar-note-new"),
    re_path(r'^calendar/notes/(?P<id>[0-9]+)/$', note_views.edit_note, name="calendar-note"),
    re_path(r'^crew-wanted/$', interest_views.open_positions, name="open-positions"),
    re_path(r'^crew-wanted/(?P<position_id>[0-9]+)/ask/$', interest_views.ask, name="ask-for-position"),
    re_path(r'^crew-wanted/post/(?P<event_id>[0-9]+)/$', interest_views.post_chief, name="post-chief"),
    re_path(r'^crew-wanted/post/(?P<event_id>[0-9]+)/position/$', interest_views.post_position, name="post-position"),
    re_path(r'^crew-wanted/post/(?P<event_id>[0-9]+)/stagehands/$', interest_views.post_stagehands,
            name="post-stagehands"),
    re_path(r'^crew-wanted/(?P<position_id>[0-9]+)/$', interest_views.choose, name="position-candidates"),
    re_path(r'^calls/$', call_views.call_list, name="calls"),
    re_path(r'^calls/new/$', call_views.call_edit, name="call-new"),
    re_path(r'^calls/(?P<id>[0-9]+)/$', call_views.call, name="call"),
    re_path(r'^calls/(?P<id>[0-9]+)/edit/$', call_views.call_edit, name="call-edit"),
    re_path(r'^calls/(?P<id>[0-9]+)/answer/$', call_views.answer, name="call-answer"),
    re_path(r'^calls/(?P<id>[0-9]+)/answers/$', call_views.answers, name="call-answers"),
    re_path(r'^calls/(?P<id>[0-9]+)/make-slides/$', deck_views.from_call, name="call-make-slides"),
    re_path(r'^calls/(?P<id>[0-9]+)/questions/$', call_views.call_questions, name="call-questions"),
    re_path(r'^calls/(?P<id>[0-9]+)/add/$', call_views.call_add, name="call-add"),
    re_path(r'^calls/(?P<id>[0-9]+)/delete/$', call_views.call_delete, name="call-delete"),
    re_path(r'^calls/(?P<id>[0-9]+)/move/(?P<to>published|open|closed|draft)/$', call_views.call_move, name="call-move"),
    re_path(r'^calls/cards/(?P<id>[0-9]+)/$', call_views.option_edit, name="call-option"),
    re_path(r'^calls/cards/(?P<id>[0-9]+)/remove/$', call_views.option_remove, name="call-option-remove"),
    re_path(r'^slides/$', deck_views.deck_list, name="decks"),
    re_path(r'^slides/new/$', deck_views.deck_edit, name="deck-new"),
    re_path(r'^slides/(?P<id>[0-9]+)/$', deck_views.deck, name="deck"),
    re_path(r'^slides/(?P<id>[0-9]+)/edit/$', deck_views.deck_edit, name="deck-edit"),
    re_path(r'^slides/(?P<id>[0-9]+)/add/$', deck_views.deck_add, name="deck-add"),
    re_path(r'^slides/(?P<id>[0-9]+)/share/$', deck_views.deck_share, name="deck-share"),
    re_path(r'^slides/(?P<id>[0-9]+)/delete/$', deck_views.deck_delete, name="deck-delete"),
    re_path(r'^slides/(?P<id>[0-9]+)/slides\.zip$', deck_views.deck_zip, name="deck-zip"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/$', deck_views.slide_edit, name="deck-slide"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/slide\.png$', deck_views.slide_png, name="deck-slide-png"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/picture/$', deck_views.slide_picture, name="deck-slide-picture"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/move/(?P<to>up|down)/$', deck_views.slide_move, name="deck-slide-move"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/remove/$', deck_views.slide_remove, name="deck-slide-remove"),
    re_path(r'^slides/slide/(?P<id>[0-9]+)/checked/$', deck_views.slide_checked, name="deck-slide-checked"),
    re_path(r'^picture/(?P<id>[0-9]+)/$', deck_views.picture, name="picture"),
    re_path(r'^picture/(?P<id>[0-9]+)/edit/$', deck_views.picture_edit, name="picture-edit"),
    re_path(r'^groups/(?P<group_id>[0-9]+)/picture/$', deck_views.group_picture, name="group-picture"),
    re_path(r'^groups/(?P<group_id>[0-9]+)/picture/edit/$', deck_views.picture_edit, name="group-picture-edit"),
    re_path(r'^signup/(?P<id>[0-9]+)/$', crew_views.sign_up, name="sign-up"),
    re_path(r'^checkin/(?P<record_id>[0-9]+)/fix/$', crew_views.fix_checkout, name="fix-checkout"),
    re_path(r'^checkin/(?P<record_id>[0-9]+)/remove/$', crew_views.remove_checkin, name="remove-checkin"),
    re_path(r'^programs/$', group_views.program_list, name="programs"),
    re_path(r'^programs/new/$', group_views.edit_program, name="program-new"),
    re_path(r'^programs/(?P<id>[0-9]+)/$', group_views.program, name="program"),
    re_path(r'^programs/(?P<id>[0-9]+)/edit/$', group_views.edit_program, name="program-edit"),
    re_path(r'^groups/new/$', group_views.edit_group, name="group-new"),
    re_path(r'^groups/(?P<id>[0-9]+)/$', group_views.group, name="group"),
    re_path(r'^groups/(?P<id>[0-9]+)/edit/$', group_views.edit_group, name="group-edit"),
    re_path(r'^groups/(?P<id>[0-9]+)/add/$', group_views.add_to_group, name="group-add"),
    re_path(r'^groups/(?P<id>[0-9]+)/review/$', group_views.review_group, name="group-review"),
    re_path(r'^groups/leave/(?P<id>[0-9]+)/$', group_views.leave_group, name="group-leave"),
    re_path(r'^groups/(?P<id>[0-9]+)/delete/$', group_views.delete_group, name="group-delete"),
    re_path(r'^programs/(?P<id>[0-9]+)/delete/$', group_views.delete_program, name="program-delete"),
    re_path(r'^programs/leave/(?P<kind>group|event)/(?P<id>[0-9]+)/$', group_views.leave_program, name="program-leave"),
    re_path(r'^rain-plan/(?P<id>[0-9]+)/$', flow_views.rain_plan, name="rain-plan"),
    re_path(r'^add-to-clients/(?P<id>[0-9]+)/$', mkedrm_views.add_to_clients, name="add-to-clients"),
    re_path(r'^enter-worktag/(?P<pk>[0-9]+)/$', flow_views.WorkdayEntry.as_view(), name="worktag-form"),

    re_path(r'^(?P<pk>[0-9]+)/download/ics/$', flow_views.download_ics, name="ics"),

    re_path(r'^make/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.make_document, name="make-document"),
    re_path(r'^groups/make/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.make_document, {'group': True},
            name="group-make-document"),
    re_path(r'^preview/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.preview_document,
            name="preview-document"),
    re_path(r'^groups/preview/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.preview_document,
            {'group': True}, name="group-preview-document"),
    re_path(r'^document/(?P<document_id>[0-9]+)/$', document_views.read_document, name="document"),
    re_path(r'^document/(?P<document_id>[0-9]+)/accept/$', document_views.accept_document, name="accept-quote"),
    re_path(r'^reprice/(?P<id>[0-9]+)/$', document_views.reprice, name="reprice"),
    re_path(r'^services/(?P<id>[0-9]+)/$', line_views.services, name="services"),
    re_path(r'^requests/(?P<id>[0-9]+)/$', line_views.requests, name="requests"),
    re_path(r'^note/(?P<id>[0-9]+)/$', report_views.crew_note, name="note"),
    re_path(r'^note/(?P<id>[0-9]+)/(?P<note_id>[0-9]+)/$', report_views.crew_note, name="note-edit"),

    # Pages that belong to one event, under /db/events/view/<id>/.
    re_path(r'^view/(?P<event>[0-9]+)/', include([
        # Bills themselves are created and paid in the finance app; the event's invoice is drawn here,
        # because it is the same document as its quote.
        re_path(r'^billing/', view=include(([
            re_path(r'^pdf/$', pdf_views.generate_event_bill_pdf, name="pdf"),
        ], 'lnldb'), namespace="bills")),
        re_path(r'^report/', view=include(([
            re_path(r'^new/$', report_views.add_report, name="new"),
            re_path(r'^(?P<pk>[0-9]+)/edit/$', report_views.edit_report, name="edit"),
            re_path(r'^(?P<pk>[0-9]+)/delete/$', report_views.CCRDelete.as_view(), name="remove")
        ], 'lnldb'), namespace="reports")),
    ])),
    # Multi-bills moved to the finance app; the old list address still takes you there
    re_path(r'^multibills/$', RedirectView.as_view(pattern_name='finance:multibill-list', permanent=False)),

    re_path(r'^crew/self-service/$', crew_views.crew_tracker, name="crew-tracker"),
    re_path(r'^crew/checkin/$', crew_views.checkin, name="crew-checkin"),
    re_path(r'^crew/checkout/$', crew_views.checkout, name="crew-checkout"),
    re_path(r'^crew/bulk/$', crew_views.bulk_checkin, name="crew-bulk"),
]
