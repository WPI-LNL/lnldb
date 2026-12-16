# Calendars: one calendar everywhere, with what it shows chosen in its header

Branch: `events-ui`. Mode: Operate. Brief agreed 2026-12-16. Status: **Phases 1 to 4 committed (d3d9a614, 59411038, 27be15cb, b890f4b1); Phase 5, one Show control, built 2026-12-16, waiting for review.**

## What was asked
More control on the Calendar page (`/db/events/calendar/`), and the same on every calendar in LNLDB:
- show and hide each kind of thing (events, meetings, office hours and the rest) with one consistent control;
- the same control and code on every calendar, easy to reuse on a new one;
- see which entries go together, and tell an event's parts (occurrences) from events and from meetings.

## What is there now
- **Four calendars, three ways of choosing.** The Calendar page has two tick boxes (*Undecided and hidden events*, *Office hours*) in the header's actions, where only actions belong. The event list's Calendar view has the Partition switch and nothing else. The public `/list/` calendar has no choice at all. An event's Schedule tab is a fourth calendar with its own script.
- **One script, copied into the page.** `partials/_calendar.html` writes the FullCalendar setup inline; `static/js/event-schedule.js` has a second setup with other button words (*today*, *month*, *week* against *Its days*, *Week*, *Month*).
- **Kinds look alike.** Meetings, office hours and events LNL isn't doing are all solid action blue (`cal-status-other`). WPI's terms and breaks and the calendar notes are all blue outlines, and a break draws a loud line across every week it covers.
- **Parts look like events.** A part ("LOAD IN for VOX Mean Girls C27") is the same solid status colour as its event, and the event itself draws as a bar across all its days above it. Only the name says they belong together.
- The feeds (`events/cal.py`) say nothing about what an entry is: the page can only guess from the CSS class.

## Decisions (user, 2026-12-16)
- **An event with parts is a band, its parts are blocks.** The event itself becomes a band across the days it runs (in the all-day row on Week, so it no longer covers the hours), and each part is a block in a light tint of its event's status colour, named *Load in · VOX Mean Girls C27*. Hovering or focusing any of them marks all of them.
- **The Show filter is a row of chips that are also the key.** One toggle chip per kind, in the page header's filter bar, each drawn the way that kind looks on the calendar, so the filter explains the calendar. The status colours stay in the key under the calendar, because they are only about events.
- **Events in the same group go together too.** Hovering an event in an `EventGroup` marks every event of the group and their parts, and the tooltip names the group.
- **Each calendar offers every kind its reader may see.** The event list's calendar also offers meetings and office hours, both off at first. The public calendar keeps to what is public now (events, academic dates, public notes), so nothing new becomes public.

## Decisions (user, 2026-12-16, after Phase 2)
- **One members' calendar.** The event list's Calendar view and the Calendar page were two calendars of nearly the same events in the same look. The Calendar page is now the only one: its filter bar has an *Events* box, the members' calendar or any event list the reader may open, and an event list's List/Calendar switch stays and opens the Calendar page with that list chosen. Old addresses redirect. The public calendar stays apart, for its own readers.
- **Calendar notes are academic dates.** Every note so far is a WPI day (*Monday schedule*, *Wellness Day (no classes)*, *Reading / Makeup Day*), typed because the terms don't hold them. On calendars notes and WPI's terms and breaks are one kind, *Academic dates*, with one chip and one look. In the database they stay apart: terms are worked out from the Term table, notes are typed, with an audience.

## Decisions (user, 2026-12-16, after Phase 4)
- **No List/Calendar switch.** The list and the calendar are separate and aren't switched between; the Calendar tab is the one place to find the calendar. The switch goes from the event list's views row (and the machinery behind it from `data/navigation.py`), and the calendar's *List* button with it. `?view=calendar` from old links still opens the Calendar page with the list.
- **One Show control.** The Events box (which events) moves under Show, as a menu, and the settings are consolidated there. Event parts are called *Occurrences* and sit in the Events menu.

