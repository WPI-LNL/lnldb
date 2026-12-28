# Events overhaul

Status: **Phases 1 and 2 built and gone over against this plan, reviewed by the maintainer 2026-12-16** on `events-overhaul` (from `claudes-plan`), one commit per item or stage; see Progress for what differs and "Going over it" for what was corrected. Still open: Phase 3 and Slack (deferred); the intake form (its own later project).

## The private addendum

The security details behind Phase 0.2 and 0.3, the bugs they fix, the production counts used to write the migrations, and the full decision log are in a private addendum, `docs/plans/events-overhaul-private.md`. It is kept out of git (each clone lists it in `.git/info/exclude`) until 0.2 and 0.3 have shipped to production, because the repository is public. Ask the maintainer for a copy. Where this plan says "see the addendum", the details are there. Never copy them into this file, a commit message or a pull request.

Working on it: branch off `claudes-plan` (see "Scope and order"), build one stage at a time starting with Phase 0 (0.2 first, then 0.3), stop for the maintainer's review after each, and keep this plan's decisions, Readiness checklist and Progress section current (the addendum too, for anything in it). This plan is committed with the stage it changes; the addendum never is.

## Goal

Make the events system describe how LNL actually works: different kinds of calendar items, multi-part programs, crew positions finer than a service category, one status that means one thing, money records that don't move after they are sent, and side effects that run on a schedule instead of when someone opens a page.

The work is phased so that each stage ships on its own, keeps finance's money records correct, and keeps the outside contracts working: the public `api/v1/` event list, the office-hours list (`HourViewSet`), the iCal feeds, and Slack and email notifications. The crew attendance API the old check-in kiosk used was removed with the API's token flow, so check-in has no outside contract: it is the site's own check-in pages, including the kiosk-style `crew_tracker` page.

Read first: `docs/plans/events-overhaul-dependencies.md` (what finance needs from events) and `finance/CLAUDE.md`.

## What the code looks like today

Checked against this branch on 2026-12-09. A requirements and analysis document written outside the repo was also used; where it disagreed with the code, the code wins.

- **Two event classes divided by schema age, not by kind.** `BaseEvent` (polymorphic) has the shared fields, `Event` is the 2012 shape, and `Event2019` is everything since. Check-in, Duplicate, the API and attendance work on `Event2019` only. Finance prices both shapes (`finance/activity.py`).
- **One event means one location, one time span and one bill.** `location` is required and the three datetimes are non-null. `EventOccurrence` (name, start, end) is the only way to split an event into parts.
- **Crew chiefs are modeled, and crew isn't.** `EventCCInstance` is one chief per category or service, and it holds the setup time and location too. Ordinary crew exist only after the fact, as `Hours` and `CrewAttendanceRecord`.
- **Status lives in two unconnected systems.** One is `event_status` (five values in `settings.EVENT_STATUSES`). The other is the flags `approved`, `reviewed`, `closed` and `cancelled`, each with `_on` and `_by`. A computed `status` property, finance's billing stage and the next-step line all derive status again. `approved` is what makes an event visible to members, and Approve also jumps the status straight to Confirmed.
- **Prices are computed live.** Editing a pricelist changes the total of events that are already billed. `Quote` stores a row of HTML every time the PDF is viewed.
- **Flags stand in for types.** These are `test_event`, `sensitive`, `billed_in_bulk` and `is_sga_funded`. Code spots a movie by the category name "Projection", and `projection/forms.py` hard-codes the location and times.
- **The survey is hard-coded columns** on `PostEventSurvey`. It is sent as a side effect of someone opening the event page within 30 days (`flow.py`, `send_survey_if_necessary`).
- **CC reports** can be edited until `CCR_DAY_DELTA` days after the event. They have no drafts and no autosave.
- **No client intake form.** The workorder wizard's URLs have been commented out since December 2024, and the dead-code cleanup removed its back end. Clients reach LNL outside the DB, and officers type events in by hand.
- **Scheduling:** `send_start_end` (in `emails`) and finance's `billing_digest` are management commands written for cron, but production's crontab runs neither (checked 2026-12-10). Nothing is scheduled.
- **Unmerged work on the remote** that overlaps this plan. It won't be merged (see 0.1):
  - `event-updates` adds a free-text `position` and an `is_bold` flag to `EventCCInstance`, makes `setup_location` nullable, and lets CC reports be edited on closed events. Its migrations (0015, 0016, a 0017 merge, and 0018) conflict with this branch's 0017 and 0019.
  - `event_file_urls` adds `EventResourceLink` (links to files kept elsewhere), as migration 0014.
- The remote has no `dev` branch (checked 2026-12-10); `claudes-plan` is about 144 commits ahead of `origin/master`.

### Bugs confirmed on this branch

| # | Bug | Where |
|---|---|---|
| B1 | Security; see the addendum. | |
| B2 | Security; see the addendum. | |
| B3 | Security; see the addendum. | |
| B4 | Hours from check-out use `delta.seconds`, so a span over 24 hours loses its days. | `events/views/flow.py` |
| B5 | Security; see the addendum. | |
| B6 | Prices aren't frozen. A pricelist edit changes an already-billed event's total. | `Event2019.cost_total` |
| B7 | With no "client to bill", the bill goes to the alphabetically first client. | `BaseEvent.org_to_be_billed` |

The outside analysis also reported these. Confirm each with a test before fixing it:

- One permission bug, listed in the addendum (confirmed 2026-12-10).
- An automatic discount stays after the service that earned it is removed (confirmed; fixed in 1.6).
- A ticked discount is worth $0 when the event has no pricelist (confirmed; fixed in 1.6).
- Duplicate hours rows, and the edit-hours page crashing on a person with hours in two categories.
- Deny then Reopen leaves the event canceled (confirmed 2026-12-10: Reopen only clears `closed`, `flow.py`, `reopen`).
- Check-out crashes on an event with no crew chief (confirmed 2026-12-10: `flow.py`, `checkout`, takes the earliest chief setup time).
- The 25Live lookup has no timeout and can fail half-way through a save (confirmed 2026-12-10, `mkedrm.py`).

## Principles for this work

- **Evolve `BaseEvent` in place and keep its primary keys,** reverse names (`billings`, `multibillings`, `subledger_entries`, `no_bill_needed`) and Workday fields. New events migrations go after 0020. Never edit a committed one.
- **Vocabularies are data.** Event kinds, crew roles, survey questions and location roles are admin-editable models seeded by a migration. Code branches on a kind's or role's flags, never on its name. That includes replacing the "Projection" name checks. **Statuses are the exception** (decided 2026-12-10): the workflow, the scheduled jobs and finance depend on exactly these statuses, so they are fixed in code (1.2).
- **Every data migration maps old to new losslessly and rolls back.** Rehearse each one on a copy of production (MariaDB 10.5) before calling it done. Write each mapping down in this plan.
- **Finance moves with events.** Any pricing change is ported to `finance/activity.py` in the same change, and the finance suite is run. Funding is never written as "student orgs pay $0". The real value is always shown.
- **Hard to get wrong, never impossible.** A missing payer, missing times or an unpublished event with crew assigned give warnings at the right status change, not refusals on every save.
- **Each new action gets a permission and an object-level check** (publish, call the rain plan, assign a position, accept a quote). Sensitive and test events stay hidden everywhere they are listed, including on Program and Group pages.
- **Boring code.** The maintainers are a few student volunteers.

---

## Phase 0: before the redesign

Small, independent changes. They can ship from this branch before any model work starts.

0.1 **Leave the unmerged branches unmerged.** Decided: this plan starts from this branch and builds what it needs fresh. `event-updates` and `event_file_urls` are not merged. Their ideas are covered by stages 1.5 (crew positions) and 2.5 (links to outside files). `duplicate-events`, `film_billing`, `add-avp` and `permissions-update` on the remote also overlap this plan (duplication, movie billing, an AVP group, permissions); they are not merged either, and their ideas are checked when the overlapping stage is built. None of these branches reached `master`, so production never ran their migrations, and no clean-up migration is needed.

0.2 **Fix the permission holes** B1 to B3 and the unconfirmed permission bug, and remove Approve's automatic adding of the event's contact to its client (S6; until 1.3, officers add people to clients by hand). The details are in the addendum.

0.3 **Private file storage (B5).** The details, the decisions and the move are in the addendum. Profile and officer photos (`ProfilePhoto`) and the home page carousel (`pages`) stay public. The finance part follows `finance/CLAUDE.md` and runs the finance suite.

0.4 **Check-in fixes** that don't depend on the redesign: B4, the crash when an event has no chief, and the hours uniqueness crash.

0.5 **Stop price drift on billed events (B6, narrow fix).** Once an event has a bill, editing a price that it uses warns ("This pricelist is used by N billed events") and offers to make a new pricelist instead. Pricelists are edited only in the Django admin (`events/admin.py`), so this is a `ModelAdmin` change. Stage 1.6 replaces this with frozen line prices.

0.6 **Regression tests** for each bug above.

0.7 **Show categories instead of service shortnames.** (Decided 2026-12-10.) The shortnames (`L1`, `S2`, `P1`, `16`, `DP` and so on, `Service.shortname`) are old codes that no longer mean anything to anyone. Everywhere they are shown, show the event's distinct categories instead, for example "Lighting, Sound".
  - Where: the services column in the events list and the public events page, the event-notice emails (client and CC versions), the event PDF, the meeting view, the org and user detail pages, the iCal description, the billing email, the chief's setup entry title on calendars, and the crew-chief summary (`[L1]` after each chief's name becomes the category).
  - The `[L1] [S2]` prefixes built into event names by the model go too.
  - `Category` is already an admin-editable table, so no new vocabulary is needed. The order is the category's own order. If `Category` has no order field, add one in a new migration.
  - `Service.shortname` stays in the database for now. Nothing displays it, and the services table and admin can show the service's long name instead. It is removed in 1.9.
  - This also clears the way for 1.5, where A1 and A2 become crew role names and would otherwise clash with the `A1` and `A2` service codes.

0.8 **Stop requiring crew chief setup time and location** (decided 2026-12-10, see 1.3). `EventCCInstance.setup_location` becomes nullable in a new migration, both fields become optional in the forms, and the emails stop showing them when empty. Setup is planned as an occurrence named "Setup". Check-in (`checkin_events` in `events/views/flow.py`) opens today at the earliest chief setup time, so it changes in the same item: it opens at the earliest start among the event and its occurrences (and any chief setup time still set), and closes five hours after the latest end, as today. Check-out (`checkout` in the same file) also reads the earliest chief setup time to clamp the check-in time, and crashes when there is no chief; it uses the same window. This fixes the crash on an event with no chief (0.4). There is no extra lead-in before the earliest start (decided 2026-12-10): when setup crew are called before the show, the event needs a Setup occurrence (or an old chief setup time) for them to check in at setup.

0.9 **Give the 25Live lookup a timeout** (decided 2026-12-10, F4: 25Live is still used). A slow 25Live then fails the lookup with a message, instead of hanging or failing the save half-way. Moving the lookup off the save path comes with the scheduled jobs.

0.10 **Print a quote as an estimate** (decided 2026-12-10). The bill PDF puts QUOTE in its top corner before review and INVOICE after (`site_tmpl/pdf_templates/bill-itemized*.html`, `pdfs/views.py`, `generate_event_bill_pdf`). Before review, the PDF can be printed with ESTIMATE in that corner instead, chosen when opening it (for example a "Print as estimate" button beside the quote button). Nothing else on the document changes. 1.6's documents keep this as the Estimate.

0.11 **Check the activation category rule** (decided 2026-12-10). The club's rule is at least 5 events in the term, including at least one each of sound, lighting and projection. The secretary's activation list (`accounts/views.py`, the secretary dashboard) checks only the 5 events, 3 meetings and PIT 1, never the categories. It now also checks the categories: a candidate with enough events but a category missing is listed separately with what is missing ("missing: projection"), like those waiting on PIT 1.
  - Which categories are required is a "required for activation" tick box on the existing `Category` table, edited in the admin, never a list in code. A data migration ticks Lighting, Sound and Projection (and the seed does the same for new installs).
  - An event counts for a category when the person has an hours row on it in that category (the row's own category, or its service's category) with hours in it.
  - It reads today's hours rows, so it doesn't wait for the redesign.

## Phase 1: the model

The stages are in dependency order. Each stage is a separate branch and review.

### 1.1 Event kinds

An admin-editable `EventKind` table, seeded by a migration. `BaseEvent.kind` is a foreign key. Flags (names illustrative):

| Flag | Meaning |
|---|---|
| `billable` | can have line items, estimates and invoices |
| `needs_crew` | appears where crew is found and assigned |
| `client_facing` | sends client emails and surveys |
| `checkin_allowed` | crew can check in |
| `counts_for_activity` | hours and attendance count toward member activation (the only flag activation reads) |
| `times_required` | if false, the item can be date-only or all-day |
| `default_visibility` | the visibility an event of this kind moves to when it is Confirmed (below) |
| `counts_in_stats` | false for Test/Joke, so they never appear in finance's figures or the club's stats. Activation reads `counts_for_activity` instead; Test / Joke has both off |
| `needs_cc_report` | the event's leads owe a CC report, and missing ones count on the Hall of Shame. Seeded on for Event and Movie, off for Rental, Internal, Placeholder and Test / Joke (decided 2026-12-10) |
| `default_payer` | optional organization filled in as the payer on a new event of this kind; can be changed on each event. Added in 1.3, with the payer field |
| `default_lnl_own` | whether a new event of this kind starts with "LNL's own event" ticked (1.3, F6); on for Movie. Added in 1.3 |
| `default_lnl_contact_position` | optional officer position (an `Officer` row, such as Vice President for Event or Head Projectionist for Movie) whose holder fills in as LNL Contact on a new event of this kind (see 1.3). Left empty by the migration, since a new database has no `Officer` rows when it migrates; set in the admin |
| `default_location`, `default_start`, `default_end` | optional; filled in on a new event of this kind and editable on each event (replaces the hard-coded values in `projection/forms.py`) |

**Visibility** is a field on each event, not a kind. It replaces three flags that each partly hide events today (`approved` doubling as "published", `sensitive` and `test_event`):

| Visibility | Who sees the event | Replaces |
|---|---|---|
| Public | anyone: the public API, public calendar and iCal feeds | approved, not sensitive, not test |
| Members | signed-in members only | new |
| Involved | its crew, its client, and officers with `view_hidden_event` (not `event_view_sensitive`, which only shows internal notes) | `sensitive` |
| Officers | officers only. Used for events not yet Confirmed; no kind defaults to it (decided 2026-12-10) | not yet approved, or `test_event` |

Every new event starts at Officers. At Confirmed it moves to its kind's default (1.2), and an officer can change it by hand on any event at any time. Sensitive events use Involved. So the only events officers alone see are ones not yet Confirmed and ones set that way by hand. Whatever the visibility, the event's requester, the members of its clients and the people in its positions still see it on their own pages; visibility decides who else does. Programs and Groups don't affect it (G8, 1.4).

