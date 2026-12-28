# Calendar invites for crew

Asked 2026-12-18. Status: **done.** All five phases built 2026-12-28. Reviewed by the maintainer 2026-12-28.

## Goal

Someone put on an event's crew gets entries in their own calendar for when they are actually needed. The entries stay right when the event moves, changes or is called off. Anyone who keeps their own calendar can turn them off.

## What there is

- **On production (`master`):** the "you're a crew chief" email carries a calendar file (`events/signals.py`, `cal.generate_ics`) with the event's own start and end, sent once as `PUBLISH`. Nothing updates it, so a moved or canceled event leaves a wrong entry in the chief's calendar.
- **On this branch:** the same file goes to chiefs and assigned crew alike (crew plan, CR14), in the email for whoever takes email in Preferences. People who take Slack only get none. A place on a whole group's crew is one short message about the group, with no file (`tell_group_member`). Stagehands (`CrewSignup`) get nothing.
- **Where someone is expected** is worked out once, in `crew.calls_of`, which *My calls* reads: their call time if they have one, otherwise the parts of the event they're tied to, otherwise the event and all its parts, from the earliest start to the latest end.
- **Call times on old rows are noise.** Migration 0046 copied the old crew chief "setup" time into `Position.call_time`. That field was required when assigning a chief, so it was filled in with whatever got past the form. Nearly every chief row since 2023 has one, and they say nothing about when to arrive. On the new crew form a call time is optional, and the maintainer expects it to be used only for big or complicated events.
- **Projectionists have no crew rows.** They are scheduled by Projection, so a film's showings send nobody an invite unless someone is on its crew.

## What the data shows

A read-only look at a local copy on 2026-12-18, events since 2023. Rough shares only, since the repository is public.

- **About one event in seventeen has parts** (occurrences). Their names are setups, sound checks, rehearsals, event prep, load-ins, strikes, "night 2" and "setup day 1/2".
- **About one event in ten touches more than one day**, counting its parts. Most of those have an empty day between parts: a setup a week before the show, a strike the day after.
- **About one event in seventeen runs past midnight with no parts**: a show from 8 PM to 1 AM. Splitting at midnight would cut it in two.
- **Parts outside the event's own window are normal**: prep sessions weeks before, a strike after.
- **Some windows are not working time at all:**
  - a musical entered as one event from its first rehearsal to its last show, weeks long, with one part;
  - an equipment rental out for three or four weeks, with no parts;
  - a big setup with eight evening prep sessions spread over three weeks;
  - a weekend robotics competition entered as one three-day event, with a prep day and a setup day the week before and a strike the day after, as parts.
  A single block from the first start to the last end would be hundreds of hours long.
- **Bad times exist:** a few dozen events and some parts end when they start (a "Sitzprobe" at 10:00 to 10:00), and a handful end before they start.
- **Time not known yet** is rare (a few events).
- **The same person can hold two rows on one event** (two departments). That happens a few dozen times.
- **Groups are new**: a handful, none with crew on the group yet.

## Proposed design

### Who gets them

Anyone with a crew row (crew chiefs and assigned crew), on any kind that needs crew, never by naming a kind. Stagehands opt in (Q1). A deactivated account gets none, and its open entries are canceled.

### Turning them off

A box in Preferences, *Calendar invites for events I crew*, ticked at first, beside the meeting invite boxes. Unticking it cancels every entry still open, once, and then nothing more goes to that person.

### What goes in someone's calendar

Worked out from `crew.calls_of`'s pieces, per person and event (two rows on one event are one set of entries, their roles joined in the title):

1. **The pieces:** the parts they're tied to; if none, the event's own window and all its parts, hidden ones too (`display_on_cal` is about public calendars, and the crew need them).
2. **Long windows aren't shifts.** An event window over 18 hours with no parts inside it is not working time (a rental, a run of shows). It gives an all-day entry on its first day and one on its last, shown as free, since the work is at the ends (load-in and strike, pickup and return). Its description says the exact times come from the event's parts.
3. **Merge close pieces.** Pieces less than 4 hours apart, or overlapping, become one entry, from the first start to the last end. A show from 8 PM to 1 AM stays one entry. A sound check at 2 and a show at 7 are one entry. A setup Friday evening and a show Saturday are two.
4. **A call time moves the start** of the first entry that ends after it, earlier or later. Nothing relies on one: most rows will have none. Without one the entry starts when the event or its first part starts, with no head start guessed, and the description says to ask the crew chief when to arrive.
5. **Time not known yet:** all-day on its days, replaced by timed entries once the times are set.
6. **Zero-length or backwards times** never break the invite: an entry that ends when it starts, or before, gets an hour from its start, and the description says the end isn't known.
7. **Each entry** is named for the role and event ("Crew chief: Spring Show", "A1: Spring Show"). The location is the first piece's, and the description lists every part in it with its time and place, the event's link and the LNL contact.