## Claude's calls (change any at review)
- **Five kinds, one look each, with an icon and a word** (the Never Colour Alone rule; six until notes joined academic dates). Solid means an event, so the eye finds LNL's work first; everything else is quieter:

  | Kind | Chip | On the calendar |
  |---|---|---|
  | Events | *Events* | Solid, in its status colour, no icon (the unmarked default). Called off stays hollow, dashed and struck through. |
  | Event parts | *Event parts* | A light tint of its event's status colour, a 1px edge in that colour, words in the body colour: the part's name, then its event's. |
  | Meetings | *Meetings* | No fill, a grey edge, the people icon, named by type (*Exec meeting*). |
  | Office hours | *Office hours* | No box: the door icon, the time and the officer, in quiet words. |
  | Academic dates | *Academic dates* | No box: the mortarboard icon and quiet words (*B-Term ends*, *Winter break*, *Reading / Makeup Day*), so a break no longer draws a line across every week. A note an officer can change still opens its edit page when clicked. |

  *Undecided and hidden* is one more chip, after the five, for those who may see such events (`events.approve_event`). It is not a kind: it adds events, drawn as events.
- **What each calendar offers, and what is on at first:**

  | Calendar | Offers | On at first |
  |---|---|---|
  | Calendar page, members' calendar | all five, and *Undecided and hidden* for exec | all but Office hours and Undecided |
  | Calendar page, one event list chosen | all five | Events, Event parts, Academic dates |
  | Public `/list/` | Events, Event parts, Academic dates | all three |

  The public page already lists each event's parts in its table, and the public `.ics` feed carries them, so showing them on its calendar makes nothing new public. Meetings are in the public `.ics` feed too, but the user chose to keep the public calendar to what it shows now, so they stay off it (a follow-up question).
- **The choice lives in the address** (`?show=event,part,meeting`), as the date and view do now, so a reload, the back button and a shared link keep it. The old `?hours=1` and `?undecided=1` still open the Calendar page as before. Not remembered between visits.
- **The Partition switch comes to the Calendar page** beside Show, as on the event list's calendar: it narrows events and their parts and leaves meetings and the rest alone. Same switch, same cookie.
- **The Events box reloads the page; the chips don't** (Phase 3). A list changes which chips there are (*Undecided and hidden* is only for the members' calendar, where the list doesn't decide), so the page is drawn again with `?status=`, keeping the date, view, kinds and side. With a list chosen, the toolbar's *List* button goes back to that list.
- **The Calendar page takes the chosen list's permission** (Phase 3), as the event list's calendar did, or `events.view_events` for the members' calendar. A list someone can't open leaves the members' calendar rather than refusing the page.
- **Home's *Calendar* link opens the members' calendar** (Phase 3), not the Upcoming list on the calendar: *Happening in the next days* is about what is on, not about one list.
- **The server sends only what is shown.** The feed takes `show=` and leaves out the kinds that are off, because office hours alone are several a day. Changing a chip fetches again in place, as the tick boxes do now.
- **Marking what goes together is an outline, not dimming the rest.** Dimming would take everything else under the contrast rule for as long as the pointer rests. The marked entries get the focus ring's outline. The tooltip's first line says *Part of VOX Mean Girls C27 (3 parts)* or *In Spring Weekend*. A group's line has no count (Phase 1): counting its events would count ones the reader may not see. The group's name is left off the public calendar, since groups are named for the club.
- **The Schedule tab shares the setup but keeps its own blocks.** It takes the shared button words, clock and toolbar, and keeps its accent-tint parts: every block there is a part of the one event, whose status is already in the page header, so a status tint would only repeat it. It has no Show filter, because it holds one kind.
- **Button words in sentence case everywhere:** *Today*, *Week*, *Month*, *Year*, *List*, *Subscribe*, and the views from the shortest to the longest on every calendar (*Its days*, *Week*, *Month* on the Schedule tab), where the feed calendars had *year*, *month*, *week*.
- **Each kind is a tick box in a chip** (Phase 2): a real tick box, as the Calendar page had, says plainly whether a kind shows; the chip is the size and grey of the buttons beside it, so the Show filter and the Partition switch read as one bar. Phase 4 adds each kind's sample to its chip.