Seed list (decided 2026-12-09, except where marked):

| Your list | Kind | Notes |
|---|---|---|
| Event | Event | Default visibility: Public. |
| Movie | Movie | Default visibility: Public (decided 2026-12-10); a movie for another organization can be set lower by hand. Fixed location and times come from the kind's defaults, not from `projection/forms.py`. Starts with "LNL's own event" ticked (decided 2026-12-10, M5 and F6), because LNL's own weekend movies are hosted internally and their showing rights are paid through LNL's SGA funding request. A movie shown for another organization is the same kind with that organization set as the payer (see 1.6 for how it is priced). |
| Internal Movie | Movie, with visibility Members and "LNL's own event" ticked (1.3) | Decided: not its own kind. Confirmed 2026-12-10 (M13): stays a Movie, as an "Internal showing" sub-type, so it counts in movie stats. |
| Rental | Rental | Gear only, no crew or a small crew. Billable. Sub-rentals matter most here. Default visibility: Members (decided 2026-12-10). |
| Internal Event | Internal | With a sub-type for training, setup, strike or maintenance, from an admin-editable `EventSubtype` table (kind, name, order, optional default visibility), seeded by the migration (decided 2026-12-10). The seed also gives Movie one sub-type, "Internal showing" (Members visibility, M13). Other kinds can be given sub-types later in the admin. Not billable; counts for activity. Default visibility: Members. |
| Placeholder | Placeholder | No crew, not billable, times optional. Covers FYIs and events we're not doing but want on the calendar. Default visibility: Members (decided 2026-12-10), so the public calendar never shows events LNL isn't doing. |
| Joke and Test | Test / Joke | Decided: one kind. Can have crew. Not billable, never counted in finance or stats (including activation hours). Default visibility: Members (decided 2026-12-10, replacing the earlier "tests default to Officers"). A test that should stay hidden is set to Officers by hand. |
| WPI academic days | not an event: a `CalendarNote` | Decided. Title, date range and audience. It appears on calendars only, never in event lists, stats or finance. Typed in by hand in the admin, with a "copy to next year" action that shifts last year's notes forward a year; importing WPI's academic calendar may come later (decided 2026-12-10, N1). |

**2012 events are read-only history** (decided 2026-12-10, D12). `Event` rows are not converted into the current shape. They get a kind, a status and a visibility like every other event, so lists, calendars, search and finance treat all events the same, but they are not edited in the new pages, and the new features (nesting, positions, line items, documents) are built for the current shape only. Finance keeps pricing them through their own path in `finance/activity.py`.

Migration:
- Every existing event becomes Event, Movie or Test / Joke (`test_event`). Movie means every service on the event is in the Projection category; an event with a projector and other services (a concert with a screen) stays Event. The rehearsal counts these mixed events and they go on the list of likely ones for officers to check. Existing rentals and internal events can't be told apart in the data, so they become Event, and officers change their kind by hand afterwards (decided 2026-12-10). A page or admin filter lists likely ones by name ("rental", "training" and similar) to help, without changing anything itself.
- Visibility is set from the old flags: `test_event` → Officers, `sensitive` → Involved, not `approved` → Officers, otherwise Public. Existing test events stay Officers even though the kind now defaults to Members, so nobody sees an old event they couldn't see before. The migration marks every test **and every sensitive** event as set by hand, so confirming one never publishes it.
- **1.1 moves every reader of "is this published?" onto the visibility field**: the API (`api/views.py` filters on `approved`), the calendars and feeds, the lists and the public pages. After that, `approved` means only "LNL agreed", which is how finance reads it (`finance/activity.py`), and from 1.2 it is synced from the status alone. Syncing it from visibility as well would make the two disagree for "confirmed, keep hidden" and "made visible early". `sensitive` and `test_event` stay in sync with the visibility and kind until their readers move, and are removed in 1.9.
- Every "Projection" category-name check in events and finance is replaced with a kind or category flag. Finance's revenue split by category (the projection account split) stays on the service's category, never the event's kind.

**How movies work** (from the maintainer, 2026-12-10). Four cases, all the Movie kind unless noted:

