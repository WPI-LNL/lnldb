# GBM slides

Asked 2026-12-25. Status: **done.** Phases 1 and 2 built 2026-12-25 on `cc-interest`. Reviewed by the maintainer 2026-12-28.

## Goal

Every week, the VP makes slides for the general body meeting (GBM) showing the events coming up and who is crew chief, or that one is wanted. Today they are typed by hand into PowerPoint, and they are often wrong, either through a typing mistake or because an event changed between making the slides and the meeting.

This makes the slides a **deck** on the site. The VP picks what goes in it and in what order, and adds a line of their own to any slide. Everything else on a slide is read from the event each time it is drawn, so it can't be mistyped. Because the deck is still downloaded and pasted into PowerPoint, the site also says which slides have changed since they were downloaded.

## What exists

- **Crew chief calls** (`cc-interest.md`) draw one slide per card of a call (`events/slides.py`, Pillow, 1920 by 1080, a zip of PNGs) with the card's pitches, services and picture. Those slides belong to one call, have no crew on them, and can't be reordered apart from the call's cards.
- **Crew rows** (`Position`): one per department, a crew chief or assigned crew, empty when wanted. Group rows are copied onto each event.
- **Term meetings** (`term-meetings.md`) know each term's GBM day and time.
- `User.nickname`, shown in a person's name when it is set.

## How it works

Under Events, **Slides** lists the decks, newest first. Exec makes them, and members see the shared ones.

A deck has a title (such as "GBM Jan 28"), a list of slides in order, and is a draft until exec shares it. To make one, exec adds events and groups from a list of everything still to come, with a name search, as on a call's Add events page. There is no fixed window, since how far ahead the slides look depends on the term. Slides start in date order, and up and down buttons move them.

Each slide shows, drawn fresh every time:

- the event or group, when, where, the client, and *Not confirmed yet* when it isn't
- each department it books, with its services, and that department's crew chief, or **Crew chief wanted**
- for each department still wanting a chief, the pitch from the event's newest card in a published crew chief call, if it has one
- the event's picture (or the group's), if it has one
- if *List its parts* is ticked on the slide: each part of the event shown on the calendar (a rehearsal, a second night) with its day, time and room if different, or for a group, each of its events
- the VP's own line, if any, such as "Load-in at 4 PM"

Assigned crew is left off for now. The footer saying where to answer is removed.

The deck page shows the slides one under another, full screen for the meeting, and downloads them as a zip of PNGs numbered in order, ready to paste into PowerPoint.

**Keeping it right.** Each download notes what every slide said. The deck page then tags each slide that has changed since (a new time, a new chief, a moved room), and **Download changed slides only** gets just those. An event that is canceled, declined, hidden from members or already over is warned about on the deck page, and its slide says **Canceled** across it rather than quietly vanishing, so exec takes it out on purpose. Members see "Updated" with the date the deck last changed.

## Decisions

| # | Decision | Date |
|---|---|---|
| S1 | **Slides are their own decks, apart from crew chief calls**, since the slides are made every week and a call runs for a term. A call's Slides button becomes **Make slides**, which starts a deck with the call's events; the call's own slides are removed. | 2026-12-25 |
| S2 | **A deck is saved**, so it can be reordered and its link sent to members before the GBM. Only which events, their order and the VP's line on each are saved; the rest is drawn from the event every time. | 2026-12-25 |
| S3 | **Exec makes decks, and members see shared ones** from the list or a link. A draft is exec's only. | 2026-12-25 |
| S4 | **Any event or group still to come can be added**, with no fixed window. Date order to start, then up and down buttons. | 2026-12-25 |
| S5 | **Each slide can have a line of the VP's own.** The "Answer at lnl.wpi.edu" footer goes. | 2026-12-25 |
| S6 | **Crew chiefs only**, one per department, or *Crew chief wanted*. Assigned crew is left for later. | 2026-12-25 |
| S7 | **A chief is shown by first and last name, never a nickname.** Changed 2026-12-25 from nickname or first name with a last initial: a nickname means nothing to someone who doesn't know the person. | 2026-12-25 |
| S8 | **A slide takes its pitches from the event's newest card in any call that was published** (published, open or closed), so they don't vanish when the call closes and two calls never conflict. A pitch shows only for a department still wanting a chief; once one is chosen, their name replaces it. An event never in a call, such as a late one-off handed out over Slack, has no pitches; the VP's own line covers it, or a one-event call gives it a card (C1). | 2026-12-25 |
| S9 | **The site says which slides changed since they were downloaded**, and can download only those, since the deck is pasted into PowerPoint. No "as of" date on the slides themselves. | 2026-12-25 |
| S10 | **A canceled, declined, hidden or past event is warned about and marked Canceled on its slide**, never dropped by itself. | 2026-12-25 |
| S11 | **Old decks stay in the list.** Exec can delete any deck, after a confirmation. | 2026-12-25 |
| S12 | **The picture lives on the event, or on the group**, not on a call's card, so an event that was never in a call can have one and it stays after a call closes. The card's edit page still offers it, and changes the event's. Existing card pictures move to their event or group in a data migration, then the card's field goes. This also helps the follow-up of starting from last year's picture (cc-interest C13). | 2026-12-25 |
| S13 | **Decks have a permission of their own**, `events.make_slide_decks`, given to the Officer group by a migration, so slides and calls can be handed out apart. | 2026-12-25 |
| S14 | **A new deck's title starts as the next GBM date** from the term's meetings, such as "GBM Jan 28", editable; blank when the term has no GBM set. | 2026-12-25 |
| S15 | **A slide lists every department the event books, plus any with a crew chief row but nothing booked**, so no chief is left off. | 2026-12-25 |
| S16 | **A slide can list the event's parts**, with *List its parts* on that slide, off to start and offered only when there is something to list. Only parts shown on the calendar (`display_on_cal`), one line each: name, day, time, and room when it isn't the event's. A group's slide lists its events instead, without their parts. | 2026-12-25 |
| S17 | **A crew chief call's card always lists the same**, the event's calendar parts or the group's events, since knowing the rehearsal times matters to anyone saying they'd chief it. | 2026-12-25 |
| S18 | **Overrides everywhere, but never silently stale** (the maintainer wants flexibility for edge cases). On each slide exec can replace the title, the when line, the where line and any department's chief line (such as "Sam and Alex"), give a slide its own picture, and hide the picture, the pitches, the services or any department. An override stays until cleared; the deck page tags a slide whose override hides a change, such as a replaced when line on an event whose time has since moved (Phase 2). | 2026-12-25 |
| S19 | **A deck can hold a group or single events from it**, such as one night a week before the main show; the deck page warns when a group and one of its events are both in. | 2026-12-25 |
| S20 | **Old decks stay live, not frozen**: they show today's chiefs and Canceled marks. The record of what was shown is the PowerPoint they were pasted into. | 2026-12-25 |
| S21 | **Everything is made to fit.** A slide too full at its normal sizes is drawn with smaller type, step by step, down to a floor that still reads across a room; only past that does it stop at the bottom, and the deck page tags it *Doesn't fit*, so exec trims it (hides something or unticks parts). | 2026-12-25 |
| S22 | **The event's picture is set on its edit page as well as on a call's card, and Duplicate copies it**, which is how last year's picture reaches this year's event. | 2026-12-25 |
| S23 | **Smaller defaults.** A split department (two chief rows, such as Sound FOH and Monitors) shows one line per row with its role; its pitch hides only once every row has a chief. *Crew chief wanted* follows the site's rule for missing chiefs; a department that needs none shows only its services. Events members can't see show to exec with a warning and are left off members' view. Films can't be added. A slide added later goes in by date among the others; the rest keep exec's order. *Changed since downloaded* is per deck, the latest download counting. The VP's line wraps to two lines at most. A deleted event's slide goes with it, and the deck page says so. | 2026-12-25 |

