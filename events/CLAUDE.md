# Events

Events are what LNL is asked to do and everything recorded about doing it: the request, services and price, crew chiefs and crew, hours and check-in, crew chief reports, attachments, the client's survey, and clients. Most of the site reads these models, and finance bills from them.

**`docs/reference/events.rst` is the source of truth**: the words, the two event models, an event's life, the price, who can do what, and the pages. Read the parts that bear on your change. `docs/develop/architecture.rst` explains the permission layers. Any change to how events work updates the reference page.

## Where the code is

- `models.py`: `BaseEvent` and its two subclasses, clients, services and price lists, crew chiefs, hours, reports, attachments, survey, office hours, check-in.
- `workflow.py`: every status change (`move`), and which moves exist. `states.py`: the statuses. `notices.py`: who is told about each. `views/steps.py`: the pages that make the moves.
- `clients.py`: the yearly check of a client's details.
- `interest.py`: open positions and who wants them.
- `crew.py`: positions, sign-ups, check-in and hours. `views/crew.py`: their pages. `checkin.py`: when check-in is open.
- `pricing.py`: frozen prices and automatic discounts. `documents.py`: quotes and estimates as sent. `views/documents.py` and `views/lines.py`: their pages.
- `copying.py`: duplicating an event, a group or a series. A new field on an event, or a new table that points at one, needs a decision there: does a copy keep it?
- `reports.py`: who owes a crew chief report. `views/reports.py`: writing them, crew notes and reminders. `reminders.py`: sending one.
- `views/flow.py`: details, hours, the event page (`viewevent`, template `uglydetail.html`), and the client's Workday form. `jobs.py`: the scheduled jobs.
- `views/mkedrm.py`: New and Edit (one view, `eventnew`). `views/list.py`: the event list. `views/my.py`: `/my/` pages. `views/orgs.py`: clients. `views/indices.py` and `home.py`: Home.
- `perms.py`: the object permission rules. `entries.py`: what goes on each calendar. `cal.py`: the feeds, calendar JSON and invites drawn from it. `signals.py`: the "you're a crew chief" notice.

## Rules that are easy to break

- **Two event models.** `Event2019` is every current event; `Event` ("2012 Event") is old and only read. Code that only applies to one checks `isinstance(event, Event2019)`. Anything that points at an event points at `BaseEvent`. New code never makes a 2012 event.
- **Finance depends on these models.** Bills are `finance.models.Billing` and `MultiBilling`, and finance reads `Event2019.cost_total` and its parts, `is_sga_funded`, `workday_fund` and `worktag`. Before changing fields, relations, pricing or migrations 0017 and 0019, read `docs/plans/events-overhaul-dependencies.md`.
- **Pricing properties are billing, and finance has a copy.** Port any change to `finance/activity.py` and run `events.tests.test_pricing` and `finance.tests.test_activity`. Prices freeze when a quote is sent or the event is billed (`pricing.py`): read `line.cost` and `event.rental_fee_percent`, never the price list, and never set a frozen price yourself. A change to `cost_total`, `cost_total_pre_sga`, `lnl_services_subtotal`, `rental_fee_total`, `get_discount_values` or `get_fee_values` changes what clients are charged. There are two discount systems; every event made since the switch has `uses_new_discounts`.
- **Ask for object permissions.** Views check `request.user.has_perm('events.x', event)`, which is true for the global permission or for a person tied to the event (`perms.py`). Checking only `has_perm('events.x')` locks crew chiefs and clients out of their own events. A new menu entry in `data/navigation.py` gets the same permission the page checks.
- **Change a status only with `events.workflow.move`.** Never set `state` yourself: `move` checks the move and writes the status log, which Reopen and Unreview read. `event.closed` and the like only answer from the status, so a query filters on `state`, with the shared filters in `states.py`. Ask `workflow.allowed(user, event, to)` first.
- **A message about a status change is a row in `notices.NOTICES`**, never sent from a view. Send it only through `move`, which waits until the change is saved.
- **A closed event refuses every change except hours and crew chief reports** until it is reopened. New views that change an event check `event.closed` first.
- **Ask `events/visibility.py` who can see an event**, never the fields: `visible_to(user, events)` for a list, `public(events)` for anything with no login, `can_view(user, event)` for one page. Events start as officers only, and confirming one shows it to whoever its kind says. A new list must filter; warnings count hidden events without naming them. `event_view_sensitive` is a different permission; it shows internal notes, not hidden events.
- **Read a kind's boxes, never its name** (`EventKind`: `needs_crew`, `counts_in_stats` and the rest). Kinds are edited in the admin. When code must pick a kind, use `EventKind.for_purpose`. The same goes for projection: `Category.is_projection`, or `events.models.projection_filter`, `events_with_projection` and `projection_only_events`.
- **A list of events marks the ones with projection** with the site's purple bar: the `projection_marks` template tags, which ask once for the whole list (`models.events_with_projection`). Calling `event.has_projection` in a loop is a query per row. The rules are in `DESIGN.md`, "The two sides".
- **Someone's job on an event is a `Position`**, and its role's boxes say what that means (`CrewRole.is_lead`, `requires_active`, `category`). Never read a role's name. `event.leads` is the crew chiefs, and `crew.leads_of(user)` what someone leads. "Needs a chief" is `views.list.needs_chief` and `progress.chiefs_missing`: no lead position, or an open one.
- **Hours are written at check-out**, by `crew.file_hours`, one row per person, event and category. Checking in makes none. Use it rather than `Hours.objects.create`: the database can't enforce that rule for rows with no service.
- **Leave drafts out of everything.** A `CCReport` with `draft` set belongs to its author alone and counts as missing. Use `event.submitted_reports`, or filter `draft=False`. A report can be on a group, with no event.
- **Category names are looked up in code** (Lighting, Sound, Projection, Misc, Rigging, Power): the old discount, service icons. Renaming one in the admin changes prices and pages.
- **Edits notify people.** Editing an event emails the VP list, the Head Projectionist for projection, the Treasurer once reviewed, and chiefs subscribed to the changed fields (`mkedrm.clear_to_send`, the person's Preferences). Test events notify nobody.
- **Imports from finance go inside functions** (finance imports events at the top). `events/admin.py` is the one top-level exception.
- **django-reversion:** every event model is registered. A new model saved through these views must be registered too.

## Old code

`Event`, `WorkorderSubmit`, `EventMeetingForm`, `WorkorderRepeatForm`, the extras widgets, and the watson registrations are unused or read-only. Don't build on them; the events overhaul replaces them. The workorder itself is being rebuilt with that overhaul (see the root CLAUDE.md).

## Known oddities (see "Known oddities" in the reference page)

- Rentals are not in the price of an event on the old discount system.
- No template uses the `@123` link filters (`templatetags/at_event_linking.py`).
- The "events starting or ending now" email is off (`SEND_START_END_EMAILS`), and its address is not an LNL one. Check `EMAIL_TARGET_START_END` before turning it on.
