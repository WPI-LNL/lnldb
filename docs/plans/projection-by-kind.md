# Projection by kind: every movie is projection, and only movies

Branch: `claudes-plan`. Status: **Phase 1 built 2026-12-16 and reviewed by the maintainer the same day.** The cleanup command was written 2026-12-17 (`manage.py projection_cleanup`) and is run on production after the deploy (`deploy.md`). The services page warns when an Event books projection (2026-12-17).

## What was asked
Everything the Head Projectionist cares about should be a Movie, not an event of any kind that happens to book a projection service. Today "projection" is a mix of the kind and the services, and the filters that follow from it are hard to reason about.

## How it worked before Phase 1
An event has projection (`events.models.HAS_PROJECTION`, `BaseEvent.has_projection`) when its kind's purpose is Movie **or** it books a service in a category with `is_projection` (on a 2012 event, its `projection` level). The partition switch then has two overlapping sides (`projection_filter`): *Projection* keeps every event with projection, and *Event Production* leaves out only the events with nothing but projection (`HAS_OTHER_SERVICE`, `projection_only_events`), so an event with both is on both sides.

That rule decides:

| Where | What it decides |
|---|---|
| `projection_marks` tags, `events.html`, `uglydetail.html`, every list of events or money | the purple bar and the Projection tag |
| `projection_filter`: the event list, the calendars (`cal._fields`' `projection` mark: `only` or `also`) | the partition switch's two sides |
| `projection/views.py` | the Projection tab's list of movies |
| `finance/billing.py` (`filter_items`) | the Billing page's Projection choice |
| `events/views/mkedrm.py` (`tell_of_edit`), `events/views/lines.py`, `events/views/flow.py` | whether an edit, a services change or an upload emails the Head Projectionist |
| `events/jobs.py` | whether the daily "missing a crew chief" email goes to the Head Projectionist's list or the VP's |
| `accounts/views.py` | the "movies CC'd" count on a profile |
| `events/admin.py` | the admin's projection filter |

Already by kind alone: `crew.categories_on` (a movie's hours can go under Projection), the Movie kind's defaults (LNL Contact from the Head Projectionist, *LNL's own event*), and reviewing (the Head Projectionist reviews movies).

Measured on a copy of the dev database (counts only): no Movie books any other service, so Movies change nothing. About 190 events that aren't Movies book a projection service, mostly alongside lighting or sound, and the number is rising (9 in 2019, 39 in 2025, 88 in 2026). The few that book only projection are test events.

## Decisions (maintainer, 2026-12-16)
- **Every movie is projection, and only movies are.** The rule is the kind's purpose (`EventKind.Purpose.MOVIE`, `BaseEvent.is_movie`), which the admin already sets per kind; no new box. A service in a projection category no longer makes an event projection.
- **The partition has two sides that don't overlap**: Projection is the movies, Event Production is everything else. The `also` mark and `HAS_OTHER_SERVICE` go.
- **The events that book a projection service move to the Movie kind after the deploy**, as a cleanup step (`deploy.md`, After the deploy), **only the ones a person marks as movies**. Some are Events on purpose (a movie on the quad run as an Event) and stay Events. Until then they all show as Event Production.
- **Booking projection on an Event warns** (maintainer, 2026-12-17, raised by Dillan): saving the first projection service on an event that isn't a film says only films are projection's and to change its kind if it is one, so new films aren't made as Events. It never refuses, since some are Events on purpose. Whether the Head Projectionist is told about Events that book a projector is theirs to settle, not the code's.
- **The cleanup command is written before the deploy** (maintainer, 2026-12-17) and run on production after it.
- **Finance's own Projection split is not this.** Which fund money belongs to (315-AG, `is_projection` on finance's categories and funds, the `partition-crossed` check) is the Treasurer's and stays as it is. Only the Billing page's choice of events follows the new rule.

## Phase 1: the rule (one phase)
- `HAS_PROJECTION` becomes the kind's purpose; `has_projection` is `is_movie` (kept as a name, so the callers read the same); `projection_filter` keeps movies for `only` and leaves them out for `hide`; `projection_only_events` and `HAS_OTHER_SERVICE` go, with their callers (`jobs.py`, `finance/billing.py`, `cal._fields`) asking for movies instead. `events_with_projection` stays as the one-query check for a list, on the new rule.
- The calendar's `projection` mark becomes one value; `lnl-calendar.js`'s `kept` reads it.
- Everything in the table above follows by itself, since each reads these. Check each by hand anyway: the Head Projectionist's emails especially, since an event that stops counting stops emailing them.
- Tests: rewrite the projection tests in `events/tests/test_models.py`, `test_projection_marks.py`, `projection/tests.py`, `test_calendar.py` and finance's billing filter to the new rule, including an Event with a projection service on the Event Production side only.
- Docs: `DESIGN.md` (The two sides), the root and `events/` `CLAUDE.md` ("A movie is projection with or without a service booked"), `docs/reference/events.rst` and `projection.rst`, `front-end.rst` (`projection_marks`), the help for the event list's partition.

## After the deploy: the cleanup
Not every one of them is a movie. Some are Events on purpose that someone added a projection service to, such as a movie on the quad run as an Event, or a talk that borrowed a projector; those must stay Events. So nothing moves by default:

1. A management command lists every event that isn't a Movie and books a projection service, as a file with one row per event (date, name, kind, services, client) and an empty *move* column. It changes nothing.
2. A person who knows the events (the Head Projectionist, with the VP) marks the ones that really are movies.
3. The same command, given the marked file, moves only those to the Movie kind, after printing what it will do and asking. An event not marked, or changed since the list was made, is left alone.

It changes only `kind`, never what a kind sets on a new event: not *LNL's own event* (which would record No bill needed), the visibility, the LNL Contact or the price list. Through `reversion`, so each change is in the event's history. The command is deleted once it has run. The list holds real event names, so it stays off the repository.

## Progress
- 2026-12-16: plan written from the maintainer's answers, including that some events with a projection service are Events on purpose (a movie on the quad) and must not become movies.
- 2026-12-16: Phase 1 built and reviewed by the maintainer: projection is the Movie kind alone, the partition's two sides no longer overlap, and the calendar's `projection` mark is one value. The cleanup waits for the deploy.
- 2026-12-17: the services page warns when an Event first books a projection service (`events.views.lines.services`, tested in `events.tests.test_services_page.ProjectionOnAnEventTests`). The cleanup command is on the deploy plan's list before the deploy.
- 2026-12-17: the cleanup command written: `events/management/commands/projection_cleanup.py` (`list` writes the file with an empty move column and each event's newest history entry; `move` moves only marked rows whose event is unchanged, after asking, in one revision), tested in `events/tests/test_projection_cleanup.py`. Both are deleted once it has run on production.