The entries for one event go in one calendar file, in one email: a big setup with eight prep evenings is one email with nine entries.

### Keeping them right

- **A record of what was sent:** a small model (`CrewInvite`: person, event, entry key, sequence, start, end, place, canceled). The entry key is the event, the person and the day the entry starts, so an entry that moves within its day is updated, and one that moves to another day is canceled and sent anew.
- **A job every 15 minutes** (`send-crew-invites`, like `send-meeting-notices`) works out what each person's entries should be for events that haven't ended, compares with what was sent, and sends one email per person and event with the new, changed and canceled entries. A run of edits within 15 minutes becomes one email, not one per save. It goes through `data.jobs.each`, so one bad row doesn't stop the rest.
- **Updates replace the entry** in the calendar app: the same `UID`, a higher `SEQUENCE`, and `METHOD:REQUEST` with no reply asked for, as meeting invites already send, plus LNL as the organizer, which calendar apps want before they accept an update. This needs a test send to a WPI Outlook account before it is trusted.
- **Cancellations** go when the event is canceled or declined, the person is taken off the crew or given to someone else, or an entry disappears (a part deleted). Reopening a canceled event sends them again.
- **Nothing after the event ends**, and nothing for test events, which notify nobody.
- **Someone added and taken off again between two runs gets nothing.** That comes from comparing with what was sent, and is meant.
- **Times are written in UTC**, as the meeting invites' are, which every calendar shows in its own local time. All-day entries are the club's local dates.
- **The crew email no longer carries the file.** Invites come only from the job, so there is one source of truth. The crew email says the invite follows separately.

### Add to my calendar, for anyone

Idea from the maintainer, 2026-12-18. A button on the event page, *Add to my calendar*, for anyone who can see the event, crew or not. It emails them the invite and records it as a `CrewInvite` with no crew row behind it, so the same job keeps it current. In effect it means "follow this event in my calendar".

- **Who uses it:** stagehands, members who want to go, officers keeping an eye on an event. A stagehand can also tick *Add to my calendar* when signing up on Crew wanted, and leaving the sign-up cancels it. Crew don't need it; on their page it says the event is already in their calendar, or offers to turn their invites back on.
- **What they get:** the event and its parts shown on calendars (`display_on_cal`), not crew-only parts such as prep sessions, under the same merge and long-window rules.
- **Remove from my calendar** sends a cancellation.
- **If they can no longer see the event** (it is hidden, or their membership ends), they get a cancellation, never an update that would show it to them.
- **It replaces** the plain download (`events:ics`, `flow.download_ics`), which nothing links to and which is never updated.

### Slack-only people

The invite is its own email, so it can go to someone who takes Slack only for everything else (Q3).

## Groups for multi-day events

Much of the trouble above comes from entering a multi-day event as one event: one window for three days, a crew that is "on" all of it, one check-in, one report. A group fixes that, and it already exists (events overhaul, groups and programs).

How a weekend robotics competition would look as a group:

| Event in the group | When | Crew |
|---|---|---|
| Prep | a Sunday afternoon, the week before | whoever can come |
| Setup | the next Sunday, all day | every chief |
| Competition day 1, 2 and 3 | each day, its own hours | the chiefs on that day |
| Strike | the day after | every chief |

- **Each day has its own times**, so each invite is a plain entry, with no rules about long windows or merging.
- **Crew on the whole group** (a group crew row, copied to each event with `from_group`) get one message and one calendar file with an entry for each event. People who only work some days are put on only those events.
- **Check-in, hours and who came** are per day, which is what happens.
- **Reports:** a crew chief report can be on the group, so the chiefs don't owe one per day.
- **Billing** needs a check: the group has one payer, and its events can go on one multi-bill (Q6).

The guidance for the VP, in `docs/help/events/`: an event that runs over several days with different hours or different crew each day is a group of events, one per day. Parts are for pieces of one day's work (a sound check, a setup the same morning) or a few short sessions before it.

A tool to turn an event's parts into a group of events is possible later. It's left out unless the VP asks (Q7).

