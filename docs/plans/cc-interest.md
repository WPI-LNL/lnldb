# Crew chief interest

Asked 2026-12-21. Status: **Phases 1 to 4 built and merged into `claudes-plan` 2026-12-27. Phase 5 built and merged. Phase 6 built 2026-12-28. Done, reviewed by the maintainer 2026-12-28.**

## Goal

The VP hands out crew chief spots for a term, part of a term, or one late event by asking members who is interested, then choosing. Today that is a Qualtrics form made fresh each time, a Slack workflow for one-offs, and event slides typed by hand every week for the general body meeting. The form needs updating each time, and the slides always end up with a mistake.

This replaces the form, the workflow and the typing with **calls** on the site: the VP picks the events, writes a pitch for each, publishes a link, members answer, and the VP chooses. The slides come from the same cards, so nothing is typed twice.

The site sends no messages about calls. The VP does every announcement and every answer to members by hand, because who gets what is sensitive and personal.

## What exists

- **Open positions** (`events/interest.py`, `events/views/interest.py`, `site_tmpl/open_positions.html`): wanted crew rows on confirmed events, one at a time and always open, with a note. Exec and AVPs (`events.see_crew_interest`) see who asked, how often each has done the job, their week and their trainings, and give the row (`interest.assign`, `events.assign_positions`). It has a full-screen board for a GBM. It has no batch of events, no deadline and no questions about the person.
- **Groups** (`EventGroup`): crew rows on a group are copied onto each of its events and follow changes (`crew.copy_to_event`, `save_group_position`). A group row has a tier, a department and a free-text role, as an event's row does.
- **Visibility** (`events/visibility.py`): who can see an event. Events start as officers only.
- **Duplicate** records where an event was copied from (`BaseEvent.copied_from`), which is how last year's picture can be found later (C13).
- The `event-series.md` plan (parked) is about linking an event to its earlier years; it may give a better way to find last year's.

## How it works

**A call** has a title, an introduction, a closing date and a status:

1. **Draft:** only the VP sees it, while building it.
2. **Published:** members can read it and think about it, but not answer yet. This is when the link goes out early in the week.
3. **Open:** members answer.
4. **Closed:** no more answers; the VP chooses.

Several calls can be open at once, each with its own link: the term's call and a one-off with one event.

**An option** in a call is one event or one group (the Harrington setup for NSO: one crew chief per department for all its days). Each option's card has:

- the event's details from the event itself: name, dates, place, client, and a tag when it isn't confirmed yet;
- the services the VP picks to show (all, or the core ones when the list is long);
- a pitch per department, written by the VP: what is special about Sound on this event;
- a picture, uploaded by the VP;
- its **choices**: what members tick. They start as the departments the event or group books. The VP can rename, split, add or remove them, such as "Sound (FOH)" and "Sound (Monitors)". Each is tied to a department and an optional role;
- its questions: the standard ones asked about each event, and any of its own (C29).

**A member** opens a call and answers:

- for each option: tick any choices (ticking none means not interested). Ticking one opens that option's questions: the standard ones, fresh each call (the VP's four, less which services (C31): the favorite and which parts of it they're comfortable with, who they want to work with or not, anything else, edited in the admin), and any it adds (C29);
- any questions the call asks once.

They can change their answers until the call closes. An option added after they answered is marked *Added since you answered*.

**Choosing.** Exec and AVPs (C6) see, for each choice, who ticked it, with their standard answers, their text and how many choices they ticked across the call. Giving a choice to someone makes them crew chief of that department with that role: on the event, or on the group's crew, which copies to each of its days. Assigned crew and stagehands stay per day, on each event as now.

**Slides.** The cards, full screen, one per slide, from a published call: shown in a browser at the GBM, and exported as one picture per slide at 16:9 to paste into the master deck.

## Decisions

