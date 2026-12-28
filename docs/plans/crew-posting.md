# Posting what is wanted on Crew wanted

Status: **done.** Phases 1 to 3 built 2026-12-28. Reviewed by the maintainer 2026-12-28.

## What was asked

The maintainer (2026-12-28): *Everything else wanted* on the *Crew wanted* tab shows too much. It shouldn't be a copy of the event list's Needs a chief filter. Exec should decide what is posted there, be reminded of the events coming soon that aren't posted yet, and members and exec should be able to see Event Production and Projection apart.

## Where it stands now

- `interest.openings` lists every confirmed event someone can see, not over yet, whose kind needs crew, with two kinds of line:
  - a crew chief or assigned crew row with nobody in it, which exec made on the event's Crew tab by leaving the person empty;
  - a *Crew chief, <department>* line made up for every department an event is missing a chief for (`missing_chiefs`), whether or not anyone wants to ask for interest. *I'm interested* makes the row then (`missing_chief`, through `events:ask-to-chief`).
- An event in an open or published crew chief call links to the call in place of its chief lines (C32 in `cc-interest.md`).
- The page has no filters.
- So most of what it lists is there for a made-up chief line, not a row exec made.
- Home already shows the gaps to whoever finds chiefs: the VP's *Needs a chief in the next three weeks* and *Missing a chief this week* (Event Production), and the Head Projectionist's *Projectionists needed in the next three weeks* (films). The daily `events-with-no-lead` email lists the same, split the same way.
- Home's own *Crew wanted* section already lists only rows exec made (`openings(rows_only=True)`).

## Decisions

| # | Decision | Date |
|---|---|---|
| P1 | **Crew wanted lists only what exec posted:** a crew row with nobody in it. The made-up *Crew chief* lines go. An event missing a chief shows there only once someone posts it. Replaces C32's "a chief still missing is offered there again, as a last-minute gap": a gap after a call closes is posted like any other. Events in an open call still link to the call. | 2026-12-28 |
| P2 | **No box for "looking for interest".** A row with nobody in it already says so. | 2026-12-28 |
| P3 | **Posting a missing chief is one click,** a *Post* button beside each gap on the lists exec already reads: the VP's two Home sections, the Head Projectionist's, and the event list's Needs a chief filter. It makes the empty chief row for that department, as *I'm interested* does now. The Crew tab stays the way to post assigned crew or a role. | 2026-12-28 |
| P4 | **The reminder is a mark on those lists,** not a new email or setting: each gap says *Not posted* with its Post button, or *Posted* with how many asked. | 2026-12-28 |
| P6 | **Anyone who may change an event's crew can post a position from the event** (the maintainer: a crew chief looking for named crew, such as camera ops). A *Post a position* button on the Crew tab asks for the department, the role in words (*Camera op*), the call time and how many, and makes that many rows with nobody in them. That is officers and the event's own crew chiefs (`events.assign_positions` on the event), as for *Edit crew*, which still works for the same thing. | 2026-12-28 |
| P7 | **Stagehands can be posted, but never have to be** (the maintainer). Signing up as a stagehand stays open on every event as now (`crew.can_sign_up`), posted or not. Posting only puts the event on Crew wanted, under its own heading, *Stagehands wanted*, which says anyone can sign up on any event and these asked for more. The same people as P6 post it from the Crew tab, with how many if they like (the number is optional), and can take it down. It comes off Crew wanted when the event is over, or, with a number, once that many have signed up. | 2026-12-28 |
| P5 | **Crew wanted gets the partition switch** (All, Event Production, Projection), the one the event list and the calendar use (`partials/_projection_filter.html`, `?projection=`). The posting lists are already split: Home by who finds the chiefs, and the event list has the switch. | 2026-12-28 |

## How

- **P1:** `openings` keeps only the rows with nobody in them, and the call link for an event in a call that still has a chief gap or a wanted chief row. `events:ask-to-chief`, `interest.wants_chief` and the event-only path of `views.interest.ask` go, with their tests. `missing_chiefs` and `missing_chief` stay, for P3. `rows_only` may then be the only way `openings` works; fold it in if so.
- **P3:** a POST view, `events:post-chief` (event and department), that calls `interest.missing_chief` and goes back where it came from. Who may: `events.assign_positions` on the event, the permission that gives a wanted row to someone. Refused for an event that isn't confirmed, is over, or is in an open call (that event's gaps are the call's). It saves the event in the revision with a comment starting "Edited", as other crew pages do.
- **P4:** `crew.chief_gaps` gives words today; the lists need each gap's department and whether a wanted chief row covers it. A small function in `interest.py` beside `missing_chiefs` gives both for a list of events, from what the lists already prefetch (`crew.CHIEFS_AND_SERVICES`), so a list asks no more with more rows (`assertQueriesHold`).
- **P5:** `openings` takes the switch's value and filters with `HAS_PROJECTION`, as the event list does.
- **P6:** a small form, `events:post-position`, behind the same check as `views.crew.positions`. It makes the rows through `Position` as Edit crew does, with the role and call time, saves the event in the revision ("Edited the crew") and goes back to the Crew tab. The Crew tab lists posted rows as *Wanted*, with how many asked, which `partials/_crew_rows.html` may already do for a row with nobody in it.
- **P7:** `BaseEvent.wants_stagehands` (posted or not) and `BaseEvent.stagehands_wanted` (how many, empty for any number), with a migration (no data to move). The Crew tab says *Not posted*, *Wanted, 1 signed up* or *3 wanted, 1 signed up*, with a button to post or change it. Duplicate copies it only when it copies the crew as wanted rows (`copying.py`). The edit goes in the event's history ("Edited the crew").
- The daily email keeps its words but says *(not posted)* beside a gap nobody posted. It has no button.

