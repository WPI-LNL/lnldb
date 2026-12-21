# LNLDB UI/UX overhaul, part 2: search, navigation, meetings

Branch: `ui-overhaul` (part 1 committed 095e499..a7ea179 + cleanup commits). Mode: Operate. Brief shaped with /impeccable 2026-12-09. Status: all phases done (2026-12-09), commits c1a7dc0, eb60b4c, e90389b, d5b6eb9 and f8f7cca on `ui-overhaul`, since merged into `claudes-plan` and pushed. The user asked for all phases in one go, with a commit after each (2026-12-09). How the finished pieces work is in `docs/develop/front-end.rst` (pager, Cancel, event table, search), `docs/reference/meetings.rst` and `docs/reference/emails.rst`.

## Who and why
Crew, chiefs and officers at a laptop (phones must still work) who need to find a record or a page fast, and officers who set up meetings every week. Success: type something half-remembered and land on it; reach any page without knowing where it lives; set up a term's meetings in one form, without the invite emails failing.

## User decisions (2026-12-09)
- "Jump to any page" = both: finance's pager on every long list, and page names as "Go to" results in the top-bar search.
- Search typo tolerance: in-app fuzzy (DB narrows, RapidFuzz ranks; RapidFuzz 3.11 already in requirements). No search server.
- Meeting time: date + start time + end time; duration is derived and stored as today (no migration).
- Batch meetings (#994): a Repeat option on New meeting, with a preview of dates you can untick.

## 1. Search (#818, #971, #744)
- One search page, `/db/search/?q=&in=` reached from the top-bar box. Scope chips: All · Events · People · Clients · Meetings · Locations · Pages (+ Bills/Finance only for those with access). Scope lives in the URL.
- Matching: each word must match some field, by substring OR by fuzzy match (RapidFuzz ratio over names/titles; threshold tuned on the real-data copy). Exact/prefix matches rank above fuzzy ones; recent events rank above old ones. "Did you mean" is unnecessary: fuzzy hits are just shown, marked "close match".
- More fields: event names, descriptions, location, client and crew chief names; people by first/last/nickname/username/email; clients by name/shortname/email; meetings by type/date/agenda/minutes; locations by name/building.
- Event filters when scope = Events (#744): date range, status, has a chief. These reuse the event list's URL params, so "Show all in event list" hands off to /db/events/.
- Permissions unchanged: each section only for someone who could open its page (part-1 rule).
- Top-bar box gets a small dropdown of the top hits plus "Go to" pages as you type (debounced fetch of a JSON endpoint built from the same code). Enter opens the full results page. `/` or Ctrl+K focuses it.
- States: <2 letters, nothing found (suggest widening scope), hundreds of hits (capped per section, "see all N").

## 2. Navigation and consistency
- Go-to pages: every tab, view and action in `data/navigation.py` becomes a searchable destination (label + area + synonyms such as "bills" → Billing). The menu's own permission rule decides what is offered, so nothing appears that you can't open.
- Pager: lift finance's pager (first/last, pages around, "Go to page __ of N", keeps the querystring) into a shared tag + partial; finance keeps its look via the same partial. Use it on the event list, meeting list (past meetings), members/users, clients, projection and any other paginated list.
- Consistency pass: run /impeccable critique on representative pages per area (list, record, form) and fix what breaks the part-1 rules (page head owns actions, tab row owns navigation, one main action per tab, shared rows/filters). Findings and fixes are recorded here before building.

## 3. Meetings: create/edit form
- One page, not five tabs. Top: Type, Date, Start, End, Location. End fills to start + the length of the last meeting of that type (fallback 1 h) and keeps the gap when start moves; end before start is an error in words.
- Repeat (new meetings only): Does not repeat / Weekly / Every 2 weeks, "until <date>"; a live list of the dates it will create, each untickable; saving makes one meeting per date (one transaction) and sends one invite per meeting.
- Agenda below the times; attendance, minutes, closed minutes and attachments stay on the meeting page / edit page as their own sections (not on New, where they're empty). Closed minutes stay permission-gated.
- Delete moves to the meeting page header's More menu (not a red button beside Save).
- Attendance (#1006): "N of M active members" beside the attendee count on the meeting page and list (Active group at the time of viewing). #1007: the attendance picker searches first and last name only (nickname is shown, not searched); username kept as a fallback only when nothing else matches.

## 4. Meeting emails (bugs)
- #732 (High, data leak): notice and CC-notice event pickers exclude sensitive (and test) events; the email template filters them too, for old notices.
- #1001: send_invite does nothing when there are no recipients and no attendees.
- #598: invites stop listing every attendee in the .ics (the likely reason Outlook shows everyone despite BCC); one ATTENDEE per message or none. Verify with a generated .ics.
- #995: Unsubscribe/opt-out links → https://lnl.wpi.edu/legal/opt-out (no trailing slash) in email_base, email_generic and accounts OPT_OUT.
- #1010: DeleteMeeting cancellation moves from delete() to form_valid().
- #904: the events table at the bottom of meeting notices/invites gets a clean table layout (date, time, event, location, chief); tested in the email preview.

## Phases (one at a time, a commit after each)
0. #732 sensitive-event fix alone (small, security).
1. Search.
2. Navigation: go-to pages + shared pager + consistency critique/fixes.
3. Meeting form + repeat + attendance count + #1007.
4. Remaining meeting email bugs (#1001, #598, #995, #1010, #904).

## Boundaries
No new visual look; no stored-data changes except none planned (duration kept); finance wording/standards untouched; tests per phase (--parallel 16); help docs updated for search, meetings.

## Issues added (user, 2026-12-09)
- Rule: event UI and UX may change anywhere; the event model / data structure must not (no event migrations, no new event fields).
- Added: #978, #1033 (phase 2); #426 (phase 0); #602, #605, #555 (phase 4); #1034 (phase 3 + shared EasyMDE fix); #873 (phase 1); #329 CC edit exit, #582 Single Add, #804/#398 event table columns + phone rows (phase 2); #724 projectionist level on user page (phase 2). Not #808.

## Related open issues (all 96 open issues reviewed 2026-12-09)
- Clear fits, proposed to add: #978 clickable "Page X of X" (= phase 2 pager); #1033 "All events only goes back to 2016" (phase 2: reach the oldest page, check on real copy); #426 sensitive events on approval page (phase 0, same leak class as #732; check still real); #602 link to the record in calendar invite description (phase 4, shared generate_ics); #605 emails max 960px / narrow clients and #555 email render tests (phase 4 with #904); #1034 markdown boxes blank until clicked (EasyMDE drawn while hidden; phase 3 drops the tabs that cause it on meetings, fix the shared cause for events too); #873 find associates who haven't graduated (phase 1 People filters).
- NOT #968 (user 2026-12-09: undecided how the projection filter should relate to services; do not touch it). Adjacent: #329 CC edit needs "exit without changes", #582 "Single Add" goes to bulk add (phase 2 consistency); #804/#386/#398 better / phone-friendly event tables; #974 date field "Today" button (check after port); #808 LNL-contact events and #724 projectionist level on the user page.
- Already done by part 1 / port / cleanup (close when merged): #937 My upcoming events on Home; #741 remove RT; #527 Update UI (Bootstrap 5); #354 navbar item; #971 (dup of #818).
- Out of scope, noted: #805 sensitive vs internal (would change #732's rule); #1046 OAuth2 email sending (Microsoft cutoff threatens every email in phase 4); calendar features #966/#796/#987/#548; event-email issues #721/#763/#766.

## Open
- None blocking. "Active member" = in the Active group; confirmed 2026-12-16, since officers are in both Active and Officer.

## Progress
- Phase 0 (c1a7dc0): notice pickers, saved notices, the meeting page's Events tab and the approval page's unbilled warning no longer show sensitive or test events to those who may not see them.
- Phase 1 (eb60b4c): data/search.py engine (one typo from 4 letters, two from 7, numbers and short words exact; close matches only when nothing exact), scopes with counts, event and people filters, "Go to" pages from data.navigation.destinations + SYNONYMS, top-bar drop-down (search_quick JSON, "/" and Ctrl+K), shared {% pager %} tag. Locations are not a scope (no location page); a place name finds its events. Bills are not a scope; their events and the Billing page are found instead.
- Decided while building: Typesense-style typo counts (OSA distance) instead of a similarity ratio, which flooded results ("alden" found every Allen); a year never typo-matches another year.
- Phase 2 (e90389b): shared pager on the event list, past meetings and finance (finance's own pager partial removed; the finance tag draws the shared one); #1033 All/Closed/Open lists no longer hide everything older than ten years; Cancel beside Save on every shared form wrapper (#329, lnldb_tags.form_back, falls back to the open tab's list); "Add one person" only where that form works (#582); projectionist level on the member page (#724); event tables sort by clicking a column name, a Columns menu remembered per list in the browser, Needs a chief starts with #804's columns, phone rows stack with labels (#398).
- Phase 2 consistency pass (impeccable critique, 18 findings): old striped tables moved to lnl-table with quick-find (Training, Projectionists, MDC, Workshops, My events); Workshops lost its duplicate add button, "Cancel" that deleted, dates bug, and /db/events/workshops/ now redirects; Secretary got a page header and plain empty states; My events is rows with one next step and a More menu; member page section headings, plain labels, quiet buttons, long lists folded to ten; client and survey headings; event page Yes/No instead of True/False, a red confirm for Cancel event; sentence-case titles matching view labels; footer aligned and its dead "Report a problem" link (RT) now mails the Webmaster; dark-mode outline buttons readable.
- Left from the critique on purpose: Finance keeps its own header (its standard); the event list's strike-through for unapproved events (an event-status decision for the user); quick-find on the event page tabs.
- Phase 3 (d5b6eb9): meeting_form.html replaces the five-tab crispy form for New and Edit: Type, Location, Date, Start, End (datetime and duration derived, no migration); picking a type fills start, room and length from its last meeting (meetings.forms.meeting_defaults); Repeat weekly or every 2 weeks until a date with an untickable list of dates, up to 30, one transaction, one invite per meeting (#994); New asks only what a new meeting has; Edit is sections (attendance, agenda, minutes, files) with jump links; Delete moved to the meeting page's More menu; "N of M active members came" on the meeting page and an Active members column on the list (#1006); attendance picker matches first and last names only, nicknames only as a fallback, and escapes what it shows (#1007, accounts.lookups.AttendeeLookup); Markdown editors redraw when their tab opens and a formset row added on the page gets a working editor (#1034, lnl.js, also fixes event services).
- Decided while building: the length default comes from the type's last meeting rather than a new field on MeetingType (no migration); "Active" is the group as it is today, not at the meeting date (no history of groups is kept).
- Phase 4 (f8f7cca): send_invite sends each subscriber their own invite naming only them, over one connection, and nothing when nobody is subscribed (#598, #1001); DeleteMeeting sends the cancellation in form_valid (#1010); calendar files carry the link to the page in the description, for meetings and events alike (#602, in events/cal.py, no model change); opt-out links lose the trailing slash that broke them (#995); every email is fluid up to 680px with a fixed table for Outlook (#605); the notice's events are a table with headings, and its text version no longer prints a literal tab and &nbsp; (#904); email render and invite tests (#555).


## Verified
- Full suite with `--parallel 16` after phase 4: 2544 tests, and only the 7 failures known on Windows (Slack, PDF and path-separator tests; see CLAUDE.md). The pages were checked in headless Chrome on a copy of the database, in light and dark mode, at desktop and phone widths.

## Follow-ups
- To close when this branch merges: #818, #971 (duplicate of #818), #744, #873, #978, #1033, #329, #582, #804, #398, #724, #426, #732, #994, #1006, #1007, #1034, #598, #1001, #1010, #602, #995, #605, #904, #555; and, decided 2026-12-16, #968 (fixed by `projection-by-kind.md`: the filter goes by the Movie kind, not the services) and #805 (settled by the overhaul's visibility levels and the `event_view_sensitive` permission for internal notes). Before closing #1033, confirm on production that the oldest events can be reached.
- #1046 (sending email over OAuth2) is the biggest risk to this work. If Microsoft turns off basic authentication, every meeting invite and notice fixed here stops sending. Decided 2026-12-16: a WPI Exchange SMTP relay, set through `EMAIL_URL`, after the deploy (`deploy.md`).
- Finished 2026-12-21, after a check of every open issue against the code found four on the list above only partly done: #602 (the subscribed feed's entries had no link in the description, only invites did), #873 (*Still a student* hid anyone with no class year, and the Associate list had no filter), #744 (search had no location filter) and #804 (Requested, Accepted and Confirmed lacked the crew chief and end columns). Still not built from #804: editing in the table, and *Needs a chief* covering accepted events too.
- Also fixed 2026-12-21, to close with the rest: #707 (the survey forgot the ratings picked when a question was missed), #1020 (the Hall of Shame lists the most reports missing first), #1011, #738 (Markdown check boxes), #721 (the crew hear of a declined event), #630 (the VP's list hears of each survey answer), #888 (Radio IDs and its files kept to active members or alumni), and from #980 and #754 the parts that were missing (a report says what its author was crew chief of; a quote names the requester, the worktag and who made it). #858 is answered with weekly lists, the maintainer's choice over an email per event: the VP's list gets the events waiting for billing review each Monday (`events.jobs.to_review`), and the Treasurer's digest gained *Ready to bill*; the server needs no new crontab line, since the one job runner runs both.
- Left open on 2026-12-21 by the maintainer: #957 (the ASTRO call list needs a 7-digit P25 ID per radio, which nothing stores; it waits for the Repeater Manager's ID scheme).
- Still open: #808 (a member's LNL contact events on their profile), left open with no plan to build it (maintainer, 2026-12-16). #968 and #805 are settled and close at the deploy (above).
- The design checker's findings (email grays, link blue and footer spacing; finance side-bar banners and Projection row stripes; Arial on the log-in-as button) were fixed in ed0863e.
- e90389b is large (the pager, Cancel, the event table and the consistency pass together). It can be split for review if a reviewer asks.
- Another agent works in this repository at the same time. Commit only files you changed, staged by name.
