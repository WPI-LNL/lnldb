# The calendar feeds: to talk over before deciding

Asked 2026-12-18. Status: **parked, to re-evaluate with the officers and members before the deploy.** Nothing is built.

## Why it is parked

Talking it over on 2026-12-18, the maintainer leaned towards one calendar feed like production's, with no personal addresses, because personal addresses add more than they give. What belongs on a feed anyone can read depends on how events are marked (who can see each kind), and that is worth deciding with the people who use it rather than alone.

## What there is

- **On production (`master`)** there is one address, `/list/feed.ics`, with no sign-in, linked from the Calendar page and the public list. It sends every approved event that isn't closed, canceled, a test or sensitive, their occurrences shown on calendars, and every meeting of every type. `feed_light.ics` is the same without occurrences, and `feed_full.ics` added unapproved events to anyone.
- **On this branch** (`events/cal.py`, `events/entries.py`):
  - Each event has a visibility (`events/visibility.py`): Public, Members, Involved only, or Officers only. It starts at Officers only and confirming moves it to its kind's default (`EventKind.default_visibility`, or its subtype's).
  - `feed.ics` sends only Public events, public calendar notes, WPI's terms and breaks, and the meeting types marked for the public calendar. `feed_full.ics` gives the same as `feed.ics`.
  - `PersonalFeed` (added 2026-12-11 in 0e35876d, never on production) gives each person four addresses with a key (`UserPreferences.calendar_key`): `calls`, `members`, `exec` and `hours`, offered on the Calendar page.

## What to talk over

1. **One feed or personal ones.** One shared address like production's, or an address per person that follows what they may see. The maintainer's lean: one feed.
2. **What the one feed carries.** Public events only, or members' events as on production. A feed with no sign-in can be read by anyone who has the address, so members' events on it are only as private as the link. Seen on a development copy on 2026-12-18: almost every confirmed event of the year before was public, and every meeting type is marked for the public calendar, so today the two choices differ very little.
3. **Which visibility each kind and subtype should have.** As set on a development copy: Event and Film public; Rental, Internal, Placeholder and Test / Joke members; *Internal showing* (Film) members; *Setup* and *Strike* (Internal) **public**, which may not be meant; *Training* and *Maintenance* (Internal) follow Internal. All are set in the admin (*Events* > *Event kinds*, *Event subtypes*), so changing them needs no code.
4. **What else goes on a feed.** The maintainer's view on 2026-12-18: events, their occurrences and meetings belong there; office hours, WPI's terms and breaks and calendar notes don't. On this branch the public feeds carry terms, breaks and notes, which production's never did.
5. **Telling people at the deploy.** Whatever is decided, anyone subscribed to production's `feed.ics` gets what the new rule gives, and should be told if that is less.

## Decisions

None yet.

## Progress

- 2026-12-18: two drafts (a feed following the Calendar page's ticks, then production's feed made personal) set aside; parked to talk over with people (above).
