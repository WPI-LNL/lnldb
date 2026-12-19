# The calendar feed: production's one feed, refined

Asked 2026-12-18. Status: **decided and built 2026-12-18.** Back to production's one feed, with the changes below. Still open: question 3, for the officers.

## Why it was parked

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

| # | Decision | Date |
|---|---|---|
| C1 | **One feed, `feed.ics`, as on production**, with no sign-in. The personal addresses (My calls, Members, Exec, Office hours) are removed, and `UserPreferences.calendar_key` with them by a new migration. | 2026-12-18 |
| C2 | **It carries members' events**, as production did: confirmed events members can see (`LISTED`), not the hidden ones, the undecided ones or tests. Anyone with the address can read it, as today. | 2026-12-18 |
| C3 | **Past events stay a year**, closed or not; production dropped an event once it closed, so billed events vanished from calendars. | 2026-12-18 |
| C4 | **A canceled or declined event leaves the feed**, as on production. | 2026-12-18 |
| C5 | **Occurrences shown on calendars** go in, as on production. | 2026-12-18 |
| C6 | **Every meeting type, from a year back**; production sent every meeting ever. | 2026-12-18 |
| C7 | **No office hours, WPI's terms and breaks, or calendar notes**, as on production. | 2026-12-18 |
| C8 | **An event whose times aren't known is all day**, its name saying "time TBD", as the branch does. | 2026-12-18 |
| C9 | **`feed_light.ics` and `feed_full.ics` are dropped.** Neither was ever linked from a page, email or doc in the site's history (checked 2026-12-18). | 2026-12-18 |
| C10 | **Offered on the Calendar page only.** It carries members' events, so the public list no longer advertises it. | 2026-12-18 |

**To review (TODO, 2026-12-18):** whether it is all right that events marked for members (C2) are on a feed anyone with the address can read. On `deploy.md`'s list.

What this leaves of the questions above: 1 and 4 are decided (C1, C2, C7); 3, which visibility each kind and subtype should have, is still for the officers, and the feed follows whatever is set; 5 is smaller, since `feed.ics` keeps carrying what production's did.

## Progress

- 2026-12-18: two drafts (a feed following the Calendar page's ticks, then production's feed made personal) set aside; parked to talk over with people (above).
- 2026-12-18: decided with the maintainer (C1 to C10) and built: `entries.for_feed` and `cal.EventFeed` are the one feed; the personal addresses, `PersonalFeed`, `entries.my_calls`, `feed_full.ics`, `feed_light.ics` and the public list's *Subscribe* are gone; `accounts` 0025 drops `UserPreferences.calendar_key` (checked on SQLite, a copy of real rows and MariaDB 10.5; rolling back brings the column back empty). A canceled event that was still billed (`costs_billed`) stays off too. Tests in `events/tests/test_calendar.py` and `test_visibility.py`.