## Decisions

Answered 2026-12-28. The questions are kept below for the reasons.

- **Q1 Stagehands:** no automatic invites. A stagehand opts in per event with *Add to my calendar*.
- **Q2 Old call times:** cleared on events not yet started, at the deploy (by a command: see the last review below). Past events keep theirs. Since 2026-12-25 moving an event moves its crew's call times too, so one typed from now on stays right.
- **Q3 Slack-only people:** they get the invite email while the Preferences box is ticked.
- **Q4 The numbers:** 4 hours to merge, 18 hours before a window with no parts is not working time, as proposed.
- **Q5 Long windows:** an all-day entry on the first and the last day, shown as free.
- **Q6 Groups and billing:** for the Treasurer, before Phase 4.
- **Q7 Parts into a group:** the help page only, no tool.
- **Q8 Add to my calendar:** the last phase, and it replaces the plain download (`events:ics`).
- **Outlook:** `SEQUENCE` and `ORGANIZER` are built with Phase 3, after a test send (maintainer answers, deep review 4).

Last review, 2026-12-28:

- **Who:** anyone with a crew row on a kind that needs crew. No rule names films.
- **Unticking the Preferences box** cancels the entries already sent.
- **The old call times are cleared by a one-time command run at the deploy,** not a migration, so dev databases keep theirs and the collapse has nothing to carry. It also clears call times on a whole group's crew rows when the group has an event still to come.
- **Stagehands opt in** with a box when signing up on Crew wanted, as well as *Add to my calendar*.
- **No call time is expected.** An entry with none starts at the event's or its first part's start, never at a guessed time before it, and says to ask the crew chief when to arrive.

## Questions for the maintainer

1. **Stagehands:** invites for stagehands who signed up too, or only chiefs and assigned crew? Recommendation: not automatically. They choose to come and often change their minds; *Add to my calendar* lets each one opt in per event.
2. **The old call times:** clear them on events that haven't started yet, with a data migration at the deploy, so neither *My calls* nor invites show them? Past events keep theirs as history. Rolling back can't bring them back, since they are noise. Recommendation: yes.
3. **Slack-only people:** do they get the invite email when the box is ticked, or does the box only work for people who take email? Recommendation: they get it, since a calendar invite is not a message to read.
4. **The numbers:** 4 hours to merge pieces into one entry, and 18 hours before a window with no parts counts as not working time.
5. **Long windows:** all-day entries on the first and last day, shown as free, or nothing at all until the event has parts?
6. **Groups and billing:** is a multi-day event as a group, billed on one multi-bill, how the Treasurer would want it?
7. **Turning parts into a group:** worth a tool, or is the help page enough?
8. **Add to my calendar:** build it with phase 3, and does it replace the plain download?

## Phases

1. **The old call times:** a management command (like `close_finished_events`) that clears call times on events not yet started and on groups with an event still to come, saying how many it cleared, with a dry run first; and a step in `docs/plans/deploy.md` to run it.
2. **The entries:** one function that gives a person's entries for an event, with a test for every rule and edge case above, used by the crew email's attachment in place of the event's own times. Plus the Preferences box. Better at once, though still not updated.
3. **Keeping them right:** `CrewInvite`, the job, updates and cancellations, the crew email without the file, and a test send to WPI Outlook.
4. **Groups:** a group crew row's invite carries every event in the group, and the VP's help page on when to make a group.
5. **Add to my calendar:** the button on the event page, for anyone who can see it, and the box on a stagehand sign-up, with removal and the cancellation when they no longer can.

## Progress