## Phases

1. **Decks.** The picture moved to the event and the group (S12: schema, then rows, then the card's field dropped, each its own migration). The deck and slide models and the permission (S13), the list, making a deck, adding events and groups, ordering, the VP's line, sharing, deleting. Slides drawn with the crew chief per department, the call's pitches and picture when it has a card, and no footer. Full screen and the zip. The parts on slides (S16) and on call cards (S17), the overrides (S18), groups or single events (S19), fitting by smaller type (S21), the picture on the event's edit page and copied by Duplicate (S22), and S23's defaults. *Make slides* on a call; the call's own slides removed.
2. **Keeping it right.** Note each slide at download, tag overrides that hide a change (S18), tag *Doesn't fit* (S21), tag changed slides, *Download changed slides only*, the warnings and the Canceled mark, and members' *Updated* date.

## Follow-ups

- Assigned crew on the slides (S6).
- The cc-interest follow-ups still apply (last year's picture, choosing aids).

## Progress

- 2026-12-25: Plan written from the maintainer's answers, then the open questions answered (S8, S11 to S15), the parts of an event on slides and call cards (S16, S17), and the edge cases (S18 to S23).
- 2026-12-25: **Phase 1 built.** The picture moved to `Event2019.picture` and `EventGroup.picture` (migration 0102 adds them with `SlideDeck` and `DeckSlide`, 0103 moves the cards' pictures and gives Officer `make_slide_decks`, 0104 drops the card's field; checked forward and back on SQLite, a copy and MariaDB 10.5). The rules are `events/decks.py`, the pages `events/views/decks.py` under Events, *Slides*, and the drawing `events/slides.py`, which now draws a deck's slide and shrinks the type to 70% before it stops at the bottom. The call's own slides are gone; its page has *Make slides*. The picture is set on its own page, from the event's *More* menu and the group's page, rather than inside the event's edit form (S22), which keeps that form's field rules untouched. A deleted event's slide is kept with neither event nor group, so the deck page can say so. Tests in `events/tests/test_decks.py`. Pages checked in light and dark on desktop and phone on a copy; pictures deleted. Left for Phase 2: the download notes, *Changed since downloaded*, overrides hiding a change, *Doesn't fit*.
- 2026-12-25: **Phase 1 committed** (fa4de37c). **Phase 2 built.** Migration 0105 (checked on SQLite, a copy and MariaDB) adds `DeckSlide.downloaded`, `DeckSlide.override_basis` and `SlideDeck.downloaded_on`. A download notes a fingerprint of each slide it holds; the deck page tags *Changed since the download* and *New since the download* on slides members see, and *Download changed slides only* keeps each slide's number in the deck. Writing an override notes what the event said under it; the deck page says when that has changed, with *Keep my overrides as they are* to accept it. *Doesn't fit* is checked by laying the slide out once at the smallest type, about 6 ms a slide. Slides now give each department one yellow heading with its services (without the department's name) and then each chief with their role, and name chiefs by first and last name (S7 changed). Members' *Updated* date was already in Phase 1. Tests in `events/tests/test_decks.py`. The deck page checked in light and dark on desktop and phone on a copy; pictures deleted.
