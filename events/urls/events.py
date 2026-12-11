"""Event URLs, under ``/db/events/``: the event list (and old list addresses that redirect to it), the event
page and its steps, crew and details, and check-in."""
from django.conf.urls import include
from django.urls import re_path, reverse_lazy
from django.utils.text import format_lazy
from django.views.generic import RedirectView

from ..views import list as list_views, groups as group_views, crew as crew_views, documents as document_views, files as file_views, flow as flow_views, interest as interest_views, lines as line_views, reports as report_views, steps as step_views, mkedrm as mkedrm_views, indices
from pdfs import views as pdf_views


def generate_date_patterns(func, name):
    """The three addresses of an old list view: no dates, a start date, or a start and an end date."""
    return include([
        re_path(r'^$', func, name=name),
        re_path(r'^(?P<start>\d{4}-\d{2}-\d{2})/$', func, name=name),
        re_path(r'^(?P<start>\d{4}-\d{2}-\d{2})/(?P<end>\d{4}-\d{2}-\d{2})/$', func, name=name),
    ])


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

    # The old lists' addresses, sent on to the matching view of the one list.
    re_path(r'^findchief/', generate_date_patterns(list_views.old_list('needs-chief'), name="findchief")),
    re_path(r'^prerequest/', generate_date_patterns(list_views.old_list('expected'), name="prerequest")),
    re_path(r'^prospective/', generate_date_patterns(list_views.old_list('requested'), name="prospective")),
    re_path(r'^incoming/', generate_date_patterns(list_views.old_list('accepted'), name="incoming")),
    re_path(r'^never-settled/', generate_date_patterns(list_views.old_list('never-settled'), name="never-settled")),
    re_path(r'^confirmed/', generate_date_patterns(list_views.old_list('confirmed'), name="confirmed")),
    re_path(r'^open/', generate_date_patterns(list_views.old_list('open'), name="open")),
    re_path(r'^unreviewed/', generate_date_patterns(list_views.old_list('pending-review'), name="unreviewed")),
    re_path(r'^closed/', generate_date_patterns(list_views.old_list('closed'), name="closed")),
    re_path(r'^all/', generate_date_patterns(list_views.old_list('all'), name="all")),
    re_path(r'^allfuture/', generate_date_patterns(list_views.old_list('upcoming'), name="allfuture")),

    # calendar views corresponding to the list views
    re_path(r'^findchief/calendar/', generate_date_patterns(list_views.old_list('needs-chief', calendar=True), name="findchief-cal")),
    re_path(r'^prerequest/calendar/', generate_date_patterns(list_views.old_list('expected', calendar=True), name="prerequest-cal")),
    re_path(r'^prospective/calendar/', generate_date_patterns(list_views.old_list('requested', calendar=True), name="prospective-cal")),
    re_path(r'^incoming/calendar/', generate_date_patterns(list_views.old_list('accepted', calendar=True), name="incoming-cal")),
    re_path(r'^never-settled/calendar/', generate_date_patterns(list_views.old_list('never-settled', calendar=True), name="never-settled-cal")),
    re_path(r'^confirmed/calendar/', generate_date_patterns(list_views.old_list('confirmed', calendar=True), name="confirmed-cal")),
    re_path(r'^open/calendar/', generate_date_patterns(list_views.old_list('open', calendar=True), name="open-cal")),
    re_path(r'^unreviewed/calendar/', generate_date_patterns(list_views.old_list('pending-review', calendar=True), name="unreviewed-cal")),
    re_path(r'^closed/calendar/', generate_date_patterns(list_views.old_list('closed', calendar=True), name="closed-cal")),
    re_path(r'^all/calendar/', generate_date_patterns(list_views.old_list('all', calendar=True), name="all-cal")),
    re_path(r'^allfuture/calendar/', generate_date_patterns(list_views.old_list('upcoming', calendar=True), name="all-future-cal")),

    # The billing lists, and their calendars, became the finance app's Billing page. Their old addresses, with or
    # without dates, open the matching tab.
    re_path(r'^unbilled/', billing_tab('ready')),
    re_path(r'^unbilledsemester/', billing_tab('ready', '#bulk')),
    re_path(r'^unpaid/', billing_tab('waiting-on-client')),
    re_path(r'^workday/', billing_tab('create-isd')),
    re_path(r'^unpaidworkday/', billing_tab('waiting-on-approval')),
    re_path(r'^paid/', billing_tab('paid')),

    # Actual event pages

    re_path(r'^view/(?P<id>[0-9a-f]+)/$', flow_views.viewevent, name="detail"),
    re_path(r'^pdf/(?P<ids>\d+(,\d+)*)?/?$', pdf_views.generate_event_pdf_multi,
        name="pdf-multi"),
    re_path(r'^bills-pdf/(?P<ids>\d+(,\d+)*)?/?$', pdf_views.generate_event_bill_pdf_multi,
        name="bill-pdf-multi"),
    re_path(r'^view/(?P<id>[0-9a-f]+)/pdf/$', pdf_views.generate_event_pdf, name="pdf"),
    re_path(r'^quote/(?P<id>[0-9]+)/$', pdf_views.view_quote, name="view-quote"),
    # re_path(r'^db/events/mk/$', 'events.views.mkedrm.eventnew', name="event-new"),
    re_path(r'^mk/$', mkedrm_views.eventnew, name="new"),
    re_path(r'^load-pricelist/', mkedrm_views.load_pricelist, name="load-pricelist"),
    re_path(r'^edit/(?P<id>[0-9a-f]+)/$', mkedrm_views.eventnew, name="edit"),
    re_path(r'^duplicate/(?P<id>[0-9a-f]+)/$', mkedrm_views.duplicate_event, name="duplicate"),
    re_path(r'^groups/duplicate/(?P<id>[0-9]+)/$', mkedrm_views.duplicate_group, name="group-duplicate"),
    re_path(r'^approve/(?P<id>[0-9a-f]+)/$', step_views.approval, name="approve"),
    re_path(r'^deny/(?P<id>[0-9a-f]+)/$', step_views.denial, name="deny"),
    re_path(r'^review/(?P<id>[0-9a-f]+)/$', step_views.review, name="review"),
    re_path(r'^review/(?P<id>[0-9a-f]+)/remind/(?P<uid>[0-9a-f]+)/$',
        report_views.reviewremind, name="remind"),
    re_path(r'^review/(?P<id>[0-9a-f]+)/remind/$', report_views.remindall, name="remindall"),
    re_path(r'^close/(?P<id>[0-9a-f]+)/$', step_views.close, name="close"),
    re_path(r'^cancel/(?P<id>[0-9a-f]+)/$', step_views.cancel, name="cancel"),
    re_path(r'^reopen/(?P<id>[0-9a-f]+)/$', step_views.reopen, name="reopen"),
    re_path(r'^status/(?P<id>[0-9]+)/(?P<to>[a-z]+)/$', step_views.step, name="step"),
    re_path(r'^not-ours/(?P<id>[0-9]+)/$', step_views.mark_not_ours, name="not-ours"),
    re_path(r'^crew/(?P<id>[0-9a-f]+)/$', flow_views.assigncrew, name="add-crew"),
    re_path(r'^rmcrew/(?P<id>[0-9a-f]+)/(?P<user>[0-9a-f]+)/$',
        flow_views.rmcrew, name="remove-crew"),
    re_path(r'^(?P<id>[0-9]+)/hours/bulk/$', flow_views.hours_bulk_admin,
        name="add-bulk-crew"),
    re_path(r'^crewchief/(?P<id>[0-9a-f]+)/$', crew_views.positions, name="chiefs"),
    re_path(r'^attachments/(?P<id>[0-9a-f]+)/$', flow_views.assignattach,
        name="files"),
    re_path(r'^photos/(?P<id>[0-9]+)/$', file_views.add_photos, name="photos"),
    re_path(r'^patch/(?P<id>[0-9]+)/$', file_views.edit_list, {'which': 'patch'}, name="patch"),
    re_path(r'^pull-list/(?P<id>[0-9]+)/$', file_views.edit_list, {'which': 'pull_list'}, name="pull-list"),
    re_path(r'^attachments/(?P<id>[0-9]+)/(?P<att_id>[0-9]+)/$', flow_views.download_attachment, name="attachment"),
    re_path(r'^extras/(?P<id>[0-9a-f]+)/$', flow_views.extras, name="extras"),
    re_path(r'^oneoff/(?P<id>[0-9a-f]+)/$', flow_views.oneoff, name="oneoffs"),
    re_path(r'^rentals/(?P<id>[0-9a-f]+)/$', flow_views.rentals, name="rentals"),
    re_path(r'^occurrences/(?P<id>[0-9a-f]+)/$', flow_views.occurrences, name="occurrences"),
    re_path(r'^places/(?P<id>[0-9]+)/$', flow_views.places, name="places"),
    re_path(r'^groups/(?P<id>[0-9]+)/positions/$', crew_views.group_positions, name="group-positions"),
    re_path(r'^calendar/$', list_views.calendar, name="calendar"),
    re_path(r'^open-positions/$', interest_views.open_positions, name="open-positions"),
    re_path(r'^open-positions/board/$', interest_views.board, name="open-positions-board"),
    re_path(r'^open-positions/(?P<position_id>[0-9]+)/ask/$', interest_views.ask, name="ask-for-position"),
    re_path(r'^open-positions/(?P<position_id>[0-9]+)/$', interest_views.choose, name="position-candidates"),
    re_path(r'^open-positions/chief/(?P<event_id>[0-9]+)/$', interest_views.ask, name="ask-to-chief"),
    re_path(r'^signup/(?P<id>[0-9]+)/$', crew_views.sign_up, name="sign-up"),
    re_path(r'^my-area/(?P<id>[0-9]+)/$', crew_views.my_area, name="my-area"),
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
    re_path(r'^rain-plan/(?P<id>[0-9]+)/$', flow_views.rain_plan, name="rain-plan"),
    re_path(r'^add-to-clients/(?P<id>[0-9]+)/$', mkedrm_views.add_to_clients, name="add-to-clients"),
    re_path(r'^enter-worktag/(?P<pk>[0-9a-f]+)/$', flow_views.WorkdayEntry.as_view(), name="worktag-form"),

    re_path(r'^(?P<pk>[0-9a-f]+)/download/ics/$', flow_views.download_ics, name="ics"),

    re_path(r'^send/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.send_document, name="send-document"),
    re_path(r'^groups/send/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.send_document, {'group': True},
            name="group-send-document"),
    re_path(r'^preview/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.preview_document,
            name="preview-document"),
    re_path(r'^groups/preview/(?P<kind>estimate|quote)/(?P<id>[0-9]+)/$', document_views.preview_document,
            {'group': True}, name="group-preview-document"),
    re_path(r'^document/(?P<document_id>[0-9]+)/link/(?P<key>[\w-]+)/$', document_views.document_page,
            name="document-page"),
    re_path(r'^document/(?P<document_id>[0-9]+)/link/(?P<key>[\w-]+)/pdf/$', document_views.document_page_pdf,
            name="document-page-pdf"),
    re_path(r'^document/(?P<document_id>[0-9]+)/$', document_views.read_document, name="document"),
    re_path(r'^document/(?P<document_id>[0-9]+)/accept/$', document_views.accept_document, name="accept-quote"),
    re_path(r'^reprice/(?P<id>[0-9]+)/$', document_views.reprice, name="reprice"),
    re_path(r'^requests/(?P<id>[0-9]+)/$', line_views.requests, name="requests"),
    re_path(r'^order-lines/(?P<id>[0-9]+)/$', line_views.order_lines, name="order-lines"),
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
            re_path(r'^mk/$', report_views.CCRCreate.as_view(), name="new"),
            re_path(r'^update/(?P<pk>[0-9]+)/$', report_views.CCRUpdate.as_view(), name="edit"),
            re_path(r'^rm/(?P<pk>[0-9]+)/$', report_views.CCRDelete.as_view(), name="remove")
        ], 'lnldb'), namespace="reports")),
    ])),
    # Multi-bills moved to the finance app; the old list address still takes you there
    re_path(r'^multibills/$', RedirectView.as_view(pattern_name='finance:multibill-list', permanent=False)),

    re_path(r'^crew/self-service/$', crew_views.crew_tracker, name="crew-tracker"),
    re_path(r'^crew/checkin/$', crew_views.checkin, name="crew-checkin"),
    re_path(r'^crew/checkout/$', crew_views.checkout, name="crew-checkout"),
    re_path(r'^crew/bulk/$', crew_views.bulk_checkin, name="crew-bulk"),
]
