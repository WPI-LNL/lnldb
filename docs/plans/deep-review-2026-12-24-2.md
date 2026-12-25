# Deep review, fourth pass (2026-12-24)

Status: **under way.** Asked for by the maintainer once the speed pass was merged: the whole site, every app, as deep as it goes. The three passes before it (`deep-review.md`, `deep-review-2026-12-21-2.md`, `deep-review-2026-12-24.md`) and the two bug sweeps are merged, so this one does not report what they fixed or left alone on purpose, and spends its time on what they did not reach.

On `claudes-plan` itself, at the maintainer's request, and not on a branch of its own. It starts from 98a5104a. `claudes-plan` was ahead of GitHub and not behind it, so the local branch is the base.

Security findings are in `deep-review-2026-12-24-2-private.md`, which git does not track.

## How it is run

Eight readers, one for each part of the code, in every sweep. Each reads everything in its part, proves what it finds, fixes it with a test, and hands back what it could not decide.

| Part | What it holds |
|---|---|
| Events, the rules | `events` models, workflow, visibility, prices, crew, groups, copying, calendars' entries, jobs |
| Events, the pages | `events/views`, forms, the event templates and scripts |
| Finance, the books | `finance` models, calculators, balances, activity, importing, the queue |
| Finance, the pages | `finance/views`, reports, budgets, forecasts and their templates |
| Analytics and what goes out | `analytics`, `api`, `pdfs`, `emails` |
| People | `accounts`, `members`, `access`, `devices`, `slack` |
| Meetings and projection | `meetings`, `projection`, `inventory` |
| What every page shares | `data`, `helpers`, `lnldb`, the base templates, the stylesheets and scripts, `tools` |

## Progress

- Baseline (98a5104a): 4,285 tests, with only the three that always fail on Windows (two need WeasyPrint, one is about path separators). `flake8 --select F,E722` clean. `makemigrations --check` clean.
- Sweep 1, UI: done. 4,365 tests, the same three failing. The docs build with their one known warning. No migration.

## Summary

To come.

## Before merging

To come.

## Questions

The list so far, in the order found. It is numbered and put in order of importance when the review ends.

- **Fiscal year and partition pickers on pages they don't narrow.** Finance's filter bar says "Showing Projection money only" on the multi-bill list and records, the bill forms, the Budget and FR Report Forms, and shows on pages about one fixed thing (Close FY26 can show FY24 in the picker). Choices: hide the bar on pages that ignore it; make the multi-bill list follow the partition and year; leave. Recommend: hide on forms and records, make the multi-bill list follow. Left as it is.
- **Events on a paid multi-bill that also have a bill of their own never sent** sit under "Bills made but never sent" on Ready to bill. Take them off, or keep them and say why? Recommend: keep, with a few words. Left.
- **The admin's funding request page scrolls sideways** (ten columns of lines). Stack the lines, narrow them, or leave, since lines are edited on the site's own page? Recommend: leave. The Description box was made small.
- **A meeting that has started is under "Past meetings" until it ends**, so someone taking attendance finds it in the wrong half. Show it under "Coming up" until its end? Left.
- **Bulk add films, step two, on a phone:** the table scrolls sideways in its box and the ticks start off screen. Stack the rows? Left.
- **Clients or organizations, for a client's own people?** The Home tab is "My organizations" and the help pages say organization; the pages under it say "Client request", "Request a client", "Clients you own or belong to". Recommend: "organization" on everything under /my/, "client" for officers. Left (needs the tab row and help pages).
- **Owner or person in charge?** One person is called both. Recommend: "Owner" everywhere. "User in charge" is gone.
- **The 2025 invoice's font:** `font-family: 'Helvetica-Neue', 'Sans-Serif'`. In quotes, 'Sans-Serif' is a font's name and not the generic family, so a server without Helvetica Neue falls back to its default, likely a serif face. Write `sans-serif` unquoted? It changes how every client's invoice looks, and WeasyPrint cannot run on the review machine. Left.
- **A meeting notice's events table at 360px** wraps a long name a word a line. Drop Services onto a second line? Left.
- **Edit profile lets an officer save a blank first name**, though a complete profile needs one. Require it? Left.
- **After a failed save on Edit profile** the title and back link show the unsaved name. Worth fixing? Left.
- **Form box borders are about 1.3:1 on white**, where 3:1 is asked for a control's edge. Darken inputs and selects only (recommended), darken the border token everywhere, or leave? Left (every form's look).
- **A table of lines on a touch tablet** scrolls sideways and the remove X starts off screen. Stack up to 992px on touch (recommended), or leave? Left (the layout is documented).
- **Inline links on touch are 34px**, and the docs say 38px. Raise the padding (recommended) or correct the docs? Left.
- **The search box says "Search or go" between 992 and 1199px**, cut short. A shorter placeholder at that width? Left.
- **Dashboard card "Department vs student org"** now has four slices. "Clients by type"? Left.
- **Import's warning ends "Are you sure you want to proceed?"** though the button says "Import 12 lines". Shorten? Left (the Treasurer's own safeguard).
- **"Subledger metadata"** heads the editable half of an entry's page. "This entry"? Left.
- **"Awaiting Payment", "To Be Billed", "No Bill Needed"** are title case against the sentence-case rule. The words are also CSS class slugs and in tests and docs. Change them? Left.
- **A test's docstring says its amounts "are a real purchase's"** (`finance/tests/test_detail.py`, from before this review). The repository is public. They are three amounts with no name beside them, and changing them changes what the test exercises. Replace them? Left.

