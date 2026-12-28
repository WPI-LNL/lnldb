# Event series: what was done the times before

**Status:** a someday idea, not planned (the maintainer, 2026-12-28). Nothing built, and the old "What was written last
time" link stays deleted. If it is built, it is for crew chiefs planning and officers quoting alike; the other questions
are left for then.

## What was asked

Seeing the earlier times an event was done is useful: the setup, gear, crew, price and report from last year. The first
try was one link on the Reports tab, "What was written last time", found by guessing from the event's name. The
maintainer liked the idea but not how it found the event or where it showed, and took it off until this is worked out.

## What was there, and why it went

`reports.last_time` (removed; see git history around this plan's first commit) picked one event:

1. The event this one was duplicated from (`BaseEvent.copied_from`), if it had a report handed in.
2. Otherwise the latest event for one of the same clients, starting at least 60 days earlier, with a report handed in on
   it or its group, whose name matched once `reports.plain_name` had taken out what changes yearly: lowercase, `'s`
   dropped, trailing digits cut off words with letters ("NSO26" to "nso"), and words that are only a number, optionally
   after one letter a to e, dropped ("2025", "C24"). So "NSO 2025" and "NSO26" matched.
3. Shown only if the viewer could see that event.

What was wrong with it:

- A guess nobody could correct. A renamed event ("Spring Gala" to "Alpha Gala") was missed; two different events with
  the same name and client were joined.
- Only events with a report counted, so the right event was skipped when nobody wrote one.
- One event only, never the history.
- Reports is the wrong place: the earlier times help with planning, gear and quoting more than with writing a report.

## Direction so far (not decided)

**A series**: a named set of events that are the same thing done again, year after year ("Alpha Gala", "NSO"). Talked
through against storing "previous time" on each event, which needs a choice on every new event, breaks the chain when
one link is missed, and has no good answer for three shows in one year. A series is one choice per event, survives
renames, holds a three-night run, and gives a page of every year.

- It is a third way of grouping, beside a **group** (one weekend's shows, billed together) and a **program** (one
  year's set, such as NSO 2025). Names and help text must keep the three apart. A program might later belong to a
  series too; not in a first version.
- **Duplicate** puts the copy in the same series without asking.
- **New** (officers only, never the client's request form): once the name and client are in, a matching series is
  suggested: "This looks like Alpha Gala (6 times since 2019). Add it to that series?" Yes, no, or a different series.
  Ignoring it leaves the event out of any series. The guess can reuse the old name match above.
- The event page has a place to set, change or clear an event's series, and to start one from it.
- **Past events** are grouped once by client and plain name, only where the name repeats across different years (so one
  three-night run isn't a series). An officer confirms the suggestions on a page rather than having them made blindly.
- **Old events show.** Events from before the current event model (2012 events, back to 2001 in the data) are listed
  too; their lines just have less on them. Decided by the maintainer.

### Showing it

The last 2 or 3 times, newest first, one line each (date, name, crew chiefs, price, whether there is a report, linking
to the event), and "Show N earlier" folding out the rest on the same page. Shows in the same year could share a line
("3 shows, Apr 2025"). The maintainer thought this a good shape.

Where it goes is open. Ideas: a "Last time" card on Detail, a line under the page title, a tab of its own, or beside what
it helps with (last time's pull list on Gear, last time's price on Services or Billing).

## Open questions

1. A series, a stored "previous time" link, or a better guess? (A series is the lean so far.)
2. Who it is mainly for: crew chiefs planning, officers quoting, or both, and the one thing each needs from last time.
3. Where on the event page it shows.
4. Whether anything is copied from last time (pull list, services), or only linked.
5. Whether a series has notes of its own that carry from year to year.

## Phases (a sketch, once the questions are settled)

1. The series model (admin-editable, reversion-registered), its page, and setting it on an event.
2. Suggesting series for past events, confirmed by an officer.
3. The guess on New and the carry-over on Duplicate.
4. The history on the event page, wherever question 3 puts it.

## Progress

- 2026-12-28: the maintainer kept the link deleted and left series as a someday idea, for both crew chiefs and officers.
- 2026-12-16: the Reports tab's "What was written last time" link, the same link on the report page, and
  `reports.last_time` and `reports.plain_name` removed. This plan written to come back to.
