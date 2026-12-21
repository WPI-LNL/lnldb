# Events

Events are what LNL is asked to do and everything recorded about doing it: the request, services and price, crew chiefs and crew, hours and check-in, crew chief reports, attachments, the client's survey, and clients. Most of the site reads these models, and finance bills from them.

**`docs/reference/events.rst` is the source of truth**: the words, the two event models, an event's life, the price, who can do what, and the pages. Read the parts that bear on your change. `docs/develop/architecture.rst` explains the permission layers. Any change to how events work updates the reference page.

## Where the code is

- `models.py`: `BaseEvent` and its two subclasses, clients, services and price lists, crew chiefs, hours, reports, attachments, survey, office hours, check-in.
- `workflow.py`: every status change (`move`), and which moves exist. `states.py`: the statuses. `notices.py`: who is told about each. `views/steps.py`: the pages that make the moves.
- `lists.py`: what each event list holds, who may open it and its columns. The list and Home both read it.
- `visibility.py`: who can see an event. `progress.py`: the sentence at the top of the event page, and what is missing on each tab.
- `groups.py`: programs and groups, what a group's events share, and reviewing one. `views/groups.py`: their pages. `places.py`: calling the rain plan.
- `making.py`: what every new event starts with. `tell.py`: sending a message by email or Slack, as the person prefers.
- `clients.py`: who to ask about adding to a client, and the warnings a client's category and fund give.
- `interest.py`: wanted crew rows and who wants them. `views/interest.py`: Open positions.
- `crew.py`: the crew, stagehand sign-ups, who came, check-in and hours. `views/crew.py`: their pages. `checkin.py`: when check-in is open.
- `pricing.py`: frozen prices and automatic discounts. `documents.py`: quotes and estimates as made. `views/documents.py`: their pages. `views/lines.py`: the services page, where services, their questions and their extras are all edited.
- `copying.py`: duplicating an event, a group or a series. A new field on an event, or a new table that points at one, needs a decision there: does a copy keep it?
- `views/files.py`: the pull list. `views/notes.py`: calendar notes.
- `surveys.py`: who may answer a client's survey, what it asks and what the answers come to.
- `reports.py`: who owes a crew chief report. `views/reports.py`: writing them, crew notes and reminders. `reminders.py`: sending one.
- `views/flow.py`: details, hours, the event page (`viewevent`, template `uglydetail.html`, a partial per tab in `partials/_event_tab_*.html`), and the client's Workday form. `jobs.py`: the scheduled jobs.
- `views/mkedrm.py`: New and Edit (one view, `eventnew`). Neither has services: a new event goes on to the services page, or a rental of LNL's gear (a kind with `priced_by_gear`) to its pull list, where its lines are priced. `views/copies.py`: Duplicate. `views/list.py`: the event list. `views/my.py`: `/my/` pages. `views/orgs.py`: clients. `views/indices.py` and `home.py`: Home.
- `office_hours.py`: officers' office hours, one set per term, and who shows (only people on exec). The calendars, the profile page and the API all ask it.
- `terms.py`: WPI's terms, which term a day counts in (breaks included), and the terms and breaks on calendars. Ask `terms.term_for`, never compare dates to term letters yourself.
- `perms.py`: the object permission rules. `entries.py`: what goes on each calendar. `cal.py`: the feeds, calendar JSON and invites drawn from it. `signals.py`: the "you're on the crew" notice.

## Rules that are easy to break