## Fixed

### Sweep 1: UI

Eight readers photographed every page of their part at phone and desktop width in both color modes, about 1,500 pictures of some 550 addresses, as a superuser, an officer, a member and signed out, and measured each for sideways scrolling, contrast, tap sizes, unnamed boxes and heading order. They drove what moves (menus, dialogs, pickers, added rows, bad submits) in a real browser on a copy.

**Every page**

- **Keyboard:** there was no way past the bars. Every page now starts with *Skip to the page*, shown when the keyboard reaches it, and the page is in `main`.
- **Phone:** *Color mode*'s menu opened off the left of the screen. Both folded menus open from the left edge, and a long name wraps.
- **Touch:** the menu button and the way home were 35px tall and are 44. View pills, icon-only actions and the footer's links are larger.
- **Contrast:** the name over the account menu was 3.3:1 and quiet words on a row under the pointer 4.4:1. Both are over 4.5:1 (`--lnl-muted` is a shade darker).
- **Phone:** a name picker's matches were two thirds as wide as its box, and the *Columns* menu sat against the edge.
- **Paper:** the printed event list lost its last column. Dates wrap on paper now, and the way back is not printed.
- **Touch:** a tick box in a table was 25px and is 39, a page number is as wide as it is tall, a link inside a notice has room, and a scrolling row of tabs no longer shows its scroll bar.
- **A kept file** was shown by where it is stored ("Currently: finance/receipts/…") on the receipt, officer photo, film poster and attachment forms. One shared box names the file as it was uploaded, with *Remove* where the file may be left out.
- **Tabs that went dark or wrong:** *Add*, *Change* and *Remove access* lost the row of views, the encumbrance pages lit *Balances* though they go back to the *Ledger*, a 2012 event's crew page was drawn under *Home*, and the menu said "Request training" for a page called *Request PIT*.
- **Small things:** a table typed in Markdown in an agenda or minutes has lines, the crew form's first box no longer reads "Assigned cre", and the *Back* mark on a returned pull list line reads in dark mode.
- **Calendar, from the speed pass merged the same day:** on a phone, a break that was already over was drawn on the 1st of the month, because the page now carries its neighboring months. A break that ended before the first day in sight stays where it was.

**Events**

- **Crash:** the check-in menu answered with an error when the event of an open check-in had been deleted, and *My calls* offered "Check out of None". Both say the event is gone and let the person check out.
- **Survey line:** the event page said a survey "Will be sent" when it never would be (a called-off event, a requester with no email address). It follows the rule the survey job uses, and says why not.
- **Declined events** were called "Canceled" and "Closed" in the Progress panel.
- **Rain plan:** *Call off the rain plan* moved the event and emailed the crew with no question, while calling it asked. Both ask.
- **Headings over nothing:** Files, Hours, Crew chiefs, Assigned crew, the status log and History on the event page, Hours on the review page, an empty group, and a client with no events or history. Each is one plain line.
- **Empty menu:** *More* opened an empty menu for someone who may only look. It is left out.
- **Schedule tab:** a part's third line was cut off or ran out of its block.
- **Called-off events** were not struck through on a client's page, *My events* and *My workorders*.
- **A client's own people** were sent back to *Clients*, which refuses them. Their way back is *My organizations*.
- **Hours forms:** a six-line title, no way back, and Cancel and Save led to different pages. The crew hours list was a bare table.
- **Said twice or too long:** the event's name in three headers, the sign-up's parts, the *Check out of …* button on a phone, the hand-over pages, the check-in messages.
- **Small things:** the requester's phone number can be pressed, a client's address keeps its lines, the clients list keeps the name on screen on a phone, the survey dashboard's table is no longer squeezed on a tablet, the swipe box asks a phone for its number pad, a sorted column is no longer read out as "A to Z", and the 2012 form says "LNL contact".