## How the pieces fit (what a new calendar uses)
- **Python:** every model or record that goes on a calendar has `cal_kind` beside its other `cal_*` methods. Each entry in `events/cal.py`'s JSON carries `kind` and, for an event or a part, `together` (`group-<pk>` for an event in a group, else `event-<pk>`), `groupName` (signed in only), a part's `partName` and `eventName`, and an event's `parts` (how many it shows on calendars). The kinds and their words are one list, `cal.KINDS`, and each calendar's offer is `cal.CALENDARS`; `cal.offered(user, which)` gives a calendar's chips with what is on, and `cal.shown(request, which)` what its feed sends. A view passes its chips to the template and nothing else.
- **Template:** `partials/_calendar_show.html` draws the Show filter as one `lnl-filter` inside the page's `lnl-filters` bar; `partials/_calendar.html` keeps the calendar's place in the page and its key.
- **JavaScript:** `static/js/lnl-calendar.js` replaces the inline script: the shared options (`lnlCalendar.options`), the feed calendar (built from `data-lnl-calendar` attributes on the box), the Show chips, keeping its place in the address, the kind's icon and words in each entry, the tooltip and the marking of what goes together. `event-schedule.js` builds on `lnlCalendar.options`.
- **CSS:** one `cal-kind-*` class per kind, and tint tokens for parts (`--lnl-cal-*-bg`), in `lnl-theme.css` only.
- **Tests:** `data/tests/test_front_end.py` fails on `new FullCalendar.Calendar` anywhere but `lnl-calendar.js` and `event-schedule.js`, and on a calendar page without the Show filter. `events/tests/test_calendar.py` checks every entry has a kind, `show=` leaves kinds out, parts and grouped events share their `together`, and the public feed never gives meetings, office hours or undecided events.

## Phases

### Phase 1: the feeds say what each entry is (built)
- `kind` on every entry of the three JSON views; `together` and the tooltip names for events and parts.
- `show=` on all three views, with each view's defaults; the event list's view gains meetings (with `meetings.list_mtgs`) and office hours; the public view gains its events' shown parts and nothing else. `?hours=1` and `?undecided=1` keep working.
- `cal.offered(user, which)` and the list of kinds.
- Tests for all of the above. The pages look the same at the end of this phase, except that the public calendar shows its events' parts.

### Phase 2: one calendar piece, and the Show filter on every calendar (built, 59411038)
- `static/js/lnl-calendar.js` from the inline script; the three calendar pages and the Schedule tab use it.
- `partials/_calendar_show.html`; the Calendar page's tick boxes move out of the header's actions into the filter bar, with the Partition switch; the event list's calendar and the public page get the same Show filter. (built)
- Sentence-case button words.
- The front-end test that a calendar is only built through the shared piece.
- `docs/develop/front-end.rst`: "Calendars", how to put one on a page.

### Phase 3: one members' calendar (built)
- The Calendar page's *Events* box: the members' calendar or any event list the reader may open (`?status=`); its feed is the one feed for both, and the event list's own calendar feed and page go.
- The event list's Calendar switch redirects to the Calendar page with its list, keeping the date, view, kinds and side; `?from=` becomes where it opens. Home's link opens the members' calendar.
- Calendar notes count as academic dates: four kinds' chips plus Events.
- Tests moved from the old feed; the help page, the events reference page and `front-end.rst`.