- 2026-12-18: plan drafted after a read-only look at the local data. Waiting for answers.
- 2026-12-18: *Add to my calendar* for anyone added (Q8, phase 5).
- 2026-12-28: questions answered and the plan reviewed once more (Decisions).
- 2026-12-28: Phase 1 built. `python manage.py clear_old_call_times` (`--dry-run` first) clears call times on crew rows of events not yet started and of groups with an event still to come, saving each with a history entry and telling nobody. It is a step in `docs/develop/deploy.rst`, and is deleted with the other one-time commands after the deploy (`deploy.md`). Test: `events.tests.test_crew.OldCallTimeTests`.
- 2026-12-28: Phase 2 built. `events/invites.py` works out a person's entries (`entries(person, event)`), each with the `cal_*` methods `cal.generate_ics` reads, and the crew email attaches them in place of the event's own times. The two numbers are on *Event rules* in the admin (`invite_merge_hours`, `invite_long_hours`, events migration 0122), not in code. Preferences has *Events I'm on the crew of* (`UserPreferences.crew_invites`, accounts migration 0042); unticked, the crew email has no calendar file. A free entry is `TRANSP:TRANSPARENT`. An entry's UID is the event, the person and the day it starts, ready for Phase 3's updates. A crew chief isn't told to ask a crew chief. Times are UTC, as before: the plan's earlier "TZID" line was wrong, since UTC shows the same in any calendar. Tests: `events.tests.test_invites`.
- 2026-12-28: test send to a WPI Outlook account, from `lnl-no-reply@wpi.edu` through the site's Office 365 login, one address only. A new invite (`METHOD:REQUEST`, `SEQUENCE:0`, `ORGANIZER` the no-reply address, `RSVP=FALSE`) appeared; an update with the same `UID` and `SEQUENCE:1` moved it with no duplicate; `METHOD:CANCEL` with `SEQUENCE:2` and `STATUS:CANCELLED` marked it canceled with Outlook's own *Remove from calendar*, which the maintainer finds fine; a free all-day entry (`TRANSP:TRANSPARENT`) showed. So Phase 3 sends exactly that. `cal.generate_ics` today sends a cancellation as `METHOD:REQUEST` and has no `SEQUENCE` or `ORGANIZER`: Phase 3 changes it, which also brings meeting invites in line (deep review 4's Outlook item).
- 2026-12-28: three more answers before Phase 3: one email for each entry (Outlook may act on only the first of several in one email); the first run ever records and sends nothing, so crews already on events at the deploy aren't all emailed at once; invites only for confirmed events.
- 2026-12-28: Phase 3 built. `CrewInvite` (events migration 0123) keeps each entry as sent, with what a cancellation needs, so one still goes if the event is deleted. `invites.send`, the `send-crew-invites` job every 15 minutes, compares what everyone should have with what was sent and emails only the difference, one email per entry, through `data.jobs.each`, recording each after its email so a failed one is tried again. The crew email no longer carries the file and says the invite comes on its own (or once the event is confirmed). `cal.generate_ics` now sends `METHOD:CANCEL` for a cancellation, and the organizer and a `SEQUENCE` with every invite: a `CrewInvite`'s own, or the minutes since 2020 for a meeting, which keeps none. `meetings.notices.calendar_part` takes a file name. Tests: `events.tests.test_invites.JobTests`.
- 2026-12-28: Phase 4 built. Q6 was already answered in `maintainer-answers.md` ("A multi-day event is usually a group billed on one multi-bill"). Nothing new was needed for the invites themselves: a group's crew row is copied onto each event, so the job sends an entry for each. The group's message says the invites come one for each event once it is confirmed, unless Preferences turns them off. `docs/help/events/programs-and-groups.rst` tells the VP that an event over several days with different hours or crew each day is a group, one event a day, and parts are for pieces of one day. Test: `events.tests.test_invites.GroupTests`.
- 2026-12-28: Phase 5 built. `CalendarFollow` (events migration 0124) is one person asking for one event; `invites.followed` gives their entries (the event and the parts shown on calendars, under the same rules, with UIDs starting `follow-`), and the job sends, updates and cancels them like crew entries, while `can_view` lets them see the event. *Add to my calendar* and *Remove from my calendar* are a button at the top of the event page (`views.crew.follow`, POST only), not shown to crew whose invites are on. A stagehand sign-up has *Add it to my calendar*, ticked at first; *I can't make it* removes the follow. The old download (`events:ics`, `flow.download_ics`) is gone, and so is the Slack crew message's *Add to calendar* button that pointed at it. The emails to a follower say how to take it out. Tests: `events.tests.test_invites.FollowTests`. Groups can have crew now, with one report for the group.
- 2026-12-28: **Review after the merge.** Two entries on one day had the same UID, so the job kept only one: a second one on a day is numbered (`Entry.nth`). A cancellation for someone whose email address was taken off closes the record without an email, instead of failing every run. Tests in `test_invites.py`. Left: the first run that records and sends nothing goes by an empty table, which only matters on a new install.
- 2026-12-28: **The maintainer's answers.** Crew whose invites are on see *In your calendar* where the button would be, and crew whose invites are off see *Your invites are off. Turn them on in Preferences.*, as the plan asked. *Add to my calendar* isn't offered once the event is over or called off; *Remove from my calendar* still is for a follower. Tests in `test_invites.py`.