- **Two event models.** `Event2019` is every current event; `Event` ("2012 Event") is old and only read. Code that only applies to one checks `isinstance(event, Event2019)`. Anything that points at an event points at `BaseEvent`. New code never makes a 2012 event.
- **Finance depends on these models.** Bills are `finance.models.Billing` and `MultiBilling`, and finance reads `Event2019.cost_total` and its parts, `is_sga_funded`, `workday_fund` and `worktag`. Before changing fields, relations, pricing or migrations 0017 and 0019, read `docs/plans/events-overhaul-dependencies.md`.
- **Pricing properties are billing, and finance has a copy.** Port any change to `finance/activity.py` and run `events.tests.test_pricing` and `finance.tests.test_activity`. Prices freeze when a quote is made or the event is billed (`pricing.py`): read `line.cost` and `event.rental_fee_percent`, never the price list, and never set a frozen price yourself. A change to `cost_total`, `cost_total_pre_sga`, `lnl_services_subtotal`, `rental_fee_total`, `get_discount_values` or `get_fee_values` changes what clients are charged. There are two discount systems; every event made since the switch has `uses_new_discounts`.
- **Ask for object permissions.** Views check `request.user.has_perm('events.x', event)`, which is true for the global permission or for a person tied to the event (`perms.py`). Checking only `has_perm('events.x')` locks crew chiefs and clients out of their own events. A new menu entry in `data/navigation.py` gets the same permission the page checks.
- **Change a status only with `events.workflow.move`.** Never set `state` yourself: `move` checks the move and writes the status log, which Reopen and Unreview read. `event.closed` and the like only answer from the status, so a query filters on `state`, with the shared filters in `states.py`. Ask `workflow.allowed(user, event, to)` first.
- **A message about a status change is a row in `notices.NOTICES`**, never sent from a view. Send it only through `move`, which waits until the change is saved.
- **Anything else the crew or exec are told goes through `tell.py`.** A view or a signal uses `tell` and `tell_exec`, which wait until the change is saved and log a failure, so a mail server that is down never stops someone being assigned. A scheduled job uses `tell_now`, `tell_exec_now` and `tell_hp_now` (the Head Projectionist's list, for films), and works through its rows with `data.jobs.each`, so one bad row doesn't hold up the rest. In a test, wrap what sends in `captureOnCommitCallbacks(execute=True)`.
- **A new place that makes events calls `making.prepare` and `making.settle`**, so it can't forget the price list, the LNL contact, the payer or the discounts.
- **A new list is an entry in `lists.LISTS`** with a link in `data/navigation.py`, never a view of its own.
- **A closed event refuses every change except hours and crew chief reports** until it is reopened. New views that change an event check `event.closed` first. Nobody can check in to or out of one, so nothing closes an event by itself while it is in `checkin.not_over`.
- **Ask `events/visibility.py` who can see an event**, never the fields: `visible_to(user, events)` for a list, `public(events)` for anything with no login, `can_view(user, event)` for one page. Events start as officers only, and confirming one shows it to whoever its kind says. A new list must filter; warnings count hidden events without naming them. `event_view_sensitive` is a different permission; it shows internal notes, not hidden events.
- **What a client pays is for officers to set.** Services and other charges take `adjust_event_charges` on the event, which crew chiefs have. The price list, fees, discounts and SGA-funded take the site-wide `edit_event_fund`. A client can edit their own event, so check a new field on the form against this.
- **Nobody is put on a client without being asked for**, because its people see its billing. `clients.not_members_of` says who to ask about.
- **Read a kind's boxes, never its name** (`EventKind`: `needs_crew`, `counts_in_stats` and the rest). Kinds are edited in the admin. When code must pick a kind, use `EventKind.for_purpose`. The same goes for projection: an event is projection when its kind is a film (`events.models.HAS_PROJECTION`, `projection_filter`, `events_with_projection`); `Category.is_projection` only says which services are projection's.
- **A list of events marks the films** (projection) with the site's purple bar: the `projection_marks` template tags, which ask once for the whole list (`models.events_with_projection`). Calling `event.has_projection` in a loop is a query per row; `assertQueriesHold` (`data/tests/util.py`) tests that a page asks no more with five rows than with two. The rules are in `DESIGN.md`, "The two sides".
- **Someone on an event's crew is one `Position` row per department**, a crew chief or assigned crew (`Position.tier`), with a free-text `role` and its one department (a single `PositionArea`; `position.department`, `position.is_lead`). Someone in two departments has two rows. Stagehands have no row: a `CrewSignup`, or just a check-in. Read the tier and the department, never the role: it is free text with no list behind it, and nothing checks a role against trainings. A crew chief must be Active, Alumni or Officer (`crew.may_be_chief`), with no override. A department's **lead** is only a label: it changes no rights, reports or emails. `event.chiefs` is the crew chiefs, `crew.chiefs_of(user)` what someone is chief of, and every chief owes a report. One row per person per department: kept in code, not the database (the department is in its own table), so check before adding (`crew.on_in_department`, `interest.assign`, `crew.copy_to_event`), and remember a person can have several rows on one event when you list or tell them. Where someone is expected is `crew.calls_of`, who came is `crew.turnout`. "Needs a chief" is `crew.chief_gaps`, with `lists.needs_chief` its filter: no chief, a booked department no chief covers, or a chief still wanted. The plan is `docs/plans/crew.md`.
- **Every film is projection, and nothing else is**, whatever services an event books (`docs/plans/projection-by-kind.md`). A film books its film's format as a service (`projection.film_showings.book_format`), LNL's own too, and an Event that books a projection service (a film on the quad) is Event Production's. Ask `event.has_projection` or `HAS_PROJECTION`, never the services. `BOOKS_PROJECTION` is only for finding Events that may be films.
- **Hours are written at check-out**, by `crew.file_hours`, one row per person, event and category. What they can go under is `crew.categories_on`, for check-out and typed hours alike. Checking in makes none. Use it rather than `Hours.objects.create`: the database can't enforce that rule for rows with no service.
- **Leave drafts out of everything.** A `CCReport` with `draft` set belongs to its author alone and counts as missing. Use `event.submitted_reports`, or filter `draft=False`. A report can be on a group, with no event.
- **Category names are looked up in code** (Lighting, Sound, Projection, Misc, Rigging, Power): the old discount (finance's copy too), service icons, a 2012 event's extras, and search's service filter. Renaming one in the admin changes prices and pages.
- **Edits notify people.** Editing an event emails the VP list, the Head Projectionist for a film, the Treasurer once reviewed, and chiefs subscribed to the changed fields (`tell.following`, the person's Preferences). Test events notify nobody.
- **Imports from finance go inside functions** (finance imports events at the top). `events/admin.py`, `events/views/mkedrm.py` and the `price_drift` command are the top-level exceptions.
- **django-reversion:** an event, its groups, programs, places, crew rows, extras, one-offs, calendar notes and clients are registered; most rows that point at an event (services, hours, reports, files, the pull list, sign-ups) are not. A page that changes those saves the event too, so its history has the change. Anything a page puts in a revision itself (`reversion.add_to_revision`) must be registered.

## Old code

`Event` (2012) is read-only history: its pages matter only when somebody opens an old event. The watson registrations are unused. Don't build on either. The workorder form clients used is gone, and its replacement is a project of its own (2.4 in the overhaul plan).

## Known oddities (see "Known oddities" in the reference page)

- Rentals are not in the price of an event on the old discount system.
- On an event with several clients, only every other one's associated people are let in (`perms._leads_to`).