**Finance**

- **Billing pages told a biller the page was read-only**, above *Mark paid* and *Edit*. They need the billing permission, not the books one, and no longer say so.
- **Queue:** a line whose entries already add up drew the whole form, with boxes and a strip that could only answer with an error. It shows one sentence and *Review & settle*. A reader's row said *Split* and says *Open*. The table of lines on purchase orders linked nowhere for a line on another page of the queue.
- **Phone:** the queue's purchase order table, a Workday line's entries, the import preview and the client's comment on *Create ISD* ran off the screen. They stack or wrap.
- **Split rows:** boxes that share a cell all read `---------`. They say which box they are (*No multi-bill*, *No request*).
- **Client type** read "Department" and "Unknown" on the ledger, its download, an entry's page and the *Events* tab after the reports were renamed. Every page prints the group as the reports name it. No stored value changed.
- **Owed to LNL:** a Projection funding request's row had no purple bar.
- **Words that weren't so:** the billing email form promised a "PAY NOW" button the email doesn't have; an *Events* flag that fits nothing said the year was empty; the dashboard still said "Department" after the reports were renamed.
- **Which event:** *New bill*, *Update bill* and *New billing email* did not say. The event is linked under the title.
- **Small things:** the fold carets on the funding form and a budget's lines were too faint to see, the split table's *Description* box cut a two-word description, the billing stages stay on one line on a tablet, *Copy* always goes back to *Copy*, back links name where they go, taking a transfer back asks in red as removing a balance does, a queue row's message is read out by a screen reader, the projects page's entries carry the Projection bar, and a funding request line in the admin is a small box.

**Analytics, emails and PDFs**

- **Reports tab:** drawn in place it came without finance's stylesheet. Only the tabs of charts are drawn in place now.
- **In-place redraw:** the partition switch lost the keyboard's place, a second choice made on a slow line dropped the first, the skip link fetched the page again, and a screen reader was told nothing when a tab opened.
- **Letter editor:** an older draft's preview could arrive late and replace a newer one.
- **Meeting notices and crew lists:** the Secretary's message ran its lines together, left a bare link unlinked and kept its stars in the text part. It is drawn as a letter's body is. The events table keeps its headings for a screen reader.
- **API reference:** signed out it was a bare "401". It leads to the sign-in page.
- **PDFs:** the old bill printed "Billed Account: None" and a heading over nothing; a workorder with nothing booked had an empty *Event Type*; the projectionist list wrapped a name; a group's document squeezed its columns and wrote a credit as `$-25.00`.

**People**

- **Training lists** linked every name to a profile, and for an associate the profile refuses. A name is a link only where the profile opens, worked out for the whole list in one query.
- **New member pages** had an empty tab title. The steps say "Step 2 of 3" and end on *Finish*.
- **Small things:** the Hall of shame is the shared table and stacks on a phone, *Change* is no longer cut off on the card access list on a tablet, the radio log's time stays on one line, and *Add user*'s warning is two sentences.

**Meetings and projection**

- **Pickers:** the projection forms' lists of names opened at the top of the page, over the menu. They open under their own box (the earlier review's question 48).
- **Attachments:** the edit page printed where the file is stored, and called the tick box "Private" where every other page says "Closed".
- **Attendance:** a meeting nobody had signed in to said "0 of N active members came".
- **Events with one name:** the notice and crew list forms offered a film's nights with nothing to tell them apart. Each has its day.
- **Projectionists** were listed in the order they were added. They are by last name.
- **Small things:** the delete page names the person and has a way back, the PIT pages have the footer, bulk add writes a week's Saturday out, and "Cancel this PIT request?" says PIT.

**Checked by two reviewers who had not seen the work.** They ran all 75 new or changed tests in the areas' own files against the code as it was, and every one fails there. They served the old and the new code side by side on one copy and compared 324 pages word for word: every finance figure is the same. They proved three of the fixes wrong, and those are put right:

- The schedule grid's fix for a cut-off note hid the part's name in a week-wide grid. The note follows the name now, so the note is what gives way.
- The queue's new *Ready to settle* row dropped its *Maybe encumbered* warning, so a purchase could be settled twice with no hint. The tag stays, and says what to do.
- The training lists' fix for links that refuse had not reached a meeting's attendance list.

## Left alone

To come.