| Case | Payer | Services | Rights |
|---|---|---|---|
| LNL presents a film to a public audience (the weekend movies) | none: "LNL's own event" ticked (the kind's default) | $0: LNL doesn't charge itself | paid through LNL's SGA funding request; not billed to anyone |
| LNL shows a film to an internal audience, for training or maintenance; not public | none: "LNL's own event" ticked | $0 | none: internal showings need no rights |
| A client asks LNL to show a film to a public audience | the client | Digital Projection, $50 a showing | passed on at cost if LNL gets the rights; none if the client handles them |
| The same, for a client with the 100% SGA-funded discount | the client | $0 after the discount | still passed on at cost (pass-through costs are never discounted) |

- **One Event per showing** (decided 2026-12-10): each showing has its own crew. A weekend's showings of one film are a **Group** ("Dune", with its Friday, Saturday and Sunday showings, one payer), and a term's weekends can sit under a **Program** ("C-term Films").
- **Movies need a CC report** (decided 2026-12-10): `needs_cc_report` stays on for Movie.
- **The bulk movie form** (`projection/forms.py`, `BulkCreateForm`) gets a "Who is showing?" choice (decided 2026-12-10). Today it bills every showing to the organization picked, adds a $50 Digital Projection service to each, and never sets SGA-funded, so it is wrong for LNL's own showings and needs every showing edited by hand for an SGA-funded client.
  - **LNL:** "LNL's own event" ticked, no payer needed, no service lines.
  - **Another organization:** the organization is the payer, each showing gets Digital Projection, and an "SGA-funded" tick box is set on every showing it makes. In 1.6 it also asks whether LNL gets the rights, with the estimated rights figure.
  - Lands in 1.3, with the "LNL's own event" tick box. Once 1.4 is in, it also makes the weekend's Group and puts it under a term Program. Its hard-coded location and times move to the Movie kind's defaults.
- **The internal showing is a Movie** (decided 2026-12-10, M13), because internal showings count in movies-shown stats and reports. It is a Movie with an "Internal showing" sub-type that defaults to Members visibility; it has "LNL's own event" ticked from the kind, so it gets No bill needed and closes on its own after review (M8 to M10). It owes a CC report like any Movie (decided 2026-12-10, M14), so no override is needed.

### 1.2 Statuses

- One `state` field with fixed codes defined in code (decided 2026-12-10): the workflow, the scheduled jobs and finance depend on exactly these statuses, so an admin who renamed or deleted one would break them. Their labels and order are in code too. It isn't called `status` because `BaseEvent.status` is already a computed property that about a dozen templates and the calendar's CSS classes read (including billing words such as "Awaiting Payment"); that property stays until its readers move.
- A `StatusChange` log: who, when, from, to and a note.
- Transitions are checked in one function (`events/workflow.py`), not in views. **Every writer goes through it**, including finance's Close on the Billing page (`finance/billing.py`, which sets `closed` itself today) and the event page's Close; both change in this stage. The allowed moves are the table below (W1).
- **Each transition has its own permission**, so one step can be delegated to, say, an AVP without granting the rest. For now every exec member holds all of them (decided). Existing permissions are kept under their names, since renaming would drop grants: `approve_event` is Confirm, and `decline_event`, `review_event`, `cancel_event`, `close_event` and `reopen_event` already exist and are held by Officer. New ones (for example for Accept, Unreview and "Bill cancellation costs") are added beside them. They are granted to the "Officer" group by a data migration written like finance's `0006_officer_finance_permissions`, not through fixtures, which never reach production (and `docs/plans/dev-data.md` retires `fixtures/groups.json`). There is no AVP group today: delegating one step means granting its permission to a person, or to a new group, in the admin.
- Every kind uses the same lifecycle, including kinds with no bill. Kinds with no bill never need a document. (Decided: they don't skip straight to Confirmed.)

**Status and documents are tracked separately.** The status says how committed both sides are. Whether an estimate or quote has been sent, accepted or revised is shown from the documents themselves (1.6). That way "we're doing it, priced on an estimate" can be recorded without a quote. (Decided 2026-12-10, with D4.)

| Status | Meaning | Replaces |
|---|---|---|
| Expected | We know it is coming; the client hasn't asked yet (a yearly event, an FYI from a partner office) | Pre-Request |
| Requested | The client has asked; LNL hasn't committed | Prospective |
| Accepted | LNL has said it will do it, and the client hasn't committed yet. Pricing may be only an estimate, or nothing yet. Decided 2026-12-10: kept, so exec can tell events waiting on the client from requests waiting on LNL. | Incoming |
| Confirmed | Both sides are committed. A quote may or may not have been accepted. | Confirmed and `approved` |
| Happened | Over; waiting on CC reports, hours and review. Set by a scheduled job. | new |
| Reviewed | Reviewed for billing; finance takes over | Post Event and `reviewed` |
| Closed | Paid, or nothing owed. Locked, except CC reports. | `closed` |
| Declined | LNL said no | Deny, which today sets canceled and closed |
| Canceled | Called off after being requested. The log keeps the status it was canceled from, so "canceled after confirmed" is countable without a separate status. | `cancelled` |

**Allowed moves** (W1, decided 2026-12-10). Anything not listed is refused; the officer reaches it through the listed moves. Each move has its permission (above) and goes in the status log.

  | From | To | How |
  |---|---|---|
  | Expected | Requested, Accepted, Confirmed, Canceled | by an officer (Cancel: see CX1) |
  | Requested | Accepted, Confirmed, Declined, Canceled | by an officer |
  | Accepted | Confirmed, Canceled, back to Requested | by an officer |
  | Confirmed | Happened | by the scheduled job once the end has passed, or by an officer early |
  | Confirmed | Reviewed | by `review_event`, with a warning ("this event hasn't happened yet") and a reason |
  | Confirmed | Canceled, back to Accepted | by an officer |
  | Happened | Reviewed | by `review_event` (an event, or a Group in one step) |
  | Happened | back to Confirmed | by an officer, if it was marked early or its date moved |
  | Reviewed | Closed | by the Treasurer from the Billing page, or the scheduled job for $0 and no-bill events |
  | Reviewed | the status before the review | Unreview, by `review_event`, only while no bill exists. Read from the log: Happened usually, Confirmed after an early review, Canceled after "Bill cancellation costs" |
  | Closed | Reviewed | Reopen, by an officer (warns when a bill is paid) |
  | Canceled | Reviewed | "Bill cancellation costs", by `review_event`, with a reason (below) |
  | Canceled, Declined | the status before | Reopen (below) |

  - **Visibility on other moves** (V1, decided): moving back keeps the visibility as it is; it only changes automatically at Confirmed. A Canceled event drops off the public calendar and the API and stays on members' pages, marked Canceled.
  - **Who can cancel** (CX1, decided): officers, any event; the requester and members of its clients, their own event before it has Happened, with exec notified. Chiefs and the event's creator no longer hold `cancel_event` on their events.
  - **Accepting a quote doesn't confirm the event** (decided). The client's acceptance is recorded on the document (1.6) and exec is notified; an officer then confirms, which shows the usual warnings and the visibility it will set.
  - **Declined is only for saying no before LNL has said yes** (decided). Once an event is Accepted or Confirmed, backing out is Canceled, by either side: the Cancel dialog asks who called it off (the client or LNL), and the log keeps it, so "LNL backed out" is countable without its own status.
  - **Reviewing before the event is over** is allowed with a warning and a reason (decided), as the Group review already does. Today's review allows it silently.
  - **Unreview** is new (decided): today a wrong review can't be undone in the site. It returns the event to the status it had before the review. Once a bill exists, the bill is dealt with first.
  - **No Cancel from Happened onward** (decided). A no-show where LNL set up anyway is billed or written off, not canceled. Today's Cancel refuses only closed events.
  - **Moving backwards** (Confirmed → Accepted, Accepted → Requested) is kept for the rare case (decided), instead of canceling and reopening, which would leave a misleading log.
  - **Cancellation costs are billed case by case** (decided 2026-12-10). A sub-rental already paid for and not refundable is passed on to the client; LNL's own services are billed after a cancellation only when crew had started setting up. Finance never bills a canceled event today (its lists drop `cancelled`), so this is new:
    - "Bill cancellation costs" on a Canceled event opens the review dialog: the officer removes the lines that aren't owed, keeps the rest, gives a reason, and the event goes to Reviewed and on to billing like any other. A $0 result stays Canceled.
    - The event keeps a "canceled, costs billed" mark, so stats, the Hall of Shame and "events that ran" still treat it as canceled, while finance's Billing page and income treat it as billable. That is a finance change: made under `finance/CLAUDE.md`, with the finance suite run and the Treasurer's OK on how it shows in finance's reports.

- **No Postponed status** (decided). A postponed event is canceled and a new one made, as today. The duplicate dialog (1.8) can link the new event to the canceled one ("rescheduled from").
- **Confirming warns, never refuses** (decided), when any of these is missing: a client or payer, times, a location. On a billable kind it also warns when no quote has been accepted ("Confirmed on an estimate"). Each warning can be passed with a reason, which goes in the status log.
- **Reviewing warns** about missing CC reports and hours, and never refuses (decided). Sometimes they never come in.
- **A quote revised after Confirmed** leaves the event Confirmed (decided). The event page shows "Revised quote not yet accepted" until the client accepts it. Small tweaks after confirmation are normal.
- **Visibility follows status** (decided). On Confirmed, and not before (decided 2026-12-10), the event's visibility moves to its kind's default (for example Public for an Event, Members for an Internal), unless an officer has set the visibility by hand. An officer can make an event visible earlier, at any status, by setting it by hand. Once set by hand, it never changes on its own. The confirm dialog shows the visibility it is about to set, with a "keep hidden for now" choice.
- **Scheduled jobs** (decided 2026-12-10). One cron line runs everything the site does on a schedule; everything else lives in the app.
  - One management command, `run_scheduled_jobs`, in `data` (it is site-wide, not only events). The server runs it every 15 minutes from the `lnl` user's crontab. That one line is the only setup outside the app.
  - Each job is defined in code with how often it is due. The command runs the jobs that are due and records when each last ran, so a weekly job runs once a week however often the command runs. Adding a job is a code change, never a server change.
  - Every job is safe to run twice: it checks whether its work is already done (the event already Happened, the email already sent).
  - Runs can't overlap: the command takes a lock and exits quietly if the last run still holds it. Each job runs in its own `try`, so one that fails is logged and reported in the admin, and the others still run.
  - A job is due either every so often (every 15 minutes) or at a time of week ("Monday 8 AM"); the second runs on the first command run after that time, once.
  - The admin shows when each job last ran and warns when the command hasn't run for an hour, so a cron line that silently stops gets noticed.
  - The two existing commands move into it: `billing_digest` (finance, Monday 8 AM) and `send_start_end` (in `emails`). Their own commands stay for running by hand and with `--dry-run`. **`send_start_end` stays off for now:** `SEND_START_END_EMAILS` is off and `EMAIL_TARGET_START_END` is an outside address, not LNL's, so its job is added only once the maintainer fixes the target. (Removed instead on 2026-12-17, with the email itself.)
  - The first job: Confirmed → Happened once the end time has passed, logged in the status log as set by the system. Later jobs are added by 1.7.
  - **Documentation is part of the change** (the maintainer asked for it): `docs/develop/deploy.rst` gets a "Scheduled jobs" section with the exact crontab line, how to install it with `crontab -e`, how to check it with `crontab -l`, and a table of every job (what it does, how often, which app owns it, how to run it by hand). `docs/reference/finance.rst`'s billing digest section is changed to point there instead of giving its own cron line. Each later job is added to the table in the change that adds it.
- "Needs crew", "late", "awaiting payment" and "paid" stay computed, not statuses.
- **Compatibility:** `approved`, `reviewed`, `closed` and `cancelled` (with `_on` and `_by`) are kept in sync from the status until every reader has moved, because finance reads `reviewed` and `closed`. Nothing writes them directly any more (see `events/workflow.py` above). They are removed in 1.9.
- **"Not ours, keep on calendar"** (decided 2026-12-10). When an Expected or Requested event turns out not to be LNL's work but still happens (the client hired an outside company), an officer changes its kind to Placeholder on the same event, with a reason. Its visibility moves to the Placeholder default (Members) at the same time, unless set by hand, so it reaches the members' calendar even though it never reaches Confirmed. The change and the status it was at go in the status log, so lost yearly events stay countable. The event keeps its row, history and calendar entry, drops out of crew and billing lists, and next year's "did we do this last year?" finds it with the reason. It is not canceled and re-made.
- **Closing events with nothing to bill** (decided 2026-12-10). An event whose kind has `billable` off (Internal, Placeholder, Test / Joke), or a billable event with No bill needed, still goes Happened → Reviewed by hand, as today, so someone checks hours and reports. Once it is Reviewed, the scheduled job closes it, logged as set by the system. Finance integration:
  - Finance's Billing page only lists billable kinds. A non-billable event never appears as "ready to bill" and never needs the Treasurer's No bill needed (`NoBillNeeded` is for billable events only).
  - Closing is what releases the event's linked costs from "Event costs awaiting payment" (finance already treats Closed as done), so supplies bought for a training reach the normal figures once it closes.
  - Finance's reports (`calculators.py`) show a non-billable event as "Not billable", not as "Not billed", so it never looks like missing revenue. Stats keep reading `counts_in_stats`, and activation `counts_for_activity`.
  - **Any billable event that comes to $0 at Reviewed** gets No bill needed recorded automatically and closes (decided 2026-12-10, M10). Reviewing for billing is the check against pricing mistakes: the VP reviews events and the Head Projectionist reviews movies before anything reaches the Treasurer. So the review dialog says it plainly: "This event comes to $0. It will be marked No bill needed and closed." The reason is filled in from why it is $0: "SGA-funded" when the student-org discount covers it, "LNL's own event" when that box is ticked, otherwise "Billing not applicable" with the reviewer's note. The reviewer can still go back and fix the lines first.
  - Billable events with No bill needed (for example LNL's own movies) also close on their own once Reviewed (decided 2026-12-10, M9: the Treasurer doesn't want a last look at $0 events). Billed events are closed by the Treasurer from the ready-to-close list once paid, as today.
  - The job closes only events that reached Reviewed by a review. An event reopened by hand from Closed is left alone until someone reviews or closes it again.
  - **A closed event still takes hours** (decided 2026-12-10), as it already takes CC reports: forgotten check-out fixes and typed hours (1.5) can be added after an automatic close. Everything else on it stays locked.
  - **The survey stops refusing closed events** in this stage (`events/views/my.py` excludes them today); it needs only the event to have ended. Otherwise a $0 event's client would lose the survey as soon as the event is reviewed, until 1.7a replaces it.
  - Ported to finance in the same change, with the finance suite run, `docs/reference/finance.rst` and `docs/help/finance/` updated.
- **Notifications until 2.7** (confirmed 2026-12-10). 1.2 moves today's messages onto the new transitions unchanged, and adds only what the new statuses need. 2.7 later makes them declarative.

  | Transition | Sent today (where) | In 1.2 |
  |---|---|---|
  | → Accepted | (no such step today) | Nothing. The officer tells the client, as with Approve today. |
  | → Confirmed (today: Approve) | Email "has been approved" to the VP list. No client email. Also adds the event's contact to its client automatically when the event has one client (`events/views/flow.py`, `approval`). | Same email. The automatic adding of the contact is already gone (Phase 0, S6). |
  | → Declined (today: Deny) | Optional email to the contact with the reason, BCC the VP list | Same |
  | → Canceled | Optional email to the contact ("notify" tick box), BCC the VP | Same, plus a notice to anyone in a position on the event |
  | → Happened | (no such step today) | Nothing. Report and hours reminders come with 1.7. |
  | → Reviewed, → Closed | Nothing | Nothing |
  | Reopen | Nothing | A notice to anyone in a position on the event that it is back on (decided above) |
  | Not a transition: chief assigned | Email with the work order PDF and a calendar invite, and/or Slack DM, per the chief's preferences (`events/signals.py`) | Unchanged until 1.5, which moves it to "assigned to a position" |
  | Not a transition: event edited, attachments changed, worktag entered, start and end | Email and Slack per preferences (`mkedrm.py`, `flow.py`, `send_start_end`) | Unchanged |

- **Reopen from Closed**, the common case today, returns the event to Reviewed and clears the old `closed` flag, logged with a reason. When the event has a paid bill the dialog warns first. The automatic close leaves it alone (above).
- Reopen can bring an event back from Canceled or Declined. It returns the event to the status it had before, read from the status log (decided 2026-12-10). The dialog shows that status with the usual warnings for it, and lets the officer pick an earlier status instead. Crew positions stay on a canceled event, so reopening brings them back, and the crew are told it is back on.
- **Migration from the old values.** Counted on production 2026-12-10 (the counts are in the addendum). The status word is unreliable: most events have the word "Pro", which isn't one of the five values in `settings.EVENT_STATUSES`, and many events' words contradict their flags (for example "Pre-Request" on reviewed events). So **the flags decide, in this order, and the status word is read only for events with no flag set**:

  | Rule (first that matches) | New status |
  |---|---|
  | `cancelled`, and the history shows a Deny (reversion comment "Denied") | Declined |
  | `cancelled`, `closed` and not `approved`, with no history (Deny sets both flags; Cancel sets only `cancelled`) | Declined |
  | `cancelled` otherwise | Canceled |
  | `closed` | Closed |
  | `reviewed` | Reviewed |
  | `approved`, ended | Happened |
  | `approved`, not ended | Confirmed |
  | no flag; word Pre-Request | Expected |
  | no flag; word Prospective or "Pro" | Requested |
  | no flag; word Incoming | Accepted |
  | no flag; word Confirmed | Confirmed (visibility Officers, since never approved) |
  | no flag; word Post Event | Happened (visibility Officers) |

  - The rehearsal checks that every event gets exactly one status and that the totals add up to the number of events.
  - Each migrated event gets one status log entry, "Set by migration from: <word> / <flags>", so the old values stay readable. The old fields are not changed, so rolling back only deletes the new status and log rows.
  - A canceled or declined event's log entry records the status it was canceled from (Confirmed if `approved`, otherwise from the word), which Reopen reads.
  - Visibility as set in 1.1.
  - Clean-up lists for officers, never automatic: requests (Expected, Requested, Accepted, or Confirmed without approval) whose dates have passed, to be canceled or closed by hand.
  - Old events never closed (decided 2026-12-10):
    - **M11** (in the migration): every 2012 event not yet closed or canceled becomes Closed (canceled and declined 2012 events keep that status), logged "closed by migration". Anything from 2012 to 2019 is long gone. This also removes those events from "Billed, not paid" on finance's Balances page (`finance/balances.py`), so the rehearsal measures that total first, and the Treasurer is told the figure before it ships.
    - **M12** (a one-off command, not the migration): a current event that is Reviewed but not closed becomes Closed when finance's billing stage shows it paid or No bill needed (`finance/billing.py`, the `CLOSABLE` stages) **and** `close_refusal` has no objection (an item marked paid whose money hasn't arrived is refused, as on the Billing page). It needs finance's live code, which a migration's historical models can't run, so it is a management command with `--dry-run`, run after the migration. The rest stay Reviewed for the Billing page.
    - These are the only places that also set the old `closed` flag (with `closed_on` set to the time it ran and `closed_by` empty), because finance still reads it. Rolling back clears it again for exactly the rows the log marks "closed by migration".

### 1.3 Event fields

- **Times** (revised 2026-12-10: times stay required in the database, with a "time not known yet" box, instead of nullable times).
  - Every event has a date, and the start and end stay required, as today. A new **"Time not known yet"** box marks an event whose date is known but whose times aren't. While it is ticked, the start is stored as the beginning of the first day and the end as the end of the last day, and pages show the date with "time TBD" (calendars show it as all-day). Entering real times clears the box. The iCal feeds send it as an all-day event (a date with no time), and the API gains a `time_unknown` field, so outside readers don't show midnight to 23:59.
  - The stored datetimes are the only record of the date, so a date and a time can never disagree, and every existing filter (calendars, the API, activation counts, meeting notices, finance's fiscal years and `started_between`) keeps working unchanged. Nullable times would have made dozens of those filters silently drop date-only events.
  - Confirming warns while the box is ticked, on kinds with `times_required` on; other kinds never need times.
  - Check-in on such an event is open for the whole day.
  - Existing events with a placeholder 1:00 AM time are left as they are (decided 2026-12-10: no clean-up command).
- **Setup times stop being required** (decided 2026-12-10). Required fields that people fill with guesses spread misinformation.
  - **"Setup complete by"** (`datetime_setup_complete`) is optional (decided 2026-12-10, F2): it has held wrong information more often than not. It is kept for when a client gives a real deadline, and can be removed later if it goes unused. It is non-null today, so it becomes nullable in a new migration, and its readers (the computed `status`, `late`, the emails, the work order PDF and the bills) are changed to cope with it empty. The "late request" rule (under two weeks' notice, `BaseEvent.late`) moves to the start time. Emails, the work order PDF and the bills show it only when it is filled.
  - **Crew chief setup time and location** (`EventCCInstance.setup_start`, `setup_location`) are no longer required either (`setup_location` becomes nullable in a new migration). Setup is planned as an occurrence named "Setup" with its own time, which gains its own location in 1.4. The chief-added email and report reminder show the event's Setup occurrence instead of the chief's own setup fields. This part is small and can ship early, in Phase 0, since it needs nothing else from the redesign.
- **Locations.** `EventLocation(event, location, role, active)`, where the role is main, rain, alternate, load-in or storage, from an admin table.
  - **"Call the rain plan"** (decided 2026-12-10, F3) switches the active location. Only exec and the event's LNL Contact can call it (and switch back). It is logged, and the crew (everyone in a position on the event) are notified. **The client is not emailed.**
  - Off-campus places are ordinary `Location` rows under the existing "Off Campus" building, which already holds the off-campus places LNL works at (decided 2026-12-10, F1). A new one is added there, not typed as free text.
  - Today's rain workaround is extra `Location` rows named like "Quad (RAIN LOCATION: Alden)".
  - **Converting the old rain rows is not part of the migration** (decided 2026-12-10). 1.3 adds `EventLocation` and the rain plan for events going forward, and leaves the old "RAIN LOCATION" rows and the events using them exactly as they are, still selectable in the forms. Converting them is a separate, optional step the maintainer chooses to run later: a management command with `--dry-run` that
    1. finds locations whose name contains "RAIN LOCATION",
    2. splits each name into the main place and the rain place, and matches both to real `Location` rows,
    3. gives each event that used one a main and a rain `EventLocation`,
    4. and only then hides the fake rows from the forms (`show_in_wo_form` off), without deleting them, so it can be undone.

    Any name that doesn't match a real location is listed for an officer to fix by hand, never guessed. The command can be run, and undone, whenever the maintainer decides.
- **Client roles.** Three explicit roles replace "Client" and "Client to bill":
  - requester: a person
  - clients: organizations
  - payer: an organization (today's "Client to bill", `billing_org`, renamed). There is no per-event billing contact (decided 2026-12-10): bills go to the payer organization's person in charge and email, and the Treasurer picks recipients when sending, as today.

  Migration: Contact → requester, Client → clients, Client to bill → payer, unchanged. Where Client to bill is empty the payer stays empty, never guessed (B7). Finance's `client_of()` and `BaseEvent.org_to_be_billed` (which finance also reads) still fall back to the first client for those, so no past figure changes. Changed 2026-12-15: the warning at Confirmed and the weekly email to the VP only ask about an event with no payer and no client, since the fallback bills the client and most events never set a payer; with several clients, Confirm says which one will be billed, without asking for a reason. Removing that fallback for new events is a finance change, made under `finance/CLAUDE.md`; the Treasurer OK'd it on 2026-12-17.

  **Adding people to clients is asked, never automatic** (decided 2026-12-10, S6). When an event is saved and its requester isn't a member of one or more of its clients, the form shows an unticked box per such client ("Jane Doe isn't a member of these clients. Add her? ☐ Social Committee ☐ Alpha Phi"). Clients the person already belongs to aren't listed; nothing is added unless ticked; each addition is recorded in the event's history.

  **LNL Contact** is kept (decided 2026-12-10, F5): the person responsible for the event overall. It is an ordinary user field (`lnl_contact`), not tied to any office.
  - A new event's LNL Contact defaults from its kind's `default_lnl_contact_position`: Vice President for Event, Head Projectionist for Movie.
  - Interim and incoming officers: `Officer` gets an optional "stands in for" field (Interim Vice President and Vice President-Elect both stand in for Vice President). If anyone holds a position that stands in for the kind's position, the default is that person; otherwise it is the holder of the position itself. Away status is ignored (decided 2026-12-10). If both an interim and an elect position are held at once, the one listed first wins (a small order field on `Officer`; interim seeded first). If nobody holds any of them, the field stays empty and confirming warns.
  - The migration only adds the "stands in for" and order fields. It creates no positions and fills in no links: officers set "stands in for" in the admin. Vice President-Elect (and any other -Elect positions) are added later by hand in the admin on production (decided 2026-12-10); fixtures never reach production, and `docs/plans/dev-data.md` retires `fixtures/officers.json`.
  - The default fills in only when the event is created. LNL Contact never changes on its own afterwards: at turnover, or when an interim steps in, officers move it by hand.
  - On the rare extra-large event, LNL Contact can be set to a production manager instead of the VP. That is the person over the leads, without being crew themselves.

  **"LNL's own event"** (decided 2026-12-10, F6) is a tick box on the event, separate from the payer and clients, because LNL's own events are sometimes put on some other client rather than on LNL. It isn't a payer and needs no special client row.
  - Ticked by default from the kind (`default_lnl_own`, on for Movie), by the bulk movie form when LNL is showing, or by hand on any event, whatever client it is on. Hidden on kinds that are never billed (Internal, Placeholder, Test / Joke), where it changes nothing.
  - Ticking it records finance's `NoBillNeeded` for the event, with the reason "LNL's own event", the person who ticked it as `decided_by`, and a new `automatic` field set (so an automatic record can be told from the Treasurer's; the $0 review in 1.2 sets it too), so it never waits on the Billing page (M8: the Treasurer said confirming each one isn't necessary). Unticking it removes that record, but never one the Treasurer made by hand, and the "no payer" warning comes back at Confirmed.
  - While it is ticked: no payer is needed (no warning at Confirmed); the survey, billing emails and the worktag warnings are skipped; SGA-funded is ignored and grayed out.
  - Ticking it on an event that already has a bill is refused with a warning: the bill is dealt with first.
  - On a Group it is copied down to its Events like the payer (1.4); a ticked Group reviews to $0 and closes.
  - Finance's reports file a ticked event under a new **Internal** client type (`ClientType`, set in `client_type_for`) ahead of whatever client is on it, so an LNL movie on a student org's client never counts as a $0 student-org event. Finance otherwise keeps showing the event's client as today.
  - Old events are left as they are: the migration ticks nothing.
  - This changes finance rules: the `NoBillNeeded` docstring ("only ever made by the Treasurer"), the new client type, `docs/reference/finance.rst` and `docs/help/finance/` are updated in the same change, under `finance/CLAUDE.md`, which gets the exception written in.

  **One primary contact per event** (decided 2026-12-10). The requester is the one person LNL talks to about the event: client emails, the survey and the status link go to them. Billing emails go to the payer organization, as today. Anyone else who should follow the event is made a member of one of its clients and sees it on the client pages. A per-event "also copy on client emails" list can be added later if co-sponsors ask for it. The payer is required before Confirmed on a billable kind (a warning that can be passed with a reason), may be inherited from a parent group (1.4), and is never guessed (B7). `billing_org` stays as the stored field so finance's `client_of()` keeps working. On an Event in a Group, the payer is copied from the Group (1.4).

### 1.4 Nesting

Four levels, decided 2026-12-10 from the New Student Orientation case (five shows in Harrington sharing one rig and mostly the same crew chiefs). The levels are named Program and Group (decided 2026-12-10, G6).

**Programs and Groups are their own small tables** (`Program` and `EventGroup`), not event rows (decided 2026-12-10, G9). As event rows they would turn up in the ~100 queries across 35 files that list events (the API, calendars, Home, finance's lists, meeting notices) unless every one of them filtered them out, and pricing would need them to be `Event2019` rows. `BaseEvent` gets a nullable `group` and a nullable `program` (filled from the Group's when the Event is in a Group); `EventGroup` gets a nullable `program`.

| Level | Example | Rules |
|---|---|---|
| Program (master group) | NSO, Homecoming | Optional. Container only: never staffed, billed or checked into. Holds the LNL contact, the usual payer and notes (its funding request box was removed 2026-12-28: free text nothing read; finance keeps SGA requests). Its children are Groups and Events, any mix. No status of its own: it shows a summary of its children, such as "4 of 6 confirmed" (decided 2026-12-10, G2). |
| Group (middle group) | NSO in Harrington | Optional. **Exactly one payer** (decided): every billable Event in it is billed to that payer. A show with a different payer goes in another Group, or sits as an Event directly under the Program, or stands alone. Holds what its shows share: a location and the leads. Shared setup and strike are Internal Events inside it (G7). Can also hold named positions (one LD for all five shows; decided 2026-12-10, G5). Its Events inherit the location, leads and positions, and each Event can change them ("for the most part"). **Inheriting means copying**: the Group's payer, location and positions are copied onto each Event when they are set on the Group and when an Event joins it, so finance's `client_of()` and the permission rules keep reading the Event's own fields. Changing a field on the Group offers to update the Events that still have the old value. An Event's payer always matches its Group's; its location and positions can differ. A copied position remembers that it came from the Group. Until 1.7b adds CC reports on the Group, the Hall of Shame counts a lead copied from a Group once for the Group, not once per Event. No status of its own, only a summary of its Events (G2). **CC reports can be written on the Group** (decided 2026-12-10): a lead inherited from the Group owes one report on the Group, covering its Events, not one per Event; a lead set only on one Event owes a report on that Event. The Hall of Shame counts the same way. Has no line items of its own (see Billing below). Its Events are billed together on one multi-bill. Sits under a Program or stands alone. |
| Event | one NSO session | The unit that is quoted, staffed and reported on, and the one next year's CC looks up. Sits under a Group, directly under a Program, or stands alone. |
| Occurrence | sound check, setup, show, strike | Time, location and which positions are called. Its own "show on calendar" tick box decides whether it appears on calendars (today's `display_on_cal`, kept; decided 2026-12-10, G4). Never checked into on its own and never billed alone. Extends today's `EventOccurrence` (adding a location and which positions are called). |

- **Fixed depth** (decided): Program → Group → Event → Occurrence, each group level optional, and no other nesting (no Program inside a Program, no Group inside a Group). Every page, the visibility rules, combined bills and duplication handle exactly these levels.
- **The venue is a property of the Group or Event, not a level.** A Group usually has one location (Harrington), but it is a field, so a Group could also be "Saturday" across several venues if ever needed.
- **Billing** (revised 2026-12-10, G9). **A Group has no line items of its own.** Shared costs (a rig rented for all five NSO shows, the weekend's rights on a client movie) go on one of its Events, usually the first. The combined bill shows every Event's lines in sections, so the client sees everything together. This replaces the earlier decision that a Group carries its own lines, which needed Groups to be event rows.
  - An Event in a Group is billed only through the Group's bill, always to the Group's payer. An Event directly under a Program, or standing alone, has its own payer and bill; the Program may give a default payer.
  - **The Group's bill is a multi-bill** (`MultiBilling`) over its Events, before and after 1.6. Finance already credits each covered Event its share of a multi-bill payment by price (`calculators.multibill_income`), so revenue per Event keeps working. Its Events are marked `billed_in_bulk`, so finance's multi-bill page finds them.
  - **A Group must be reviewed before it is billed, in one step with its Events** (decided 2026-12-10). "Review group for billing" opens one dialog showing every Event's lines, the combined total, and each Event's warnings (missing CC reports, hours, forgotten check-outs). Confirming reviews the Group and moves every Happened Event in it to Reviewed together, each logged "reviewed with the group". Nobody reviews each Event and then the Group separately.
    - The Group still has no status (G2). Its review is a record on the Group (who and when), which is what makes its bill ready; finance sees each Event's own Reviewed. An Event in a Group can't be billed on its own, and reviewing one Event alone doesn't make the bill ready.
    - Events not yet Happened (a showing still to come) are listed with a warning, and the review can go ahead with a reason, as other reviews do; they are then reviewed early and billed with the rest (G10, decided); Unreview covers one later canceled. Canceled and Declined Events are left out.
  - **A Group's quote or estimate** is one document covering all its billable Events' lines, in sections per Event, to the Group's payer. Sending a quote for the Group freezes every Event in it (1.6); otherwise each Event freezes when the Group's multi-bill is made.
    - The same permission as reviewing an Event (`events.review_event`), so the VP reviews event Groups and the Head Projectionist reviews movie Groups.
    - If the combined total is $0, the review records No bill needed on each of its Events (the record belongs to one event) and closes them, as for a single Event (M10).
  - Finance links costs to events, so a cost for the whole Group (a film's rights, licensed for the weekend) is linked to one of its Events, usually the first showing, and the Group's page lists costs linked to any of its Events. It waits in "Event costs awaiting payment" until that Event is paid, No bill needed or closed, as today. Costs charged to an SGA funding request don't wait, as today. Finance needs no change for Groups.
- **Shared setup and strike are Internal Events inside the Group** (decided 2026-12-10, G7): one "Harrington setup" Event (kind Internal, sub-type setup) and one "Harrington strike" Event (sub-type strike), so each is tracked, signed up for and checked into on its own. They can be made fully Public (decided 2026-12-10), so the club can advertise setup and strike to new students who aren't members yet; the public calendar and the website's API list them like any public event. `EventSubtype` carries an optional default visibility that overrides its kind's, and the seed sets setup and strike to Public (decided 2026-12-10), so these events start out Public; trainings and maintenance keep Internal's Members. Check-in stays per Event with no exception, the hours count for activation without landing on one show, and Internal isn't billable, so it never appears on the Group's bill. The one-payer rule therefore covers the Group's billable Events. Groups hold only the shared location, leads, positions and payer, never occurrences or line items.
- **Check-in is on the Event, never on an occurrence** (decided 2026-12-10): occurrences are too fine-grained to track hours by. Crew check in to the Event at any time within its whole span: from the earliest start among the event itself and all its occurrences, to the latest end among them (plus the grace period after the end, five hours today). An event with a date but no times is open for check-in for that whole day.
- **Crew:** positions are defined on the Event, and each Occurrence calls all of them or a subset (a sound check might call only the A1).
- **Visibility** (decided 2026-12-10, G8): a Program or Group never limits the visibility of the Events in it. Each Event's own visibility decides, as it would outside a group; a new Event is already hidden (Officers) until Confirmed, and a sensitive one is Involved. Hiding a whole Program means setting each Event. A Program or Group page is shown to anyone who can see at least one of its Events, and lists only the Events they can see. Occurrences always share their Event's visibility.
- **CC reports on a Group** (G5): `CCReport` gets an optional Group link, built in 1.7b.
- **Migration:** existing `EventOccurrence` rows stay as they are; the new fields start empty. Old crew chief setup times and locations are *not* turned into Setup occurrences (decided 2026-12-10): they were required, so they are often filler, and copying them would spread the same misinformation. They stay readable on old events only.

### 1.5 Crew and check-in

**Reopened 2026-12-11:** crew is being redesigned in `docs/plans/crew.md` (crew chiefs with a lead per department, named crew, stagehands, and who came). Where the two disagree, `crew.md` wins.

**The problem:** today every service on an event gets its own crew chief, so a large event ends up with too many chiefs and no way to name anyone else's job. The fix is a small number of people in charge, more named positions under them, and a separate, informal way for anyone who shows up to log hours. (Decided 2026-12-09.)

Three ways to be on an event:

| | Who | Assigned ahead of time | Accountable for | Example |
|---|---|---|---|---|
| **Lead** (crew chief) | Few per event | Yes, by exec | The event going right, the CC report, and assigning the named positions under them | the one or two chiefs on a big show |
| **Named position** | As many as the event needs | Yes, usually by a lead | Their job on the night | LD, A1, A2, spot op, rigger, SM, projectionist |
| **Walk-up crew** | Anyone who shows up | No | Nothing formal | someone who helps at load-in or strike and wants the hours |

- **Leads cover the whole event** (decided 2026-12-10, C10). Any lead can assign and manage any position on the event; the code never limits a lead to a category. Nothing enforces how many leads an event has. Named positions are not in charge: they don't assign anyone, don't owe a CC report and don't get the lead notifications. The seed has one general "Crew chief" lead role; area leads can be added in the admin later if they are ever wanted. Above the leads is the event's LNL Contact (1.3).
- An admin-editable `CrewRole` table (decided 2026-12-10, D6): never hard-coded and never free text. Each role has a name, an order, a category (optional), `is_lead`, `requires_active`, an optional required training (a `members.TrainingType`, the existing training records), and an `active` switch so a retired role stays on past events. The code reads only the flags, never a role's name. A position can carry a short note beside its role for a one-off job.
  - Seed: Crew chief (lead, must be active); LD, Lighting programmer / board op, Spot op (Lighting); A1, A2, Monitors (Sound); Projectionist (Projection); Video, Rigger (Misc); Stage manager (no category). All editable in the admin afterwards.
  - **Required trainings start empty** (decided 2026-12-10). Whoever runs training sets them per role in the admin later.
  - **A missing training warns, never refuses** (decided 2026-12-10, C8): assigning someone without a valid, unexpired, unrevoked record of the role's training shows a warning, and an officer can go ahead with a reason.
- **Leads must be active members** (the bylaws). Lead roles are seeded with `requires_active` on, and named roles with it off. The person picker for such a role lists active members first. Assigning anyone else needs an override with a reason, such as activation pending, recorded on the event. Non-lead roles take anyone. (Decided.)
- **Crew are assigned after an event is confirmed** (decided). So Confirmed never warns about missing leads. Instead, a scheduled job warns exec when a confirmed event is a week away with no lead.
- `Position`: one named slot on an Event. It has a role, the occurrences it is called for (for the schedule and call times only; hours are per Event), a call time, and a person, or none while the slot is open. A lead is a position whose role has `is_lead`.
- **Walk-up crew have no position.** They check in to the Event, like everyone else, and get hours. A lead can remove a check-in that shouldn't be there, but walk-ups don't wait for approval. **Leads never have to confirm anyone's hours** (decided 2026-12-10): they can correct them during their post-event work, and that is all. Walk-up hours count for activation like any other hours (decided, C9).
- **Sign-ups for walk-up crew** replace reacting with an emoji to the #work-announcement Slack message. A member taps "I'm coming" on an event, optionally picking which occurrences (setup, strike), and the lead sees who to expect. It's not binding, and anyone can still walk up without signing up. A Slack button that writes the same sign-up comes later (Phase 3).
- `EventCCInstance` rows migrate to lead positions. That keeps today's too-many-chiefs history as it was, and new events start with fewer leads. **`ccinstances` is kept in sync** from the lead positions until its readers (28 files, including the rule that gives chiefs access to their own events) have moved, like the status flags; it is removed in 1.9. `EventCCInstance.category` is required, but the seeded Crew chief role has no category, so the synced row takes the role's category when it has one and otherwise the event's first service category. "Needs a chief" stops counting one per category and counts open lead positions instead, so an event with one lead doesn't show as short.
- `ccs_needed` is replaced by counting open positions. **`max_crew` is removed** (decided: a leftover COVID occupancy limit). Its form field and the check-in limit in `events/forms.py` go with it.
- **The CC report and the Hall of Shame count leads only, and only on kinds with `needs_cc_report`** (Event and Movie as seeded; not Rental, Internal, Placeholder or Test / Joke). Named positions and walk-ups never owe a report.
- **One person can hold several positions on one event** (decided 2026-12-10, C2), with a warning only when the positions are called for overlapping occurrences at different locations. **Services don't suggest positions** (C1, not for now): positions are added by hand.
- **Anyone who can sign in to the DB can check in** (decided 2026-12-10, C7), member or not, to any event they can see. An Involved event is checked into only by those who can see it: its crew in positions, its client and officers who see hidden events (V1b); a lead adds hours for an extra helper afterwards. Recruiting depends on it: new students who come to a public setup get their hours recorded, and those count toward activation once they join. Leads can remove a check-in that shouldn't be there.
- **Check-in and check-out:**
  - per Event, open across the span of the event and all its occurrences (1.4), with no dependency on a lead being assigned
  - one open check-in per person, checked in code inside a transaction when checking in (a conditional unique constraint would be silently ignored on MariaDB)
  - hours stay filed by category, one row per person, event and category, exactly as today (C12)
  - hours computed from `total_seconds()`
- **Forgotten check-outs never block anything** (decided 2026-12-10). Today check-in and "add me as crew" create an `Hours` row with no hours in it; a forgotten check-out leaves that "pending" row behind, and the hours pages then refuse to save the person's real hours ("User already has hours for this category/service") until review deletes the empty rows. In 1.5:
  - Checking in creates no `Hours` row. It records only the check-in (`CrewAttendanceRecord`). The `Hours` row is made at check-out, with its hours filled in, so an empty row never exists.
  - When an event's check-in window ends, the scheduled job closes any check-in still open and marks it "forgot to check out", without guessing hours.
  - The event shows leads a short fix-up list ("Sam checked in 3:02, never checked out") with one box for the check-out time, pre-filled with the event's end as a suggestion.
  - **Both the person and the event's leads can fix it** (decided). The person gets a nudge by their notification preference ("You didn't check out of NSO Session 2. When did you leave?") and can answer it themselves; a lead can answer for them. Officers can too.
  - Every hours page and the review page save regardless; review only warns ("2 people never checked out; their hours are missing").
- **Typed hours stay** (decided 2026-12-10, C6). A lead can type hours for someone who never checked in. Typed rows record who typed them and are shown as typed; they count for activation the same as check-in hours.
- `Hours` and `CrewAttendanceRecord` are kept, gaining a position link (hours stay per Event). **Hours keep today's shape** (C12, decided 2026-12-10). Activation needs to know what people crewed (see 0.11), and today's check-out already asks how the hours split across the event's categories, writing one row per category. So `Hours` stays one row per person, event and category (or service), and nothing that reads hours changes. The database's uniqueness is on event, person and service, so rows filed by category only (and General rows) aren't protected by it: the code enforces one row per person, event and category. In 1.5:
  - Check-out keeps its split step, filled in for the person: someone in one position gets all their hours on that role's category; someone in positions of two categories (LD and A1) gets the split step with both categories, to divide as they did the work; a walk-up picks what they helped with (Lighting, Sound, Projection, or General, which has no category).
  - The person or a lead can correct the split afterwards, like the hours.
  - Old rows stay exactly as they are. Activation counts keep working. There is no kiosk API to keep compatible (checked 2026-12-10: the crew attendance endpoint was removed with the API's token flow, and `HourViewSet` is office hours); check-in is the site's own pages, including `crew_tracker`.
- **Named positions edit their own area** (C11, decided): a person in a named position can edit the event's files and notes for their role's category, and nothing else.
- **Check-in is designed for phones first** (decided). Crew almost always check in from a phone. The check-in and check-out pages, and a crew member's "my calls" view, are built and tested at phone width before desktop. That's an exception to the site's otherwise undecided stance on phones.

### 1.6 Line items, pricing and documents

The biggest stage, done together with finance.

- **Built on the existing line tables, no new `LineItem` model** (decided 2026-12-10, M2). `ServiceInstance`, `ExtraInstance`, `Rental`, `EventArbitrary` and the applied fees and discounts stay, and each feature below adds fields to them in new migrations, so no event's lines are converted. That also keeps finance's `activity.py`, which prices these tables, on the path it knows.
  - Lines get an order, set by drag and drop in the services table (M3).
  - Groups have no lines of their own (1.4).
- **Explaining the request within a tier.** Each service tier gets client-facing text (`Service.help_desc` exists but is mostly empty) and a short set of structured prompts, such as "How many mics?" or "Playback source?". A line keeps the client's answers instead of one free-text `detail`.
- **Prices freeze** (decided 2026-12-10, M1), which fixes B6 for real and replaces the Phase 0 warning (0.5):
  - **When:** an event with a sent quote freezes when the quote is sent, so the bill matches what the client accepted. Every other event freezes when it is billed (a `Billing` is made for it, or a multi-bill covering it).
  - **How:** each priced line (`ServiceInstance`, `ExtraInstance`) gets a nullable `frozen_unit_price`. Applied fees and discounts are plain many-to-many fields today, so each gets a through model holding a nullable `frozen_percent`. Django won't alter a many-to-many to add a through model, so the migration is state-only (`SeparateDatabaseAndState`): the through model adopts the existing join table, and a second migration adds the column. The rental fee percentage, also read from the pricelist, is frozen on the event. Freezing copies the current pricelist values into them. Pricing, the bills and `finance/activity.py` read the frozen value when there is one and the pricelist otherwise, so nothing else has to know.
  - A line added after the freeze is priced from the pricelist and frozen at the next freeze point (a revised quote, or a correction bill). Changing a frozen line's tier or quantity re-reads the price for that line only, with a warning.
  - "Re-price from the current pricelist" unfreezes an event on purpose, with a reason in the history (hard to get wrong, never impossible).
  - Migration: every event that already has a bill is frozen at its current prices, so today's totals stay as they are shown now. First, the rehearsal compares each billed event's current total with its bill's stored amount: any that differ have already drifted, and are listed for the Treasurer before freezing, so the drift isn't baked in unnoticed.
- **No funding per line** (decided 2026-12-10, D7). The event-wide SGA-funded flag (`is_sga_funded`) stays and keeps deciding what an event is charged: it removes LNL's services, extras and their fees, and leaves pass-through costs (sub-rentals, rights, one-offs) for the client. That already covers a student-org event with covered services plus a rental paid through the client's own FR. Bills and quotes keep showing the full value of covered services, marked as covered, never zeroed out. (The per-line idea came from the outside analysis, which said the flag couldn't represent that case; the code shows it does.)
- **Sub-rentals and rentals stay ordinary rental items** (decided 2026-12-10). The maintainer works out the estimate and enters it as a rental item's amount, and updates the amount to the real cost before billing if it differs. No buffer, buffer-used, or separate estimated and actual fields. An optional link to the finance entry for the vendor's bill can still be added.
- **Pass-through costs are never discounted.** (Decided 2026-12-10.) The student-org discount (today's `is_sga_funded`, "100% SGA-funded organization") covers LNL's own services, extras and their fees only. Sub-rentals and movie showing rights are passed on at cost and the client pays them in full. This is how `cost_total` already works today: `is_sga_funded` subtracts the services subtotal and rental fees, and leaves sub-rentals and custom charges.
- **Movie showing rights** (decided 2026-12-10, M7). How rights work: the Head Projectionist asks the rights company to show a film; if it agrees, it emails the invoice straight to the Treasurer. LNL's own funding request carries only a safe estimate for the term's rights, not a per-film budget.
  - **LNL's own movies have no rights line.** The cost lives in finance only: the Treasurer records the rights company's emailed invoice as an encumbrance, then the Workday line is settled against it as usual, both linked to one of the weekend's showings (finance links costs to events; 1.4). The Group's or Event's page shows a read-only "Costs from finance" box listing linked entries and open encumbrances ("Rights, $450, encumbered"). That box is the only new piece, display only.
  - **Client movies where LNL gets the rights have a rights line**: an ordinary rental or one-off item, entered at the safe FR figure for the estimate and updated to the real cost from the rights company's invoice before billing. Pass-through, so never discounted. When the client handles its own rights, there is no rights line.
  - Estimates work for Movies like any billable kind, on a Group or a single Event. LNL's own movies never get one ("LNL's own event" ticked). Until 1.6 builds estimates, the "FR this much" email carries on as today.
- **Documents.** Each version is frozen once sent, and a revision supersedes the one before:

| Document | Purpose |
|---|---|
| Estimate | The same PDF as the quote, with the word in the top corner switched from QUOTE to ESTIMATE (decided 2026-12-10). No buffer line, rain line, "valid through" date or special wording. What student orgs attach to SGA funding requests. |
| Quote | What the client accepts. Accepting is recorded and exec is notified; an officer then confirms (W1). A revision makes a new version. |
| Invoice | Built from actuals after review. Always a PDF. Continues today's bill PDFs. |

  - A document is made when it is sent, not each time it is viewed (retires `Quote`'s HTML rows).
  - Phase 2 adds the client link view.
- **Finance:** `finance/activity.py` keeps pricing the existing tables, reading frozen prices where set. 2012 events keep their own path. Billing and multi-bills are untouched.
- Discount bugs, if confirmed, are fixed in the new pricing: discounts recomputed from current lines, and a missing pricelist is an error, not $0.

### 1.7 Survey (1.7a, built right after 1.3) and CC reports (1.7b, built after 1.5)

**Scheduled jobs are built in 1.2, not here** (decided 2026-12-10). 1.2 needs the Happened status set automatically, so the scheduler ships with it. This stage adds the jobs listed below to it.

- Survey sends (replacing the send on opening the event page)
- CC report and hours reminders
- Payer-missing warnings before the event
- The 25Live lookup, moved off the save path (F4: 25Live is still used). Its timeout comes earlier, in Phase 0.

- **Survey as data:**
  - `SurveyQuestion` (text, type, choices, active, order) and `SurveyAnswer` rows, editable in the admin, with today's questions seeded and rewritten.
  - Old `PostEventSurvey` answers are kept, read-only, and still appear on the survey dashboard.
  - Sent by the scheduled job with a per-event token.
  - Drop or reword "price appropriate" for clients who pay nothing.
- **CC reports:**
  - one report per crew chief (lead), as today (decided 2026-12-10, S3)
  - **crew notes:** anyone else on the crew can add optional notes to the event (what broke, what to bring next time). Never required, never on the Hall of Shame
  - draft and submitted states, with autosave
  - can be written at any time and are never locked
  - **The Hall of Shame** (`/db/members/shame/`, `accounts.views.shame`) counts missing reports today. It counts every chief assignment with no report, including canceled events, events that haven't happened yet, and test events. It is rewritten to count only lead positions on events that have reached Happened or later, and only on kinds with `needs_cc_report` (Event and Movie as seeded). A missing report counts as soon as the event is over (decided). It leaves out Canceled, Declined and Test / Joke events. A draft doesn't count as written.
  - the prior year's reports linked from the event and its duplicate

### 1.8 Duplication ("paste special")

A dialog of tick boxes for what to copy:

- times, shifted by an offset or "same weekday next year"
- locations
- line items, re-priced from the current pricelist
- positions, as open slots or with their people
- files
- notes
- child Events and Occurrences, so copying a Group copies the tree

When the event being copied is canceled, the dialog offers "rescheduled from", which links the two events.

Also "repeat as a series" for movies and weekly trainings (`django-recurrence` is installed only as a dependency of `django-ical`: using it directly means adding it to `requirements/base.in`, and to `INSTALLED_APPS` if its fields are used). This comes last because it has to copy everything built in 1.3 to 1.6.

### 1.9 Remove the compatibility fields

Once every reader uses the new fields: `approved`, `reviewed`, `closed` and `cancelled` (with `_on` and `_by`), `sensitive`, `test_event`, `event_status`, `EventCCInstance`, the computed `status` property, and the `Service.shortname` column. (Services, the line tables and 2012 pricing stay: M2 and D12.) Finance's readers move first, under `finance/CLAUDE.md`, with the finance suite run. Each removal is its own migration, rehearsed both ways.

## Phase 2: workflow around the model

- **2.1 CC interest.**
  - Members say they are interested in specific open positions on published events, with a note.
  - The VP sees each candidate's training, past times in the role, and load that week.
  - Assigning someone closes the other interests.
  - A full-screen GBM view of open positions instead of slides (decided 2026-12-10, D8). No .pptx export for now.
  - Only exec and AVPs see who is interested (decided 2026-12-10, D8); members see only their own interest.
- **2.2 Clients.** Removed 2026-12-15: no yearly check (see Progress).
  - ~~A yearly check, or one on the first request of the year, where the person in charge confirms officers, emails and worktag (`OrgBillingVerificationEvent` exists).~~
  - ~~"Last verified" shown on the event page.~~
- **2.3 Quotes as links.** Changed 2026-12-15: quotes are made and attached by hand, with no client page (see Progress).
  - A token page per document version with the lines, each tier's explanation, Accept, and a PDF download.
  - A "print for FR" mode.
  - Invoices stay PDFs.
- **2.4 Intake form.**
  - Rebuilt inside the DB.
  - Questions depend on the kind, plus per-event extra questions an officer can add.
  - "Did we do this last year?" fills in from the prior event.
  - Gives the client a status link to come back to.
  - Replaces the a cappella mic and lighting spreadsheet and the band lighting and sound spreadsheet. Those spreadsheets are needed to design it.
  - Held as a separate project for later (decided 2026-12-10, D10). Until then, clients reach LNL outside the DB, as today.
- **2.5 Files and resources.**
  - Policy: anything about one event lives in the DB, organization-wide documents live in SharePoint, and Slack is for conversation.
  - Typed attachments: photo, plot, rider, floor plan, patch, pull list.
  - Links to files kept elsewhere (SharePoint, Google Drive), alongside uploads.
  - Event photos with a "may be used for marketing" flag.
  - Structured patch schedules and pull lists as simple rows per Event.
- **2.6 One calendar.** One query feeds every calendar: events, occurrences, meetings, office hours and academic days. Feeds per audience: my calls, members, and exec (including unpublished).
- **2.7 Notifications per transition.** Each status change declares the emails and Slack messages it sends, respecting `UserPreferences`, instead of views sending them inline.

## Phase 3: later

- More Slack: an event thread created on publish, status and rain calls posted there, interest buttons, call-time reminders, CC report nudges. *(Open: D11, which of these)*
- Snipe-IT: reserve equipment against an event or rental, built on `inventory/api.py`.
- Conflict warnings: a location double-booked, the same person in two positions at once, and later, gear.
- Reporting: value and revenue by service and by client type, including the value of services given to student orgs at no charge.

## Open decisions

| # | Question | Needed by |
|---|---|---|
| D5 | Decided: the smallest level is **Occurrence** (today's `EventOccurrence`, extended), check-in is on the Event, and a shared rig is a Group (one payer) holding its shows, its leads, and the shared setup and strike (see 1.4). | 1.4 |
| D6 | Decided: crew roles are an admin-editable `CrewRole` table with the seed list in 1.5; required trainings point at the existing training types and start empty, set in the admin later. | 1.5 |
| D7 | Decided: no funding per line; the event-wide SGA-funded flag stays. No buffer and no special estimate wording: an estimate is the quote PDF with ESTIMATE in the corner, and rental estimates are entered by hand as rental items. Nothing to confirm with anyone. | 1.6 |
| D8 | Decided: CC interest is seen by exec and AVPs only; a full-screen page at GBM replaces the slides for now (no .pptx export). | 2.1 |
| D10 | Decided: no intake form until later; the intake form is held as a separate project (P1 waits with it). | 2.4 |
| D11 | Deferred: Slack features are decided once Phases 1 and 2 work. | 3 |
| D12 | Decided: 2012 `Event` rows are read-only history (see 1.1). | 1.1 |

Added 2026-12-09.

| # | Question | Needed by |
|---|---|---|
| **Rollout** | | |
| R1 | Decided: the goal is all of Phase 1 and maybe most of Phase 2; Phase 3 waits until Phases 1 and 2 work. | 0 |
| R2 | Decided: the maintainer (the only developer, working with agents) reviews and approves every stage and decides when it ships. The VP, HP and Treasurer try the stages that change their work on the staging site; their input is advisory. | 0 |
| R3 | Decided: both, short: a GBM walkthrough and help pages. | 1.2 |
| **Event fields** | | |
| F1 | Decided: off-campus places are `Location` rows under the existing "Off Campus" building, as today. | 1.3 |
| F2 | Decided: "setup complete by" is optional, shown only when filled; the late rule uses the start time. Can be removed later if it goes unused. | 1.3 |
| F3 | Decided: exec and the LNL Contact call the rain plan; the crew are notified, the client is not emailed. Old rain rows are converted later, by a command the maintainer chooses to run. | 1.3 |
| F4 | Decided: 25Live is still used. The link stays; its lookup gets a timeout and moves off the save path. | 1.3 |
| F5 | Decided: LNL Contact is kept, defaults from the kind's officer position, preferring a holder of its Interim or -Elect position, and is only ever changed by hand after creation (see 1.3). | 1.3 |
| **Calendar notes** | | |
| N1 | Decided: academic days are typed in by hand, with a yearly "copy to next year" action. Importing from WPI's calendar may come later. | 1.1 |
| **Nesting** | | |
| G1 | Decided: four fixed levels, Program → Group → Event → Occurrence, both group levels optional; a Group has exactly one payer. | 1.4 |
| G6 | Decided: the master level is **Program**, the one-payer middle level is **Group**. | 1.4 |
| G7 | Decided: a Group's shared setup and strike are separate Internal Events (setup, strike) inside the Group, and can be made fully Public to recruit new students. | 1.4 |
| G2 | Decided: Programs and Groups have no status of their own, only a summary of their Events. | 1.4 |
| G3 | Decided: both are allowed. A multi-day show is one Event with an occurrence per day when it is one job (same crew, rig stays up), or a Group with an Event per day when the days differ. The help pages give this rule of thumb; the code doesn't choose. | 1.4 |
| G4 | Decided: each occurrence keeps its "show on calendar" tick box (`display_on_cal`). | 1.4 |
| G5 | Decided: a Group can hold leads and named positions, inherited by its Events and changeable per Event. CC reports can be written on the Group: a lead inherited from the Group owes one report there. | 1.4 |
| **Crew** | | |
| C1 | Decided: services don't suggest positions, not for now. Positions are added by hand. Can be revisited later. | 1.5 |
| C2 | Decided: one person can hold several positions on one event (LD and A1 at a small show), with a warning only when the positions are called for overlapping occurrences at different locations. | 1.5 |
| C3 | Decided: leads, named positions, and walk-up crew (see 1.5). | 1.5 |
| C4 | Decided: both the event's leads and exec fill named positions. | 1.5 |
| C9 | Decided: walk-up hours count for activation. | 1.5 |
| C10 | Decided: leads cover the whole event, any lead can manage any position, and no count is enforced (see 1.5). | 1.5 |
| C11 | Decided: a named position can edit files and notes for their own area. | 1.5 |
| C5 | Decided: no special code. A shadow or trainee is a role added in the admin (with a note naming who they shadow); they check in and get hours like anyone else, counting for activation. | 1.5 |
| C6 | Decided: hours come from check-out, and leads can still type hours (marked as typed, with who typed them). Forgotten check-outs are closed by the scheduled job and fixed by the person or a lead; nothing blocks saving (see 1.5). | 1.5 |
| C7 | Decided: anyone who can sign in to the DB can check in and get hours, member or not (for example new students at a public setup). Their hours stay with their account and count once they become members. A lead can remove a check-in that shouldn't be there. | 1.5 |
| C8 | Decided: a missing training warns, and an officer can go ahead with a reason. | 1.5 |
| **Money** | | |
| M1 | Decided: prices freeze at the sent quote when there is one, otherwise when billed; frozen values are stored on the existing line rows, and an officer can re-price on purpose with a reason (see 1.6). | 1.6 |
| M2 | Decided: no new line-item table; 1.6 adds fields to the existing line tables, so no events are converted. | 1.6 |
| M3 | Decided: line order matters on quotes and invoices, in the order set by dragging in the services table. | 1.6 |
| M4 | Decided: anyone who can edit the event records sub-rentals; vendors are an admin-editable list. | 1.6 |
| M5 | Decided: the Movie kind starts with "LNL's own event" ticked (F6); movies shown for other organizations set that organization as payer, are charged for services (student-org discount applies) and pay rights at cost. `billed_in_bulk` stays as it is, because finance's multi-bill page reads it. | 1.6 |
| M8 | Decided: ticking "LNL's own event" (F6) records `NoBillNeeded` ("LNL's own event") itself; the Treasurer said confirming each one isn't necessary. | 1.3 |
| M9 | Decided: billable events with No bill needed close automatically once Reviewed. The Treasurer doesn't want a last look at $0 events. | 1.2 |
| M10 | Decided: any billable event that comes to $0 at Reviewed gets No bill needed automatically and closes. Reviewing for billing (the VP for events, the Head Projectionist for movies) is the check, so there is no separate Treasurer look. | 1.2 |
| M13 | Decided: an internal showing is a Movie ("Internal showing" sub-type, Members visibility, "LNL's own event" ticked), so it counts in movies-shown stats. | 1.1 |
| M14 | Decided: internal showings owe a CC report, like any Movie. | 1.1 |
| M7 | Decided: LNL's own movies have no rights line; the cost stays in finance (encumbrance from the rights company's emailed invoice, then the entry) linked to one of the weekend's showings and shown read-only on the Group's page. Client movies where LNL gets the rights have a rights item, entered at the estimate and updated to the real cost before billing. See 1.6. | 1.6 |
| M6 | Decided: finance's side of 1.6 ships in the same change as the events side. | 1.6 |
| M11 | Decided: every 2012 event not yet closed is closed by the migration (logged "closed by migration"); anything from 2012 to 2019 is long gone. | 1.2 |
| M12 | Decided: current events Reviewed but never closed are closed by a one-off command (with `--dry-run`, run after the migration) when finance shows them paid or No bill needed and `close_refusal` has no objection; the rest stay Reviewed for the Billing page. | 1.2 |
| **Survey and CC reports** | | |
| S1 | Decided: the survey goes to the requester. | 1.7 |
| S2 | Decided: keep survey answers tied to the person, as today. | 1.7 |
| S3 | Decided: every crew chief (lead) on an event owes their own report, as today; anyone else on the crew can add optional notes, never required and never counted on the Hall of Shame. | 1.7 |
| S4 | Decided: the Hall of Shame keeps counting missing reports, rewritten as in 1.7, and a report counts as missing as soon as the event is over. | 1.7 |
| S5 | Decided: report reminders go the day after the event, then weekly for three weeks. | 1.7 |
| S6 | Decided: Approve's automatic adding of the contact to the client is removed in Phase 0; 1.3 asks when the contact and clients are paired (see 1.3). | 1.2 |
| **Phase 2** | | |
| P1 | Held with the intake form project (D10). | 2.4 |
| P2 | Decided: a quote link only shows the quote; accepting needs a signed-in member of the client organization. | 2.3 |
| **From the review against the code (2026-12-10)** | | |
| G9 | Decided: Programs and Groups are their own tables, not event rows. Groups have no line items; shared costs go on one of their Events, and the Group's bill is a multi-bill over its Events. Group fields are copied down to its Events. | 1.4 |
| G8 | Decided: a Program or Group never limits its Events' visibility; each Event's own visibility decides. | 1.4 |
| F6 | Decided: "LNL's own event" is a tick box on the event, separate from the payer and clients (LNL's own events are sometimes on another client). Defaulted by the kind; records No bill needed; counted as a new Internal client type in finance's reports. No special LNL client row. | 1.3 |
| F7 | Decided: times stay required in the database; a "time not known yet" box marks date-only events, which are stored as the whole day. | 1.3 |
| W1 | Decided: the allowed status moves are the table in 1.2. A client accepting a quote doesn't confirm the event; Declined only before LNL said yes; review before the event ends with a warning; Unreview until a bill exists; no Cancel from Happened on; backward moves kept; cancellation costs billed case by case. | 1.2 |
| W2 | Decided: statuses are fixed codes in code, in a field named `state`; labels and order in code too. | 1.2 |
| W3 | Decided: closed events still take hours (check-out fixes, typed hours), as they take CC reports. | 1.2 |
| C12 | Decided: hours keep today's shape, one row per person, event and category; check-out's split step is filled in from the person's positions, and walk-ups pick a category. | 1.5 |
| A1 | Decided: the activation list checks the category rule (at least one sound, lighting and projection event), with the required categories ticked in the admin. Phase 0.11. | 0 |
| C13 | Decided: check-in opens at the earliest start among the event and its occurrences, with no lead-in. | 0.8 |
| C14 | Decided: leads never have to confirm hours, walk-ups' included; they can correct them during post-event work. | 1.5 |
| **From the second review (2026-12-10)** | | |
| BR1 | Decided: each stage is built on a new branch made from `claudes-plan`. Where stages merge is decided later. | 0 |
| CX1 | Decided: officers can cancel any event; the requester and members of its clients can cancel their own event before it has Happened (since 2026-12-21, before it starts), and exec is notified. Chiefs and the creator lose `cancel_event` on their events (`events/perms.py`). | 1.2 |
| V1 | Decided: moving back keeps the visibility as it is (it only changes automatically at Confirmed). A Canceled event drops off the public calendar and the API, and stays on members' pages marked Canceled. | 1.2 |
| V1b | Decided: only the people who can see an Involved event (crew in positions, its client, officers who see hidden events) can check in to it; a lead can add hours for an extra helper afterwards. | 1.5 |
| G10 | Decided: in a Group review, showings still to come are reviewed early, with the reason, and billed with the rest; Unreview covers a showing that is later canceled. | 1.4 |
| **From going over the build (2026-12-11)** | | |
| P3 | Decided: the price list, fees, discounts and SGA-funded on an event are for officers (`edit_event_fund` for the whole site). Crew chiefs keep services, extras, rentals and one-offs. | 1.6 |
| M15 | Decided: bulk movies for another organization go on the default price list, like every other new event, and the rights are a rental with no LNL fee on the first showing of each film. | 1.6 |
| N2 | Decided: the public feed goes a year back and keeps an event once it is closed. Canceled and declined ones still drop off. | 2.6 |
| S7 | Decided: sending the Workday bill payment form adds nobody to the client, the same rule as S6. | 1.3 |

## Scope and order

Decided 2026-12-10: the goal is all of Phase 1, and maybe most of Phase 2. Phase 3 (Slack and the rest) waits until Phases 1 and 2 work. Stages are built in order, one at a time, each stopping for review (R2):

1. Phase 0
2. 1.1 Event kinds, visibility and calendar notes
3. 1.2 Statuses and the scheduled jobs
4. 1.3 Event fields
5. 1.7a The survey rewrite (moved up 2026-12-10: it needs only the scheduled jobs and Happened from 1.2 and the requester from 1.3, and it ends surveys being sent only when someone happens to open the event page)
6. 1.4 Nesting and 1.5 Crew and check-in (they go together; check-in tested on phones)
7. 1.7b CC reports (needs the lead positions from 1.5)
8. 1.6 Line items, pricing and documents, events and finance in one change (M6), with the Treasurer
9. 1.8 Duplication
10. 1.9 Remove the compatibility fields
11. Phase 2, except the intake form, which is held as its own later project (D10)

Phase 3 is on the back burner until Phases 1 and 2 work.

**Branches** (decided 2026-12-10): stage branches come off `claudes-plan`, not `dev`, because `origin/dev` is far behind (see "What the code looks like today"). This is an exception to the repository's usual rule, for this work only.

Every migration is rehearsed on a production copy both ways before its stage ships, and members are taught with a short GBM walkthrough and help pages (R3).

**Review (decided 2026-12-10, R2).** The maintainer is the only developer, working with agents, and approves every stage. For each stage:
1. The agent builds it on a branch off `claudes-plan`, stops, and hands over the uncommitted diff, a proposed commit message, and the rehearsal commands.
2. The maintainer reviews the code and runs the migration rehearsal on a production copy, forward and back; the counts go into this plan.
3. The people whose work it changes try it on the **staging site**: the VP for statuses, crew and check-in; the HP for movies; the Treasurer for anything touching finance (1.2's closing, 1.3's payer and No bill needed, 1.4's group bills, all of 1.6). Their input is advisory.
4. The maintainer decides later where it merges and when it reaches `master` (BR1: the remote has no `dev` branch).

The staging site isn't documented in `docs/develop/`; add a short note there (where it is, how it is deployed, what data it holds) when the first stage goes to it.

## Readiness for Phase 0 to 1.5

Added 2026-12-10. What each stage still needs before it can be built. A stage is ready when every line under it is settled. Decisions go in the stage itself and in the Open decisions table; this list is only the checklist.

**Phase 0**
- [x] 0.2 and 0.3 decided (2026-12-10; see the addendum).
- [x] BR1: each stage on a new branch made from `claudes-plan`; merging decided later.
- [ ] The unconfirmed bugs from the outside analysis: write a failing test for each before fixing it. No decision needed, only work.

**1.1 Event kinds**
- [x] D12: 2012 `Event` rows are read-only history (decided 2026-12-10).
- [x] N1: academic days typed in by hand, with a yearly copy forward; importing may come later (decided 2026-12-10).
- [x] Default visibility (decided 2026-12-10): Event and Movie Public; Internal, Rental, Placeholder and Test / Joke Members. No kind defaults to Officers.
- [x] Internal's sub-type: an admin-editable `EventSubtype` table, seeded with training, setup, strike and maintenance (decided 2026-12-10).
- [x] Migration: existing rentals and internal events become Event, and officers fix their kind by hand afterwards (decided 2026-12-10). A list of likely ones, found by name, helps them find which to fix; nothing is changed automatically.

**1.2 Statuses**
- [x] Scheduled jobs ship with 1.2 (decided 2026-12-10), with the existing cron jobs folded in and documented in `deploy.rst`.
- [x] Production's crontab (checked 2026-12-10) has no active lines, so the new line is the first; nothing old to remove. The release notes should say that the weekly billing digest will start arriving. The start/end emails stay off until their target address is fixed (see 1.2).
- [x] W1: the allowed status moves (decided 2026-12-10).
- [x] CX1: who can cancel (decided 2026-12-10).
- [x] V1: visibility on backward moves and canceling (decided 2026-12-10).
- [x] Old-to-new mapping written from production's counts and confirmed, with M11 and M12 decided (2026-12-10, see 1.2).
- [x] Kinds with no bill close automatically after Reviewed (decided 2026-12-10; see 1.2, "Closing events with nothing to bill").
- [x] Reopen returns an event to the status it had before, with the option of an earlier one (decided 2026-12-10).
- [x] Notifications per transition: keep today's, add crew notices on Cancel and Reopen (confirmed 2026-12-10). S6 decided.

**1.3 Event fields**
- [x] F1: off-campus places stay `Location` rows under the existing "Off Campus" building (decided 2026-12-10).
- [x] F2: "setup complete by" is optional (decided 2026-12-10).
- [x] F3: exec and the LNL Contact call the rain plan; crew notified, client not emailed; old rain rows converted later by an optional command (decided 2026-12-10).
- [x] F4: 25Live is still used, so the link stays (decided 2026-12-10).
- [x] Client roles: requester (person), clients (organizations), payer (organization); no billing contact. Fields copied across unchanged; an empty payer stays empty (decided 2026-12-10).
- [x] Times: required as today, with a "time not known yet" box (F7, decided 2026-12-10); finance needs no change.
- [x] F6: "LNL's own event" tick box (decided 2026-12-10).
- [x] Rain-location matching: no longer needed before 1.3 ships; the conversion command is run later, by choice, with `--dry-run` first.

**1.4 Nesting**
- [x] D5 name: Occurrence; check-in on the Event across all its occurrences (decided 2026-12-10).
- [x] D5 shared rig and G1: four fixed levels, Program → Group (one payer) → Event → Occurrence (decided 2026-12-10).
- [x] G2, G4, G5, G7 decided (2026-12-10).
- [x] G3 and G6 decided (2026-12-10).
- [x] G9: Programs and Groups are their own tables; Groups have no lines (decided 2026-12-10).
- [x] G10: showings still to come are reviewed early and billed with the rest (decided 2026-12-10).
- [x] G8: Programs and Groups never limit their Events' visibility (decided 2026-12-10).

**1.5 Crew and check-in**
- [x] C7: anyone who can sign in can check in (decided 2026-12-10).
- [x] D6 and C8: roles are an admin table with a seed list; required trainings start empty; a missing training warns (decided 2026-12-10).
- [x] C1: no position suggestions from services, for now. C2: one person can hold several positions on an event (decided 2026-12-10).
- [x] C5: a shadow is just a role added in the admin, no special code (decided 2026-12-10).
- [x] C6: typed hours kept and marked; forgotten check-outs closed by the job and fixable by the person or a lead; nothing blocks saving (decided 2026-12-10).
- [x] C12: hours keep today's shape (decided 2026-12-10).
- [x] V1b: only those who can see an Involved event check in to it (decided 2026-12-10).
- [x] Kiosk API: nothing to keep. The crew attendance endpoint no longer exists (removed with the API's token flow); check-in is the site's own pages (checked 2026-12-10).

**Phase 0 and 1.1 are ready to build.** The review against the code (2026-12-10) reopened four decisions for later stages: W1 (1.2), F6 (1.3), G8 (1.4) and C12 (1.5); all four have since been decided. Besides those, what remains is work: the regression tests for the unconfirmed bugs (Phase 0) and the rehearsals on a production copy (counts recorded in the addendum).

## Where the conversation stopped (2026-12-10, after the review)

Every decision for Phase 0 to 1.5 is made. Still open, for later:
- D11 (Slack features) and the rest of Phase 3, deferred until Phases 1 and 2 work.
- The intake form, held as its own later project (D10, P1).

## Progress

The stage sections and the Open decisions table are the record of what was decided. The full decision log of 2026-12-09 and 2026-12-10 is in the addendum; where it disagrees with the stage sections, the stage sections win.

- 2026-12-09: first draft written. Nothing built.
- 2026-12-10: every decision for Phase 0 to 1.5 made with the maintainer, and most later ones (see the stage sections and the Open decisions table).
- 2026-12-10: reviewed against the code on `claudes-plan`. Corrected: the hidden-events permission is `view_hidden_event`; finance's and the event page's Close go through the workflow; Reopen from Closed added; Movie means projection services only; migrated sensitive events count as set by hand; M12 is a command that honors `close_refusal`, and M11's effect on Balances is measured first; the start/end emails stay off; the scheduler gets a lock, per-job error handling and times of week; permissions keep `approve_event` and are granted like finance's 0006; `ccinstances` is kept in sync; price freezing needs a through model and a drift check; stage 1.9 removes the compatibility fields. Decided with the maintainer: Programs and Groups are their own tables and Groups have no lines (G9); times stay required with a "time not known yet" box (F7); statuses are fixed codes in a `state` field (W2); closed events take hours (W3); check-in opens at the earliest start, no lead-in (C13); leads never have to confirm hours (C14). Reopened: W1, F6, G8, C12. Split: the security details, production counts and decision log moved to the private addendum, so this plan can be committed.
- 2026-12-10: G8 decided: Programs and Groups never limit their Events' visibility. C12 discussed: activation needs to know what people crewed (5 events, including at least one each of sound, lighting and projection), so hours must keep a category; proposal in the conversation, not yet decided.
- 2026-12-10: A1 decided: the activation list checks the sound, lighting and projection rule (0.11, Phase 0). C12 proposed: hours keep today's one row per person, event and category, so nothing that reads hours changes.
- 2026-12-10: C12 decided: hours keep today's shape.
- 2026-12-10: W1 decided (the table in 1.2): quote acceptance notifies exec and an officer confirms; Declined only before LNL said yes, Canceled records who called it off; early review with a warning and reason; Unreview until a bill exists; no Cancel from Happened on; backward moves kept; cancellation costs (paid, non-refundable rentals; services once setup started) billed case by case through "Bill cancellation costs", a finance change for the Treasurer to OK (OK'd 2026-12-17).
- 2026-12-10: F6 decided: "LNL's own event" is a tick box on the event, independent of payer and clients, defaulted by the kind (on for Movie), recording No bill needed and counted as a new Internal client type in finance; no special LNL client. Replaces the "Internal, no bill" payer everywhere. Every decision for Phase 0 to 1.5 is made.
- 2026-12-10: second review against the code. Corrected: start with 0.2; no `dev` branch on the remote; the Approve-warning bug dropped (not on this branch), three others confirmed; check-out's no-chief crash; 0.5 is a `ModelAdmin` change; 0.7 adds the billing email and the setup calendar title; activation reads only `counts_for_activity`; 1.1 moves published-readers to visibility so `approved` mirrors status only; existing permission names kept; Placeholders move to Members visibility; Unreview returns to the status before the review; quote acceptance never confirms (documents table fixed); M12 is a command everywhere; M11 leaves canceled 2012 events alone; "setup complete by" becomes nullable; time-unknown events are all-day in iCal and flagged in the API; -Elect officers added in the admin, not fixtures; `org_to_be_billed` noted; `NoBillNeeded` gets an `automatic` field; Group leftovers from before G9 removed and a Group's quote defined; Hall of Shame counts Group leads once; ccinstances sync rule; hours uniqueness enforced in code; C11 written into 1.5; the through-model migration is state-only; only `Service.shortname` is removed in 1.9; more overlapping branches named in 0.1. Opened: BR1, CX1, V1, G10.
- 2026-12-10: Decided BR1 (each stage on a new branch from `claudes-plan`; merging later), CX1 (officers, plus the requester and client members on their own event before Happened), V1 (backward moves keep visibility; Canceled drops off public calendars and the API) and G10 (showings still to come are reviewed early and billed together). V1b (check-in on Involved events) opened.
- 2026-12-10: V1b decided: only those who can see an Involved event check in to it. Every decision for Phase 0 to 1.5 is made.

### Built

The maintainer asked for every stage to be built in order without stopping for review, on one branch (`events-overhaul`), with a report of anything that differs from this plan. Each entry says what differs.

- **0.2** built 2026-12-10: the permission fixes, with a regression test for each. Differs: nothing. Changing services now needs `adjust_event_charges` on the event, the rule the 2012 form already used, so officers and the event's chiefs keep it and everyone else sees services as text.
- **0.3** built 2026-12-10: private storage, a permission-checked page for event files, and the `private_files` command that moves existing ones (steps in `docs/develop/deploy.rst`). Differs: receipts keep their stored names and their files are not deleted with the entry, because finance copies and restores entries; only their folder changes. Uploaded bank exports waiting to be confirmed are stored privately too. Deleting a meeting's file is now a confirmed POST, since it deletes the file for good. Production still has to set `PRIVATE_MEDIA_ROOT` and run the command.
- **0.4 and 0.8** built 2026-12-10: check-in and check-out share one window (`events/checkin.py`), long shifts keep their days, and chief setup time and place are optional. Differs: check-in now also asks that the event is approved, because without the need for a chief's setup time every unanswered request would have been offered once its date came. Also fixed on the way: check-out overwrote hours typed with no category; the edit-hours link names its row, for people with two.
- **0.9** built 2026-12-10: the 25Live lookup (`events/live25.py`) gives up after 5 seconds, after everything else is saved, and says so.
- **0.5, 0.7, 0.10 and 0.11** built 2026-12-10. 0.5: a price list billed events use warns, offers Django's "Save as new", and takes a tick to change anyway; it covers price lists only, not the base price on a service or extra. 0.7: `Category` gained an order. 0.11: someone missing both a category and PIT 1 is listed once, under the missing category. Differs: nothing.
- **0.6**: each bug fixed in Phase 0 has a regression test. Both discount bugs are real (an automatic discount is only ever added, and one with no price list is skipped without a word); they are fixed in 1.6, as planned there.
- **1.1** built 2026-12-11: `EventKind`, `EventSubtype`, `CalendarNote`, visibility on every event, and every reader of the old flags moved to `events/visibility.py`. The old flags follow the new fields on save, and a command that still sets an old flag carries over. Differs or added:
  - The `needs_approval` flag was left out: 1.2 gives every kind the same lifecycle, so nothing would read it.
  - A kind has a `purpose` (new events, bulk movies, not ours, tests), so code finds the kind it needs without naming it.
  - Placeholder is seeded with `counts_in_stats` off, since LNL isn't doing those events.
  - Involved and Officers both use `view_hidden_event`; `view_test_event` is no longer read.
  - Setting a visibility has its own permission (`edit_event_visibility`, granted to Officer). Setting the kind needs the site-wide `edit_event_flags`; the person who entered an event and a client's owner no longer hold that on their own events.
  - The old "full" calendar feed has no login and used to include unapproved events. It now gives the same as the public feed.
  - Meeting notices list only Public events, because each notice has a web page with no login.
  - The migration marks Movies (every service is projection), tests and the rest as planned. Likely rentals, internal events, placeholders and mixed projection events are a filter on the admin's event list, with an action to change their kind.
- **1.2** built 2026-12-11: the nine statuses in `state`, the status log, `events/workflow.py`, a page for each move (`events/views/steps.py`), the scheduler (`data/jobs.py`, `run_scheduled_jobs`), the $0 review, closing by itself, and finance's side of it. The migration rehearses both ways on a copy of production. Differs or added:
  - Unreview and "Bill cancellation costs" use `review_event`, as the moves table says, not permissions of their own. Going back a step, Expected to Requested and marking an event Happened by hand use the existing `edit_event_status`. The only new permission is `accept_event`.
  - "Confirmed on an estimate" doesn't warn yet, because nothing records a quote's acceptance until 1.6.
  - Code that still sets an old flag (the admin, an import command) moves the status with it and is logged as "Changed outside the event page". The admin shows the status fields and can't edit them.
  - Cancel, Decline, Reopen and the rest are pages instead of dialogs, so each has room for its warnings, a reason and who called it off.
  - The "Status" choice in people's notification preferences no longer does anything, because the status isn't a field on the edit form any more. 2.7 makes status notices declarative.
  - The clean-up list is the event list's "Never settled".
  - Production still needs: the crontab line, then `close_finished_events --dry-run` and `close_finished_events` (M12), and the Treasurer told that M11 takes old 2012 events off "Billed, not paid".
- **1.3** built 2026-12-11: time not known yet, the optional setup deadline, other places and the rain plan, requester / clients / payer, the LNL contact's default and stand-ins, "LNL's own event", and who is showing on the bulk movie form. Differs or added:
  - `location` stays the place the event is in now, and calling the rain plan changes it, so no reader had to change. The main and rain places are remembered beside it.
  - The boxes asking to add the requester to clients are on a page shown right after saving, instead of on the event form, because the form doesn't know who is missing until it is saved.
  - Ticking "LNL's own event" needs the site-wide `edit_event_flags`, like the kind, since it decides whether anyone is billed.
  - Confirming also warns, and asks why, when there is no LNL contact on a kind that needs crew.
  - LNL's own movies are not marked billed in bulk, so they don't wait for a multi-bill.
  - Meeting notices pick events by their start instead of their setup deadline, which can now be empty.
  - Rolling back on a copy of production leaves `datetime_setup_complete` as `datetime(6)` where it was an old `datetime`. Nothing else differs, and no value changes.
  - Production needs, in the admin: the kinds' default LNL contact positions, any "stands in for" links, and the Movie kind's usual location.
- **1.7a** built 2026-12-11: questions and answers as rows, sent by a scheduled job with a link of its own, old answers counted together with new ones, and the 25Live and missing-payer jobs. Differs or added:
  - Only the requester, the client's people and whoever has the emailed link can answer. Signing in is still needed (S2).
  - Lighting and sound are only asked about when they were booked. Three questions are reworded, and the workorder-tool questions are kept for their answers but no longer asked.
  - A question that has been answered can't be reworded in the admin, only retired.
  - The missing-payer notice is one weekly email to the VP list covering the next three weeks, not one per event.
  - The link's key is worked out from the event, so there is no token column to store.
- **1.4** built 2026-12-11: Programs, Groups, an occurrence's own place, the group review and the group's bill. Leads and positions on a Group come with 1.5, its costs from finance with 1.6. Differs or added:
  - A group needs a payer, or the "LNL's own events" tick, before it can be saved.
  - An event still at Requested, Accepted or Expected holds up its group's review, since it can't be reviewed itself.
  - A $0 event in a group is not marked No bill needed by itself; only a group that comes to $0 altogether is.
  - The bulk movie form makes a group for each week's film and has a box for the term's program.
  - One new permission, `edit_event_groups`, granted to Officer.
- **1.5** built 2026-12-11: roles and positions, sign-ups, "My calls", check-in by anyone who can see the event, hours written at check-out, forgotten check-outs, typed hours saying who typed them, positions on a Group, and the no-lead notice. Differs or added:
  - The person picker lists active members first for every role, since it looks people up as you type and can't know the row's role.
  - Cancel and Reopen notices also go to people who signed up.
  - The old page that removed a crew chief and the meeting page's own crew chief form are gone; both were replaced by the positions page. The meeting's button now needs `assign_positions`, the permission that page checks.
  - "Add me as crew", which made an empty hours row, is gone.
  - Crew chiefs had stopped being told they were one: a library update changed how the preference reads, so no email or Slack message had gone out since. It is fixed, so chiefs will start getting them again.
  - A position given on a Group sends one message about the Group, not one per event.
  - Rolling 0035 back brings `max_crew` back empty, since the field is dropped.
  - Check-out pages show the event's own categories, and General, which has no category.
- **1.7b** built 2026-12-11: reports with drafts that save themselves, reports on a Group, crew notes, reminders, the Hall of Shame, and a link to what was written last time. Differs or added:
  - A lead put on a Group is sent to the Group's report from any of its events. It is due once the Group's last event is over.
  - "Last time" is the latest event for the same client with the same name apart from the year. 1.8 adds the event a duplicate was made from. Removed 2026-12-16, to be redone as part of [event-series.md](event-series.md).
  - The reminder also goes out when the report is in but the event has no hours.
  - Reminders can be sent for a reviewed or closed event too, since a report never locks.
  - The contact, the client's people and whoever entered the event lose the right to add a crew chief report. Crew with hours get a note instead.
  - Home lists what is owed until the event is reviewed, with no date limit. The reminders, the person's profile and the Hall of Shame carry on after that.
  - Rolling 0038 back moves a Group's report onto its first event.
- **1.6** built 2026-12-11: frozen prices, drag order, questions for each service, vendors, quotes and estimates as sent documents, recording an answer, both discount bugs, and "Costs from finance". Finance's suite passes, and on a copy of real rows freezing changed no event's total. Differs or added:
  - The freeze of events already billed is finance migration 0013, because the bills are finance's. `manage.py price_drift` lists the bills whose event had already moved; the Treasurer can run it at any time, since freezing keeps the difference as it was.
  - A wrong price (a discount or fee with no percentage on the price list, or no price list) is an error on the page and needs a reason to quote or review. It doesn't stop the page from drawing a total.
  - A discount the event earned by what is booked goes when it no longer earns it. One ticked by hand stays, which takes a new `automatic` mark on each event's discount.
  - "Confirmed on an estimate" warns, and the note can say how the client agreed. The status log keeps both. The note is optional (decided 2026-12-11): until clients are used to accepting quotes, that is most confirmations.
  - New permission `send_event_documents` (Officer). Crew chiefs can still change charges, but not send a quote.
  - Rentals still take `adjust_event_charges`, not "anyone who can edit the event" (M4): a client can edit their own event, and rentals set what they pay.
  - The bill emailed for one event is kept as a document, and a group's multi-bill is kept on the group. Every multi-bill also keeps each invoice beside the email that sent it (finance migration 0014), because one for events in no group has no page here to be kept on.
  - A Group's quote is a page listing its events, then each event's own pages.
  - The questions start empty, like the services' descriptions. They are written in the admin.
  - WeasyPrint can't run on the machine this was built on. Its drawing of a Group's page was checked as HTML only, so look at one before relying on it.
- **1.8** built 2026-12-11: duplicating an event or a Group, with what to copy ticked, rescheduling a canceled event, and a series. Differs or added:
  - The date starts at the same weekday next year and can be changed, so an offset isn't typed separately.
  - It is a page, not a dialog, and it makes the copy at once instead of opening the New event form filled in.
  - A series is weekly or every two weeks, up to 30 events. It is worked out with plain dates, so `django-recurrence` isn't used directly.
  - An officer who can confirm events can make the copies Confirmed, which a term of weekly trainings needs. It skips the confirm page's warnings.
  - A Program isn't copied, only Groups. Events under a Program directly stay in it.
  - Duplicate now refuses an event the person can't see.
- **1.9** built 2026-12-11: the old status flags and word, `sensitive`, `test_event`, `EventCCInstance` and the services' codes are gone from the database. Differs or added:
  - `event.approved`, `reviewed`, `closed` and `cancelled` stay as read-only answers worked out from the status, because about a hundred pages and templates ask them and a missing one would fail silently in a template. Nothing can set them, and every query filters on the status.
  - The computed `status` word stays too. It is the only place that says where a reviewed event's bill is.
  - Who approved, reviewed, closed and canceled each event, and when, moved into the status log first (0044). On a copy of real rows, every one of those dates and people is there afterwards. A reviewed or closed day nobody recorded is marked as not known.
  - Old chiefs' setup times became their position's call time, and a setup place other than the event's went in its note.
  - Check-in no longer opens at an old chief's setup time, only at the event's or its schedule's.
  - The flags were dropped in one migration, the crew chief rows in another and the codes in a third, instead of one each.
  - Rolling back on production fills the old columns in from the status and the log. It doesn't bring back the old status words, the services' codes, or the day a canceled event was also marked closed, and date columns come back as `datetime(6)`.
  - The dead workorder code that read the services' codes went with them (`events/managers.py`, `EventManager`).
- **2.1** built 2026-12-11: the Open positions page, asking for one, exec's view of who asked, and the full-screen board. Differs or added:
  - An event with no lead position is offered as needing a crew chief, since few events have their positions added up front. The position is made when the first person asks.
  - New permission `see_crew_interest`, granted to the Officer and AVP groups. Assigning still takes `assign_positions`, so an AVP sees who asked and an officer assigns.
- **2.2** built 2026-12-11: the yearly check, the email that asks for it, and "Its details checked" on the event page. Differs or added:
  - There is no request form in the DB yet (2.4), so "on the first request of the year" became: asked on a Monday once something is coming up.
  - The year starts on August 1. A client that is one person is never asked.
  - Only the person in charge can do it, the same people who can already edit its billing and its people. They can't change the fund from student organization to department, or back.
  - **Removed 2026-12-15** at the maintainer's request: the site shouldn't email clients on its own to check their details. The job, the check page, the "Due" tags and "Its details checked" are gone (migrations 0076 and 0077). A client's details are best brought up to date when an event is made for it.
- **2.3** built 2026-12-11: a page for each quote and estimate, opened by a link, with Accept for the client's people and a print button. Differs or added:
  - Each version keeps its own lines, so the page shows what was sent even after the event changes. Documents sent before this have only the PDF.
  - "Print for FR" is a print button on the same page, not a separate mode.
  - The link's key is worked out from the document, like the survey's, so there is no token to store or to cancel.
- **2.3 changed 2026-12-15** (maintainer): the site no longer emails quotes or estimates, and the client's page and its Accept are gone. An officer makes one in a click (the price is shown first only when something is wrong), it is kept as a version, freezes the prices if a quote, and downloads for them to attach to their own email, since a quote comes up in a thread and should read like a person wrote it. Officers record the yes. An interactive quote page for clients may come later.
- **2.5** built 2026-12-11: kinds of file, links beside uploads, photos with a marketing tick, the patch and the pull list. Differs or added:
  - The kinds are edited in the admin, seeded with the six in the plan plus "Music or video" and "Other".
  - Anyone who worked the event can add photos, through the `event_images` permission they already had.
  - Anyone in a position can edit the patch and the pull list, not only their own area's.
  - The patch and pull list are on a page of their own at the end of the workorder PDF, with the schedule and who does what, because the other pages are one for each service category.
  - The policy on what goes where is on the help page; nothing enforces it.
- **2.5 changed 2026-12-15** (maintainer): the patch is gone (migration 0067 drops it), and so is the crew's "My area's notes and files" page. Add photos is gone too, with its marketing tick and the file kind's "is a photo" box (migration 0068); a photo is now just a file added through Edit files, and a duplicate copies it like any other. Then the kinds of file went as well (migration 0069), and Edit files stopped asking which services a file is for; the tags already on files stay for the workorder's "attachment available" notes. The pull list stays, made easier to use at the shelf: each line says where it is pulled from (a location marked as holding equipment), the Files tab splits it by place, a tap ticks a line off without reloading, a short form under it adds one, another event's list can be copied in as a starting point, and an open page picks up others' ticks every ten seconds and on coming back to it.
- **2.6** built 2026-12-11: one place decides what is on every calendar, the Calendar page, and each person's own feeds. Differs or added:
  - Office hours are behind a tick box and in a feed of their own. With everything on one calendar they buried the events.
  - A calendar app can't sign in, so the members', exec's and "my calls" feeds have a secret address for each person. It follows their permissions, and they can make new ones.
  - The list pages' calendars still show only their own list, drawn by the same code.
- **2.7** built 2026-12-11: one list of who hears about each status change, sent by `workflow.move`. Differs or added:
  - Crew notices follow each person's preference, by email, Slack or both. They were email only.
  - "Status" in the preferences works again: anyone in a position who ticks it hears of every change.
  - Messages go after the change is saved, and one that fails is logged instead of undoing the change.
  - Reworded: "Event confirmed" instead of "Event Approved", and the decline and cancellation emails say to reply.
  - Only status changes are in the list. Edits, files, positions, reports and worktags keep the messages they had.
- **Not built:** 2.4, the intake form, held as its own project; Phase 3 and Slack, deferred.

### Going over it

2026-12-11: the whole build was read against this plan, line by line, and corrected. One migration was added, finance 0014, for the invoices sent with multi-bills.

Missing or not as planned, now done:

- **1.2:** "Not ours, keep on calendar" never reached the members' calendar, which listed only confirmed events. The calendar now shows whatever members may see, whatever its status, and a canceled event stays on it, marked. Not-ours events also leave the lists of requests and Home's "waiting for an answer". A new event made as a Placeholder is on the calendar at once, since nobody confirms what LNL isn't doing.
- **1.2:** after a quote is revised, the event says "Revised quote not yet accepted" until the client says yes. Closing an event whose money isn't settled warns and asks why. The status log keeps what someone was warned about beside their reason. Canceled and declined events have a list, "Called off".
- **1.3:** a kind's usual payer fills in whichever kind is chosen, and a program's comes before it. "LNL's own event" is hidden on kinds that are never billed and grays out SGA-funded. Confirming an event with a changed client asks about adding the requester, as saving one does. Emails, workorders and bills printed midnight to 23:59 for an event with no times; they say "time TBD".
- **1.4:** a closed or called-off event keeps its payer when its group's changes. An event that joins a reviewed group, or has its own review undone, sends the group back for review. Reviewing one event of a group says it is billed with the rest.
- **1.5:** people can share their own hours out again after checking out. The forgotten check-out message follows their preference. The notice about events with no lead covers the whole week ahead, so one confirmed late is in it, and movies and other projection-only events go to the Head Projectionist's list instead of the VP's.
- **1.1 and 1.6:** the bulk movie form asks whether LNL gets the rights, with the estimate.
- **1.1:** a movie counts as projection whether or not a service is booked. LNL's own movies book none, so they were missing from the Movies page, the purple bar, finance's Projection side and the hours people could file.
- **1.2 and G10:** an event that needs no bill closes only once it is over and its crew have had time to check out, so a group can be reviewed with showings still to come. The Billing page won't close one sooner, and the event's own page asks why. While it waits, its status says "No Bill Needed" instead of "To Be Billed".
- **1.6:** confirming without an accepted quote warns, and the note can say how the client agreed, without having to (decided 2026-12-11). Every multi-bill keeps its invoice as it was sent.
- **1.8:** the Duplicate page asks who can see the copy (decided 2026-12-11).
- **2.3 and 1.4:** the payer's people, and whoever is in charge of it, can open the event they are asked to pay for before it is confirmed.
- **R3:** the general body meeting walkthrough is `docs/help/events/whats-new.rst`.

Also: a client's or an event's name on a few older form pages is shown as written, and a form whose labels sit above their boxes no longer pushes them to the right.

Bugs fixed, each with a test: check-out ignored "Change the times" and brought back old ones; Reopen offered Reviewed for a canceled event whose cost review was undone, and the crew were told twice; copying a group moved every event to the group's place; LNL's own event with no client couldn't be reviewed alone; a new 25Live code could keep the old link; asking to be crew chief could make a position on an event that wanted none; confirming didn't work the automatic discounts out again; the ID card page took any event; a series marked every copy as the replacement; a position kept its old reason; a survey sent twice, or a calendar date that made no sense, was a server error; so was adding a new event to a group from the New event form; running one scheduled job by hand before the first ordinary run stopped the daily and weekly ones for good; hours filed at check-out under someone's position couldn't be saved again on the typed form; "Never settled" hid requests more than a year old.

The same rule was written in several places, so the structure changed:

- `events/lists.py` defines each event list once. The list, the calendar beside it and Home read it, where each had its own copy and some disagreed. `views/list.py` went from 766 lines to about 160, and nine calendar views to one.
- `events/tell.py` sends every message to the crew and exec, after the change is saved. Four modules had their own copy, and one that failed could stop a position being filled.
- `events/making.py` is what every new event starts with. The New page, the bulk movie form and copying each did it their own way.
- `data.jobs.each` runs a job over its rows, so one that fails doesn't stop the rest.
- `crew.calls_of` is where someone is expected, for *My calls* and the calendar feed, and `crew.categories_on` is what hours on an event can go under, for check-out and the typed form.
- `checkin.not_over` is whether closing an event would stop its crew checking out, for the scheduled job, the event page and finance.
- The old workorder forms and widgets nothing used are gone.

Decided by the maintainer on 2026-12-11: the Duplicate page asks who can see the copy. It starts as the original was if an officer had hidden it, and someone who can't choose who sees events gets a copy hidden the same way. The step in "Rolling the whole branch back" stays a step to run by hand. Confirming without an accepted quote warns, and a note saying how the client agreed is welcome but optional. Only the first of a series replaces a canceled event. An event taken out of a group keeps its payer and "LNL's own". The list of confirmed events with no lead goes out every day until each has one, movies and other projection-only events to the Head Projectionist's list and the rest to the VP list.

### Rolling the whole branch back

Rehearsed 2026-12-11 on copies of the SQLite and the production MySQL data. Forward works in one go. Back needs one step by hand, because events 0046 makes the old crew chief rows again with no setup place, and before 0022 that column couldn't be empty:

1. `python manage.py migrate events 0045`
2. Run this on the database: `UPDATE events_eventccinstance SET setup_location_id = (SELECT location_id FROM events_baseevent WHERE events_baseevent.id = events_eventccinstance.event_id) WHERE setup_location_id IS NULL`
3. `python manage.py migrate finance 0011`, then `meetings 0002`, `accounts 0015`, `data 0012` and `events 0020`.

That line isn't in 0046's reverse because committed migrations are never edited (the maintainer kept it that way, 2026-12-11). A restored backup is the better way back on production, since the old status words and the services' codes don't come back.