| # | Decision | Date |
|---|---|---|
| C1 | **Calls of options the VP picks**, events or groups, replacing the Qualtrics form and the Slack workflow. A one-off is a call with one option. | 2026-12-21 |
| C2 | **A group is one option**, with one crew chief per department for all its days, put on the group's crew. A chief for one day only is not catered for, since it is so rare. Assigned crew and stagehands stay per day. | 2026-12-21 |
| C3 | **Standard questions are edited in the admin**, seeded with the VP's four. Each option can add its own. | 2026-12-21 |
| C4 | **Choices per option**, starting from the departments it books, renamed, split, added or removed by the VP. Each is a department and an optional role, which fill the crew chief row when it is given. | 2026-12-21 |
| C5 | **Members tick any choices and write in one text box** which they would prefer. No ranking and no *anywhere* box. | 2026-12-21 |
| C6 | **Only exec and AVPs see the answers** (`events.see_crew_interest`), as with Open positions. | 2026-12-21 |
| C7 | **The VP picks the services each card shows** and writes a pitch per department. | 2026-12-21 |
| C8 | **Draft, published, open, closed.** Published lets members read the call before answering opens. | 2026-12-21 |
| C9 | **The site sends no messages about calls.** The VP announces calls and tells people by hand. | 2026-12-21 |
| C10 | **Several calls can be open at once**, each with its own link and closing date. | 2026-12-21 |
| C11 | **Fresh standard answers each call**, kept with the call, so answers from different terms can be compared. | 2026-12-21 |
| C12 | **An option can be added to an open call**, and members who already answered see *Added since you answered*. | 2026-12-21 |
| C13 | **A picture per option, uploaded by the VP.** Offering last year's picture (found through Duplicate's `copied_from`, or an event series) comes later, once there is a year of calls. | 2026-12-21 |
| C14 | **Slides export as pictures**, one PNG per card at 16:9, to paste into the master deck. No .pptx for now. | 2026-12-21 |
| C15 | **An event members can't see yet can be in a call.** Adding it warns whoever is making the call, and its option stays off members' view until they can see it (C19). A card for an event that isn't confirmed is tagged so, and giving a chief on one warns. | 2026-12-21 |
| C16 | **Open positions stays beside calls** for now (see Follow-ups). | 2026-12-21 |
| C17 | **All of exec makes calls**, through one new permission given to the Officer group, since the site has no officer-specific permissions. | 2026-12-21 |
| C18 | **Only those who may be a crew chief answer** (Active, Alumni or Officer, `crew.may_be_chief`). Anyone else who can see the call reads it. | 2026-12-21 |
| C19 | **An option whose event or group members can't see is left off their view** until they can, so a call never shows what the event's visibility hides. | 2026-12-21 |
| C20 | **Answers are kept for good**, as the Qualtrics answers are today. | 2026-12-21 |
| C21 | **Calls are under Events**, beside Open positions, with exec's list of calls there too. | 2026-12-21 |
| C22 | **Home shows an open call someone hasn't answered** to those who may answer, and the number of answers to whoever makes calls. Home isn't a message, so this keeps C9. Changed 2026-12-27, merging into claudes-plan: the count of answers is the *Crew chief calls open* section in the Vice President's block, beside *Crew wanted*; members keep the notice. | 2026-12-21 |
| C23 | **Defaults taken while the maintainer was away**, to change at review: questions are short text, long text or tick boxes (a list, or the departments); each has a *required* tick, and of the four only *which services* starts required; a call closes by itself at its closing time and exec can reopen it, while published to open is a button; pictures are private files; only a draft can be deleted. | 2026-12-21 |
| C24 | **The pitch is on each choice**, so a department split into FOH and Monitors has a pitch for each. Without a split, that is one pitch per department as planned. | 2026-12-21 |
| C25 | **Films are left out of calls.** They are Projection's, which schedules its own projectionists; calls are for Event Production's events (the maintainer's answer to question 9). | 2026-12-21 |
| C26 | **Members see published and open calls; a closed call leaves their list.** Each tick box sits beside its pitch, and a card with nothing to tick shows only its text box. Home shows a notice for each open call someone may answer and hasn't (C22); exec's count of answers is on the call's page for now, and on Home with Phase 3. | 2026-12-21 |
| C27 | **Making someone crew chief from a call tells nobody unless *Tell them now* is ticked**, which sends the usual crew notice (the workorder and invite, or Slack). Ticked off by default, since exec tells people (C9). Left unticked, the notice isn't sent later either. | 2026-12-21 |
| C28 | **The slides are drawn on the server with Pillow**, already a dependency, using its own font, so no library was added and they look the same everywhere. Black with LNL's yellow, the picture at the right. The *Slides* page shows the same pictures, so what is on screen at the meeting is what was downloaded. Members can open the slides once the call is published, for looking ahead. | 2026-12-21 |
| C29 | **The standard questions are asked about each event**, copied onto every card, and folded away until the member ticks something on that card (the maintainer, after Phase 4). Each standard question has *Ask about each event* in the admin; unticked, it is asked once in the call, as all four were before. A call made before this keeps its questions where they were. | 2026-12-25 |
| C30 | **The card's one text box is gone** (the maintainer), since the questions asked about each event take its place (C29); "which would you prefer" belongs in one of them. Replaces C5's text box. Migration 0101 drops its column and its answers. | 2026-12-25 |
| C31 | **No "which services" question on a card** (the maintainer): the card's own tick boxes already ask it. Migration 0115 switches the standard one off and deletes its unanswered copies on cards. It stays in the admin, switched off, and a departments question can still be asked once in a call. | 2026-12-27 |
| C32 | **Calls ask for crew chiefs, Open positions for everything else** (the maintainer). *Partly replaced 2026-12-28 by P1 in `crew-posting.md`: Crew wanted lists only posted rows, so a chief still missing after a call closes is posted like any other.* An event in a published or open call doesn't offer its missing crew chiefs on Open positions; it points to the call instead. Once the call closes, a chief still missing is offered there again, as a last-minute gap. Assigned crew stays Open positions' job. Settles the first two follow-ups. | 2026-12-27 |
| C33 | **One tab, *Crew wanted*,** in place of *Open positions* and *Crew chief calls* (the maintainer): the open and published calls at the top as cards, then what is wanted. Exec also sees drafts and recently closed calls there, with *New call* and *All calls* as the tab's actions. Calls keep their addresses. Replaces C21. | 2026-12-27 |
| C34 | **One *Crew wanted* section on Home** in the Vice President's block (the maintainer): each open call with its answers so far, then the open rows. Replaces the two sections of C22; members keep the notice. | 2026-12-27 |
| C35 | **The answers page shows what helps to choose,** as Open positions does: how often each person has chiefed that department, their valid trainings, and what else they are on that week (the maintainer). The Open positions board and the GBM slides stay separate. | 2026-12-27 The board was dropped on 2026-12-28, at the maintainer's word: the slides are what goes on the screen. |

## Phases

1. **Calls and options.** The models (call, option, choice, question, answers), the admin for the standard questions, seeded with the four, and the VP's pages to make a call: pick events and groups, write each card (services, pitches, picture, choices, extra questions, text box label), order them, and move it through its statuses. Migrations checked on SQLite, a copy and MariaDB.
2. **Answering.** The member's list of published and open calls, the call page with the cards, the form, changing answers until it closes, and *Added since you answered*.
3. **Choosing.** The VP's view of a call by choice, with each person's answers, and giving a choice to someone, on an event or a group, through the same rules as `interest.assign` and `crew.save_group_position`.
4. **Slides.** The full-screen deck of a call's cards and the PNG export, drawn on the server with Pillow (C28).
5. **Calls take the crew chief gaps** (C32, C35). `interest.openings` leaves out the missing chiefs of an event in a published or open call and says which call to answer instead, and the answers page shows each person's count of times as chief of that department, their trainings and their week, from the functions Open positions uses.
6. **One tab** (C33, C34). *Crew wanted* in `data/navigation.py` with the calls at the top of the page, exec's calls and actions there, and one Home section.

The slides (Phase 4, C28) were replaced by the GBM slide decks (`gbm-slides.md`), and the card's picture moved to the event or group (S12) on 2026-12-25.

## Follow-ups

- **Last year's picture** (C13).

## Progress

- 2026-12-21: plan written from a conversation with the maintainer, and its six questions answered (C17 to C22).
- 2026-12-21: **Phase 1 built** on the `cc-interest` branch. Models `CrewCall`, `CallOption`, `CallChoice` and `CallQuestion` (migration 0097), the four standard questions and the Officer group's `make_crew_calls` (0098, which takes the permission back when rolled back). `events/calls.py` holds the rules; exec's pages are under Events, *Crew chief calls*: the list, a call with its cards and warnings, adding events and groups, a card's choices, services, picture, text box and questions, and the moves. The standard questions are in the admin. Answer models wait for Phase 2, where they are used. Tests in `events/tests/test_calls.py`. Migrations checked forward and back on an empty SQLite, a copy of the developer's database and MariaDB 10.5. Pages checked in light and dark on desktop and phone on a copy; pictures deleted.
- 2026-12-21: **Phase 1 committed** (44b0f573). **Phase 2 built**: `CallAnswer`, `CallReply` and `OptionAnswer` (migration 0099); the list for members, the members' page (`calls/<id>/answer/`, also exec's *As members see it*), the answer form (`CallAnswerForm`), the Home notice, pictures for members who can see the card. Tests in `events/tests/test_calls.py` (`AnswerTests`), help in `docs/help/events/checkin.rst`. 0099 checked forward and back on SQLite, a copy and MariaDB; pages checked as an invented Active member, light and dark, desktop and phone, and pictures deleted.
- 2026-12-21: **Phase 2 committed** (d7dc3ff3). **Phase 3 built**: the *Answers* page (`calls/<id>/answers/`, `events.see_crew_interest`) by card and choice and by person, *Make crew chief* (`calls.give`) on an event or a group's crew with *Tell them now* (C27), and the count of answers on Home for exec and AVPs. Found while building: a card's event came back as the base event, which the crew notice can't use, so `calls.events_of` asks for the real one. Tests in `ChoosingTests`. Pages checked light and dark, desktop and phone; pictures deleted.
- 2026-12-21: **Phase 3 committed** (e8572f3c). **Phase 4 built**: `events/slides.py` draws each card as a 1920 by 1080 PNG; the *Slides* page (`calls/<id>/slides/`), each slide's picture (`calls/cards/<id>/slide.png`) and *Download for the deck* (`calls/<id>/slides.zip`, a zip of numbered PNGs). Tests in `SlideTests`. Slides and the page checked by eye on a copy, with invented pitches and a made-up picture; pictures deleted. Not checked: pasting the PNGs into the real master deck.
- 2026-12-25: **Phase 4 committed** (e352310e). The standard questions moved onto each card, folded until it is ticked (C29): `CallQuestion.per_event` (migration 0100, checked on SQLite, a copy and MariaDB), `calls.add` copies them, and the members' page folds them with a few lines of script. Tests updated.
- 2026-12-25: The card's text box removed (C30, migration 0101, checked on SQLite, a copy and MariaDB). 0100 was already applied on the developer's database, so it was left as it was and the removal is its own migration. Add events tags each event with its status and whether members can see it, and each group with how many of its events are confirmed. A card lists each department's services under its tick box and pitch, on the page and the slides, with departments that have nothing to tick above them; a card with nothing to tick asks nothing.
- 2026-12-27: Phases 5 and 6 planned with the maintainer (C32 to C35): calls take the crew chief gaps, and one *Crew wanted* tab and Home section.
- 2026-12-27: **Phase 5 built.** `interest.calls_for` finds the published or open call an event is in, itself or through its group; `interest.openings` gives such an event one *Crew chief* opening linked to the call in place of its missing chiefs and wanted chief rows, and asking for one redirects to the call. Exec can still give a chief row to someone who asked before, from Open positions. The answers page shows `calls.helps_to_choose`: times as chief of the choice's department, valid trainings and that week, from `interest.weeks_of`, `times_chief` and `valid_trainings`, which Open positions' `candidates` now shares. Found while building: the answers page's *By person* section asked for each ticked choice's department one person at a time; it is prefetched now. The page still asks more as cards are added, as before. Tests in `test_interest` and `ChoosingTests`.
- 2026-12-28: **Phase 6 built.** One *Crew wanted* tab at `/db/events/crew-wanted/` (the URL names `events:open-positions` and the rest unchanged; the old `/db/events/open-positions/` addresses are gone, with no redirect) with *Full screen*, *All calls* and *New call* in the tab row; the calls out now are at its top (`calls.current`), and *All calls* is the old list, renamed. Exec also sees drafts and closed calls whose events are still to come there, so a call they are still choosing from is one click away. Home's *Crew chief calls open* folds into *Crew wanted* as counts above its rows; `data` 0039 deletes its admin row (rolling back ties a new one to the VP, as 0036 did) and 0040 takes its key off the list. Found while testing: `NoLeadJobQueryTests` counted Django's content type cache filling on its first call, so it failed when run alone; it warms up first now. The maintainer dropped the full-screen board of open positions (C35 had kept it beside the slides): its page, styles and the `bars` block it emptied are gone, and the GBM slide decks are what goes on the screen at a meeting.
