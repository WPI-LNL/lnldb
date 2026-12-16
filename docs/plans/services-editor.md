# One services editor

Status: phases 1 to 3 built 2026-12-16, waiting for review.

## Goal

An event's services are edited in three places today: which services and their detail on the New and Edit form, the
answers to each service's questions on *What's needed*, and the extras on *Edit extras* (linked from both the Services
and the Billing tab). Put all of that on one page, opened from the Services tab, grouped by category, with each
category's services, a way to add one, and its extras. New events are made without services and go straight to that
page.

## Decisions

| # | Decision | Date |
|---|---|---|
| S1 | One editor, on screen only. `ServiceInstance` and `ExtraInstance` stay separate tables, as the overhaul decided (M2): finance prices them apart (`finance/activity.py`), and frozen prices, discounts and SGA-funded read them apart. No migration of anyone's lines. | 2026-12-16 |
| S2 | ~~Each service's extras are shown under it (`Extra.services`), with "Other extras" for the rest.~~ Replaced 2026-12-16 after the first look: the page is one card per category, every category the price list offers something in, like the event page's Services tab. A card holds the services booked in it, an "Add a <category> service" button, and the category's extras (`Extra.category`), folded under one line that says how many are booked. A service can only be changed to another in its own category. `Extra.services` isn't read by the page. | 2026-12-16 |
| S8 | Services are put in order on the services page, dragged within their category, and the order is kept when the page is saved. The event page's Services tab loses its drag handles and the order-saving address (`events:order-lines`). Extras aren't dragged: a new one takes its place in the page's list. | 2026-12-16 |
| S9 | Confirm loses its Services tab too, so services are only ever changed on the services page. It lists what is booked, with a link to the services page. | 2026-12-16 |
| S3 | New events are made without services. Saving New goes straight to the services editor (after the "add the requester to the client?" question, when it is asked). Edit loses its Services part. | 2026-12-16 |
| S4 | The Billing tab loses its *Edit extras* button. Rentals and one-offs stay on the Billing tab: they are pass-through costs, not something the client asks LNL to do. | 2026-12-16 |
| S5 | The page opens each part by permission, as today. Choosing services and extras takes `adjust_event_charges` on the event (officers and its crew chiefs). Each service's detail and question answers take `edit_event_text` (which the client has too). Someone with only the second sees the services and extras as text and edits the answers. A closed event refuses, as every edit does. | 2026-12-16 |
| S6 | Saving the page tells people as an edit does today: the VP, the Head Projectionist when there is or was projection, the Treasurer once reviewed, with "services" as the field changed. Crew chiefs can subscribe to services changes in Preferences (a new "Services" choice in `accounts.models.event_fields`). Test events tell nobody. | 2026-12-16 |
| S7 | Once prices are frozen (a quote sent, or billed) the page says so, as the Billing tab does. Changing a line still reads its price again (`frozen_unit_price` is dropped on change), which is how it works today. Automatic discounts are applied again after a save. | 2026-12-16 |

## Phases

1. **The editor.** A page at `/db/events/services/<id>/` (`events:services`): a card per category with its services
   (detail, answers, drag to reorder), an add button and its folded extras. The Services tab's *Edit extras*
   and *What's needed* buttons become one *Edit services*; the Billing tab's *Edit extras* goes. The old extras and
   What's-needed addresses redirect to it. Saving tells people (S6). Tests, the reference page.
2. **New and Edit without services.** The Services part leaves the event form and its side list. New goes to the
   editor after saving (after the clients question). Tests, the reference page and the help pages.
3. **Clean up.** Remove what nothing uses any more (the extras and What's-needed views and templates, the event
   form's services formset code), decide whether `Extra.services` is still needed, and check the help pages and
   screenshots of the event page.

## Progress

- Phase 1 built: `ServicesForm` and `NewServiceForm` (`events/forms.py`), `lines.services` and `event_services.html` with `partials/_service_extras.html`; one *Edit services* button on the Services tab, none on Billing; `/db/events/extras/<id>/` and `/db/events/requests/<id>/` redirect a 2019 event there (a 2012 event keeps its extras page); saving reapplies automatic discounts and sends the edit email with "services" (`mkedrm.tell_of_edit`, renamed from `_tell_of_edit`). Tests in `events/tests/test_services_page.py`.
- Reworked after the first look (S2, S8): cards per category, a formset per category (prefix `new_<category pk>`, starting empty), extras in `details.lnl-fold`, ordering in `static/js/line_order.js` (now hidden `line_<pk>_order` boxes, no request of its own); `lines.order_lines` and its address are gone.
- S6's subscription: "Services" is a choice in `accounts.models.event_fields` (accounts migration 0019 lengthens the column), labelled "Services and extras" on Preferences.
- Differs from the decisions: changing a service to another moves its old answers into its notes rather than dropping them, since the questions are per service.
- Phase 2 built: the event form has no Services section (`InternalEventForm2019.SECTIONS`, `event_form.html`, `mkedrm._new` and `_edit`); a new event goes to its services page, through the clients question when it is asked (`mkedrm._done` and `add_to_clients` carry `?then=services`, and its *Not now* goes on too, through `skip_url` on `event_step.html`); New says services come next. Confirm lists the services instead of editing them (S9). A person who can open neither part of the services page goes to the event instead.
- Phase 3 built: removed `RequestsForm`, `ServiceInstanceForm` (folded into `NewServiceForm`), `event_requests.html`, the services formsets in `mkedrm` and `steps.approval`, the 2019 services pane of `form_crispy_tabs.html`, the event form's services CSS, and the services half of `refresh-event-pricelist.js` and `load_pricelist`. Kept: `/db/events/requests/<id>/` as a redirect for old links, and the extras view and `ExtraForm` for 2012 events. `Extra.services` stays: nothing reads it now, and dropping it needs a migration, so it is left for a later change.
- After review: a service's free text is called *Notes* everywhere (the event page's column said *Requirements*). Notes are drawn with a new `notes` markdown style (`MARKDOWN_DEUX_STYLES` in settings): new lines are kept and bare links are clickable, on the event page and the workorder. The empty box's placeholder says links can be pasted. Fixed a crash on saving when a service is on more than one price list (the service menus are built by id).
- Checked: events, data, finance, api, pdfs, accounts and meetings suites; the services page, New, Edit and Confirm in both themes at desktop and phone width on a copy of real data; accounts 0019 forward and back on SQLite (MySQL not run). Adding a row and dragging were not clicked through in a browser.