## Phases

1. **Crew wanted shows only what is posted, with the switch** (P1, P2, P5). Mostly deleting. The help page for Crew wanted and `docs/reference/events.rst` say how posting works now; `cc-interest.md` notes that P1 replaces part of C32.
2. **Post buttons and marks** (P3, P4) on the three Home sections, the Needs a chief list and the daily email.
3. **Posting from the event** (P6, P7): *Post a position* and *Post for stagehands* on the Crew tab.

Phase 1 alone leaves exec posting chiefs from the Crew tab until Phase 2, so the two should ship together, or Phase 2 soon after.

## Open questions

- Should the Needs a chief event list show the marks as a column, or only the Home sections? A column is the plan for now.
- Should posting a gap also be offered on the event's own Crew tab, beside "chief needed"? Not planned.

## Progress

- 2026-12-28: Planned with the maintainer.
- 2026-12-28: **Phase 1 built.** `interest.openings(user, projection)` lists only events with a crew row nobody is in, and reads only what that needs (the rows, who asked, the booked services for the line under the name). A posted chief row of an event in an open call still links to the call; an unposted gap in a call isn't listed, since the calls are at the top of the page anyway. Gone: the made-up chief lines, `events:ask-to-chief`, `interest.wants_chief`, `Opening.department` and `openings`' `rows_only`. `missing_chiefs`, `missing_chief` and `department_from` stay for Phase 2's Post button. Crew wanted has the partition switch, remembered in the same cookie as the event list, and Home's *Crew wanted* asks for Event Production's side. Until Phase 2, posting is leaving the person empty on Edit crew, which the help page says.
- 2026-12-28: **Phase 2 built.** `interest.mark_postings(user, events)` gives each event a `Posting`: the departments still to post (`missing_chiefs`), the chief rows posted and how many asked, the call it is in, and whether the person may post (`events.assign_positions` on the event). `partials/_chief_posting.html` draws it, only for those who may post, on Home's *Needs a chief in the next three weeks*, *Missing a chief this week* and *Projectionists needed*, and in a *Crew wanted* column on the Needs a chief list (`lists.POSTED`). *Post* is `events:post-chief`, which checks `interest.may_post` (confirmed, not over, needs crew, in no open call, the department still without a chief row), makes the row in the event's history, and goes back through `own_page`. The daily email adds *not posted on Crew wanted*. The list asks no more with more rows (tested). An event in a call shows the call and no Post button, since the call takes its chief gaps. Found while building: an event with several departments missing gets a button each; a *Post all* could come later if that is too busy.
- 2026-12-28: **Phase 3 built.** *Post a position* on the Crew tab (`events:post-position`, `forms.PostPositionForm`): crew chief or crew, department, role, call time and how many (1 to 10), made as that many rows with nobody in them, for officers and the event's own crew chiefs, only on a confirmed event still to come and of a kind that needs crew. *Post for stagehands* (`events:post-stagehands`, `forms.PostStagehandsForm`) sets `BaseEvent.wants_stagehands` and the optional `stagehands_wanted` (events 0121, checked on SQLite and MariaDB), refused for a closed event or a kind that takes no sign-ups. Crew wanted lists those under *Stagehands wanted* (`interest.stagehands_wanted`), with the partition switch, until the event is over or the number has signed up. Duplicate copies the post only when it copies the crew. Found while testing: a form with every box unticked sends nothing but its token, so both views bind the form on any POST rather than on a non-empty one.
- 2026-12-28: **Review after the merge.** A deactivated sign-up no longer counts toward the stagehands wanted; an event whose kind takes no sign-ups leaves *Stagehands wanted*; *Post* and *Not posted* show only on a confirmed event still to come (`interest._postable`, shared with `may_post`), and *Post a position* only before the event is over; Crew wanted says nothing is posted only when no stagehands are wanted either. Tests in `test_interest.py`. Not done: a test of a group's card in a call beside the event's own (`calls_for`), and the Needs a chief query test as a chief rather than an officer.
- 2026-12-28: **The maintainer's answer:** posting for stagehands needs a confirmed event too; one posted already can still be taken down.
- 2026-12-28: **The maintainer's wording and the chief's view.** A crew chief who posts a position sees who is interested in their own event's rows and picks from them (`interest.sees_interest`: `events.see_crew_interest`, or `events.assign_positions` on the event), on Crew wanted and on the page to choose; never for another event. One word for it, *interested*: *You're interested*, *Send*, *Not interested anymore*, *1 interested before the call (Lighting)*, *Nobody yet.*, *Posted · 0 interested*. Crew wanted's rows sit under *Crew positions* with a count, always shown, with *Nothing posted* (for a side) under it when there are none, whether or not stagehands are wanted. The call link says *Answer the call* or *Opens soon:* and the title; a call closed by hand says *Not set*; the note is *Note, if you like*; stagehands say *These events want more.* The stagehands post says *Edit stagehands post*, saves with *Post* or *Save changes*, and *Taken off Crew wanted.* when unposted. *Post a position* offers *Crew chief* or *Crew*, and a gap's button says *Post Sound CC*. *Posted* links to Crew wanted only for someone who can open it. Tests in `test_interest.py`.