### Phase 4: one look per kind, and what goes together (built)
- The `cal-kind-*` look for each kind with its icon and words, the part tint tokens in light and dark, events with parts as bands, academic dates and office hours without a box.
- Meetings titled by type on the site's calendars (*Exec meeting*; the `.ics` names stay). Moved here from Phase 1, since it only reads right beside the meeting icon. A type whose name already says *meeting* keeps its name.
- Marking an event, its parts and its group on hover and focus; the tooltip's first line.
- The chips drawn as their kind's sample; the key under the calendar keeps the statuses.
- `DESIGN.md` (a calendar component, and the Schedule tab's line), `docs/reference/events.rst` (calendars), `docs/help/` where it describes the Calendar page.
- Every calendar checked in light and dark, at desktop and phone width (the phone's list view keeps the icons and the *part · event* names).
- Found in Phase 2, there before it: on a phone the list view fills each row with its status colour and keeps the dark words, which fails the contrast rule, and the toolbar is crowded (the title wraps between the buttons). Both are the look, so they go here.

### Phase 5: one Show control (built)
- The views row's List/Calendar switch and the calendar's *List* button go; `Tab.modes`, the switch in `_views_row` and its shell keys with them.
- Show is the only control: Events a split chip whose menu holds *Which events*, *Occurrences*, *Undecided and hidden* and the partition switch (Claude's call: the side narrows events, so it went in with them), the other kinds a chip each. The chip says what the menu narrows the events to.

## Follow-ups
- **The public calendar's names are escaped twice.** `PublicFacingCalJsonView` sends titles through `conditional_escape`, and FullCalendar draws a title as text, so a public event named *Rock & Roll* shows as *Rock &amp; Roll* on `/list/` (there before this plan; the members' feed sends plain text). The fix is to send plain text, but the escaping may be there for another reader of `/list/json/public/` (the club's website?) that writes it as HTML, so it waits for the maintainer.

## Not in this plan
- Remembering the Show choice between visits.
- Meetings on the public calendar (see Claude's calls).
- Choosing meeting types one by one (*Exec*, *General*, *BRC*); the chip is all meetings. Easy to add later as a menu on the chip if wanted.
- The personal `.ics` feeds: they already split by kind (calls, members, exec, hours).

## Progress
- 2026-12-16: plan written, the four decisions above made by the user.
- 2026-12-16: **Phase 1 built.** `cal_kind` on `BaseEvent`, `EventOccurrence`, `CalendarNote`, `Meeting` and the `Entry` records (office hours `hours`, terms and breaks `academic`). `cal.KINDS`, `cal.CALENDARS`, `cal.offered` and `cal.shown`; all three JSON views take `?show=`, and the old `?hours=1` and `?undecided=1` still work when `show` is absent. *Undecided and hidden* is offered only to `events.approve_event`, which also fixes the Calendar page going blank for anyone else who opened `?undecided=1`. The event list's calendar can now send meetings (with `meetings.list_mtgs`) and office hours; the public one now sends its events' parts and never meetings, office hours or undecided events, whatever is asked. Each entry has `kind`; events and parts have `together`, parts `partName` and `eventName`, events `parts`, and signed-in feeds `groupName`. Five tests in `events/tests/test_calendar.py`; `events`, `meetings` and `data` pass (831 tests). Meeting titles moved to the look phase. Nothing on the pages reads the new fields yet.
- 2026-12-16: **Phase 2 built.** `static/js/lnl-calendar.js` holds `lnlCalendar.options` (the week from Monday, the button words, the site's clock) and the feed calendar, built from each `data-lnl-calendar` box; the inline script in `partials/_calendar.html` is gone, and the partial now loads the scripts and draws the box and the key, so a page includes it where the calendar goes. `partials/_calendar_show.html` is the Show filter, from `cal.chips(request, which)`, which ticks what the page's address asks the same way the feed reads it. The Calendar page, the event list's calendar and the public page have it in the filter bar under the header; the Calendar page's tick boxes and its `<noscript>` Show button are gone (the calendar needs JavaScript anyway), and it has the Partition switch, remembered in the same cookie, which its feed now honours for events and parts only (`cal._side`). The Schedule tab builds on `lnlCalendar.options`. FullCalendar lets the shared `buttonText` outrank a view's own, which turned *Its day* into *Day*, so a view's words go in `buttonText` under its name. Tests: the front-end scan fails on a calendar built anywhere but the shared script and on a calendar page without the Show filter, `lnl-calendar.js` is in the scanned scripts, and the chips and the partition on the Calendar page's feed are tested. The whole suite passes but for the known Windows failures and `test_ical_generation`, which compares a timestamp to the second and passed when run again. The help page, `front-end.rst` ("Calendars") and the events reference page say how it works now.
- 2026-12-16: **Phase 3 built** (asked after Phase 2: why two calendars, and are notes and academic dates different). `EverythingCalJsonView` serves the members' calendar and, with `?status=`, one event list, with that list's permission; `ListCalJsonView` and `/list/json/<status>/` are gone, and their tests read the one feed. `entries.around` is what a signed-in calendar holds besides events (notes, terms and breaks, meetings), shared by the members' calendar and a chosen list. The Calendar page has the *Events* box, `chosen` and the toolbar's *List* button; `events_cal.html` is gone, and `?view=calendar` on the event list redirects to the Calendar page with `status`, `projection`, `date` (or `from`), `calview` and `show`. The Calendar page now takes the list's permission or `view_events`, since the list calendar took only the list's (a test caught the 403). The old list feed also set the projection cookie when asked with `?projection=`; the page sets it now, so a test that leaned on that starts from All. `CalendarNote.cal_kind` is `academic`; `KINDS` has five. Home's *Calendar* link opens the members' calendar. The whole suite passes but for the known Windows failures (3,188 tests). Help, the events reference page and `front-end.rst` updated.
- 2026-12-16: **Phase 4 built.** Each entry carries its `cal-kind-*` class; the status classes now only set `--cal-colour`, which each kind draws with: an event solid, a part a 16% tint of it edged in it (`color-mix`, no new tokens), a meeting a grey edge, office hours and academic dates no box. `lnl-calendar.js` draws each entry (`content`: time where it helps, the kind's icon from `ICONS`, a part's own name then its event's), makes an event with parts a band (`asBand`: all-day only on Week, so a month spans it anyway and a list keeps its times; moving to or from Week fetches again), and outlines what goes together on hover and focus. The tooltip's first line comes from the feed. Meetings are named by type (*Exec meeting*). A month shows a time only on meetings and office hours, whose time is the point; a part's name needs the room. The Show chips have a sample of each kind (the icons from `ICONS`), and the key says *Not LNL's* for what was *Other*. Found while looking: overlapping entries covered each other on Week, so `slotEventOverlap: false` moved into the shared options from the Schedule tab; a phone's list filled each row with the status colour under dark words, now the colour is in the dot (a ring for a part, dashed for one called off); a phone's toolbar puts the title on its own row. `Entry.css` and `_note_fields`' edit link had no reader left and are gone. The called-off test reads the hollow rule now. Checked in light and dark, desktop and phone, with the pointer on a band and on a part and switching Month to Week; the whole suite passes but for the known Windows failures. `DESIGN.md` has *A calendar*; help, `front-end.rst` and the events reference page updated.
- 2026-12-16: **Phase 5 built** (asked after Phase 4, with screenshots: remove the List/Calendar button, put the Events box under Show as a dropdown, consolidate the settings, parts as occurrences in a dropdown under Events). The views row has no switch; `Tab.modes`, `_views_row`'s calendar half, the shell's `calendar` and `in_calendar` and `.lnl-viewmode` are gone, and the navigation tests say the event list has no calendar of its own. `partials/_calendar_show.html` is the one control: the Events split chip (its tick box, and a chevron opening a floating menu with *Which events*, *Occurrences*, *Undecided and hidden* and, on the Calendar page, the partition switch) and a chip each for meetings, office hours and academic dates. `cal.chips` returns `Chip` named tuples. The Calendar page passes `events_note` (the chosen list and side), which the chip shows in quieter words. In `lnl-calendar.js` occurrences and the undecided ones follow the Events tick (disabled and left out of the feed when it is off, kept in the address). `KINDS['part']` reads *Occurrences*, and the tooltip says *One of 3 occurrences of ...*; the code keeps the kind `part`. The calendar's *List* button is gone from the Calendar page (the public page keeps its jump to the table). Checked with the menu open in light, dark and at phone width, a list and a side chosen, the event list and the public page; the whole suite passes but for the known Windows failures. `DESIGN.md`, help, the events reference page and `front-end.rst` updated.
