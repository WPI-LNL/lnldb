# Plans

One file per large change: what was asked, the decisions made and why, the phases, and a Progress section. Build one phase at a time and stop for review before the next. Keep the decisions and progress current as you go, so the next person, or the next agent session, can pick the work up.

A finished plan stays here as the record of why things are the way they are. Mark it done in its status line, with the commits, and move its row to Done below.

Everything built so far is merged into `claudes-plan` and pushed (as of 2026-12-28). It reaches production in one deploy, which `deploy.md` plans.

## Under way

| Plan | What it is | Where it stands |
|---|---|---|
| [dev-data.md](dev-data.md) | Reference data from one load command instead of migrations, the collapse of `claudes-plan`'s migrations, the maintainer's database from a production dump, `devdata` for everyone else, and the rehearsal on the VM | Phases 0 to 5 done and merged 2026-12-29; phase 6, the rehearsal, waits for the VM |
| [analytics-explore.md](analytics-explore.md) | More for analytics to count and split by, an *Explore* tab where the reader picks both, one named service or extra and a typed client as filters, four small charts, a *People* report by name behind its own permission, and a note on finance's Queue when lines wait in other years | All 6 phases built 2026-12-29, waiting for review |
| [maintainer-answers.md](maintainer-answers.md) | The maintainer's latest decisions on how work is done, every area and every page, newer than any plan or review here, and the questions saved for the other developer | Answered 2026-12-24 and 25 |
| [analytics-before-snipe.md](analytics-before-snipe.md) | Analytics that needs no gear values: services and prices, SGA-funded events beside the rest, what a year would cost on another price list, one rule for what is Finance's and what is Analytics', and a profit and loss and a balance sheet without depreciation, and a yearly spending target | Built 2026-12-27; the Treasurer has yet to look over the two statements |
| [maintainer-changes.md](maintainer-changes.md) | Building those answers: events, finance, people and what every page shares | Built 2026-12-25 and merged into `claudes-plan`; three migrations |
| [deploy.md](deploy.md) | What is left before `claudes-plan` reaches production, in order: finishing the code, checks, migrations and data, a rehearsal on a server, people, the day, and after | Written again 2026-12-27. Not ready: CI, the migrations and the rehearsal are left |
| [deep-review-2026-12-30.md](deep-review-2026-12-30.md) | A six-sweep review of the analytics code alone, after its filters and links were gone over. Done, with two questions |
| [deep-review-2026-12-27.md](deep-review-2026-12-27.md) | A fifth six-sweep review, of everything added since the fourth: crew chief calls and slides, the admin, analytics, the statements and the design review's changes. Security findings are in a private file kept out of git | Done; its questions answered 2026-12-28 |
| [whats-new.md](whats-new.md) | Everything the branch adds, changes and removes compared with production, in short, for telling people | Written 2026-12-27; kept current until the deploy |
| [finance-books-transfer.md](finance-books-transfer.md) | Export the finance books as a zip of CSV files and import them into empty books from the Django admin, with a format kept apart from the models so old files keep loading | Phases 1 to 4 built. Decided 2026-12-17: production keeps its bills, so the move imports only the laptop's books (the `--take-billing` cut-over was deleted 2026-12-28). Left: a rehearsal on a MariaDB copy of production, the move after the deploy, then the feature is removed |
| [projection-by-kind.md](projection-by-kind.md) | Every film is projection and only films, so the purple bar, the partition, the Projection tab and the Head Projectionist's emails follow the kind, not the services | Phase 1 done and reviewed 2026-12-16; moving events that book projection to Film runs after the deploy |
| [dead-code-cleanup.md](dead-code-cleanup.md) | Remove Spotify, the API token flow, `acct`, the workorder wizard back end, the old event search, the Heroku files and the `pages` app; later watson | Phases 1, 2, 5 and 6 done and reviewed 2026-12-16. Phases 3 and 7 (deleting the empty `spotify` and `pages` apps) wait for production's migrations; 4 (watson and `authtoken`) runs after the deploy |
| [django-5.2-upgrade.md](django-5.2-upgrade.md) | Django 4.2 to 5.2 LTS, every other dependency brought up to date, short dependency lists with a generated lock, then Python 3.14 | Phases 1 to 4 and 5a built and reviewed 2026-12-16. Phase 4 is checked by the first CI run and the deploy; 5b waits for the server's move to RHEL 9 |
| [events-overhaul.md](events-overhaul.md) | Event kinds, one status, programs and groups, crew and check-in, frozen prices and documents, scheduled jobs. Security details and production counts are in a private addendum kept out of git | Phases 1 and 2 done and reviewed 2026-12-16. Phase 3 with Slack is parked; the intake form is a project of its own |

## Waiting for review

| Plan | What it is | Where it stands |
|---|---|---|
| [analytics-review.md](analytics-review.md) | What the maintainer's own review of analytics asked for: figures and words put right, a page that ends at any fiscal year and narrows by client type, kind and service, a list of the events behind a figure, SGA-funded work on one report, kept copies of reports, and what the crew's hours are worth | All five phases built 2026-12-24 on `analytics-phases` and merged into `claudes-plan` (f14d2cea). Film attendance is an open question. Waits for review |
| [event-analytics.md](event-analytics.md) | The `analytics` app: charts of what LNL did in tabs (Overview, Timing, Clients, Money, Crew), a Reports tab split from finance's, and a yearly workbook. A larger earlier version on `origin/event-analytics` was never merged and was the source of parts | Every phase built 2026-12-24 on `analytics-phases` and merged into `claudes-plan` (f14d2cea). Waits for review |

## Parked

| Plan | What it is |
|---|---|
| [pricing.md](pricing.md) | Prices, wear and depreciation worked out from LNL's gear. Waits for the inventory in Snipe-IT to be accurate and linked |
| [event-series.md](event-series.md) | Showing the earlier times an event was done, probably as a named series across years, suggested from the name on New and carried by Duplicate. A someday idea (2026-12-28); the old link stays deleted |

## Reference

| Plan | What it is |
|---|---|
| [events-overhaul-dependencies.md](events-overhaul-dependencies.md) | What finance needs from the events models, and what a rewrite would break. Read it before changing the events models |

## Done

All of these are merged into `claudes-plan`.

| Plan | What it is | Commits |
|---|---|---|
| [design-review.md](design-review.md) | Every page of the site, the Django admin, the emails and the PDFs checked against `DESIGN.md` and the impeccable design rules, and made to look and read as one site | Done 2026-12-27; reviewed 2026-12-28, after its PDFs were drawn and checked |
| [readability.md](readability.md) | Review the code so a person can read it: patterns agents leave, code hard to follow, dead code, and the tests; the largest files split first | Done 2026-12-28, checked by three reviewers and a mechanical sweep; watson waits for after the deploy |
| [deep-review-2026-12-24-2.md](deep-review-2026-12-24-2.md) | A fourth six-sweep review, of the whole site and every app, with eight readers in each sweep and two reviewers who try to prove each sweep's fixes wrong before it is committed | Reviewed 2026-12-28 |
| [deep-review-2026-12-24.md](deep-review-2026-12-24.md) | A third six-sweep review, run once the rest of analytics was built: it looks hardest at the analytics tabs, reports, charges and workbook, and at what client categories count as. Security findings are in a private file kept out of git | Reviewed 2026-12-28 |
| [deep-review-2026-12-21-2.md](deep-review-2026-12-21-2.md) | A second six-sweep review, run once analytics Phase 1 was built: it looks hardest at what is new since the first (the `analytics` app and the open-issue fixes), then goes over everything else for what the first missed. Security findings are in a private file kept out of git | Reviewed 2026-12-28 |
| [deep-review.md](deep-review.md) | Six sweeps over the whole code base, one commit each: how the pages look, speed, structure, docs, permissions and bugs, with what changed, 32 questions for the maintainer and what was left alone. Security findings are in a private file kept out of git | Reviewed 2026-12-28 |
| [speed.md](speed.md) | A measured pass over the whole site for speed: every page timed on the server and in a plain Chrome on a fast and a poor connection, the calendar's events sent with its page, pages fetched as the pointer reaches their link, and what turned out to be the dev server and not the site | Reviewed 2026-12-28 |
| [crew-posting.md](crew-posting.md) | *Crew wanted* lists only what exec posted, with a Post button and a Posted or Not posted mark on each chief gap where exec already looks, and the Event Production and Projection switch | Reviewed 2026-12-28 |
| [group-tabs.md](group-tabs.md) | A group's page in tabs like an event's, with Schedule, History, Resources (files and a pull list on the group too) and the choice of one survey for the whole group | Reviewed 2026-12-28 |
| [crew-invites.md](crew-invites.md) | Calendar invites for crew chiefs and assigned crew that are right and stay right: entries for when they're needed (merged pieces, long windows as all-day ends), updated and canceled by a job, a Preferences box to turn them off, multi-day events as groups, and *Add to my calendar* for anyone | Reviewed 2026-12-28 |
| [cc-interest.md](cc-interest.md) | Calls for crew chief interest: the VP picks events and groups for a term or a one-off, writes a card for each with a pitch per department and a picture, members tick the departments they'd chief and answer the questions, exec and AVPs choose, and the cards become the GBM slides | Reviewed 2026-12-28 |
| [access.md](access.md) | Card access levels and who holds them, the SAO's bulk request form, temp ID requests with approval and the advisor's queue, physical temp cards, and the lockbox's key rings | Reviewed 2026-12-28 |
| [radios.md](radios.md) | LNL's radios marked for it checked out of the multi unit charger and back with a charger check each time, like the lockbox's key rings; MDC renamed Radios with Radio IDs and Checkout; the Repeater Manager edits the radios, and gets a Radios box on Home | Reviewed 2026-12-28 |
| [gbm-slides.md](gbm-slides.md) | The weekly GBM slides as decks on the site: exec picks events and groups, orders them and adds a line to any, members open the shared link, each slide drawn from the event with its crew chiefs, and the site says which slides changed since they were downloaded for PowerPoint. Takes over the crew chief calls' slides, and moves their picture onto the event | Reviewed 2026-12-28 |
| [admin.md](admin.md) | The Django admin grouped by job, with lists that search and filter, pickers by typing, history, next year's price list in one click, and settings and rows for what used to be in code | Reviewed 2026-12-28 |
| [films.md](films.md) | A film showing for each run of a film (title, year, format, poster, blurb, runtime, rating, presents line, Advertise), any event attached as one of its nights with its MyWPI link, the bulk film form's placeholder weeks filled in later, and a public `/films` page of the advertised films, back through past terms | Phases 1 to 4; reviewed 2026-12-17 |
| [emails.md](emails.md) | Every email on one refreshed base (the same black and yellow, inline styles, no outside images, real text parts), and the letters edited on the site by their officers with a preview, a test send and history | Four phases; reviewed 2026-12-17, and they go out with the deploy |
| [bug-sweep.md](bug-sweep.md) | The results of the overnight bug and security sweep before the deploy (its prompt is [bug-sweep-prompt.md](bug-sweep-prompt.md)): what was fixed and how each fix was proved, the maintainer's answers to its 20 questions, and what was left alone. Security findings are in a private file kept out of git | 2dc01242; reviewed 2026-12-17 |
| [bug-sweep-2.md](bug-sweep-2.md) | The second bug and security sweep, over the work since the first (access, Home by role, the American English change, the phone and UI passes; its prompt is [bug-sweep-2-prompt.md](bug-sweep-2-prompt.md)): four fixes, seven questions for the maintainer, and what was left alone. Security findings are in a private file kept out of git | 9f7f8e1b; its questions answered |
| [calendar-feed.md](calendar-feed.md) | The calendar feed: production's one `feed.ics`, refined (members' events a year back, closed ones kept, meetings a year back, no personal addresses). Decided and built 2026-12-18; which visibility each event kind should have is still for the officers | Built 2026-12-18 |
| [home-by-role.md](home-by-role.md) | Home by officer role: each position (President, Vice President, Treasurer, Head Projectionist, Secretary, Advisor, Technical Director, Webmaster) gets its own sections on Home, set up in the admin, shown to holders and stand-ins and hidden from other roles | c60d6c5, bab7fe2, d74539f, 4440ca6, 90da5ab, afbd6b7, ed2ec3c7 |
| [term-meetings.md](term-meetings.md) | Each term's GBM and Exec day, time and room set on the Secretary tab, the weekly meetings made from them in bulk, and read by the welcome email, the API and the club's website | acdad79d, then Phases 2 to 4; reviewed 2026-12-16. The website's `claudes-plan` branch merges with the deploy |
| [calendars.md](calendars.md) | One calendar piece for every calendar, with a Show filter of chips that is also the key, one look per kind, and an event, its parts and its group marked together on hover | Ten phases, d3d9a614 onwards; reviewed 2026-12-16 |
| [events-ui.md](events-ui.md) | One way to edit, pick and read things in the events section, then the same rules site-wide | Fifteen phases, pushed through 737c541; reviewed 2026-12-16 |
| [equipment-rentals.md](equipment-rentals.md) | The Rental kind for LNL renting its own gear out, priced item by item from the pull list | da2bdfd7, 2b3a5aa9 |
| [services-editor.md](services-editor.md) | One page for an event's services, their answers and their extras, a card per category | d488ce34 |
| [terms.md](terms.md) | WPI's terms in the database, on the calendars, on each event and in the event list's filter | Reviewed 2026-12-16; past terms load with `load_terms` |
| [crew.md](crew.md) | Crew chiefs with a lead per department, assigned crew and stagehands, and who was expected against who came | Four phases; reviewed 2026-12-16 |
| [shared-pieces.md](shared-pieces.md) | One page header for the whole site, finance on the shared pieces, and tests that notice a page that drifts | Reviewed 2026-12-16 |
| [documentation.md](documentation.md) | Docstrings across every app, an architecture page, a CLAUDE.md per area, and every comment in the maintainer's style | 5b7f9c9; reviewed 2026-12-16 |
| [home-and-preferences.md](home-and-preferences.md) | Quick links and Home sections set in the admin by group, new Home sections, a rebuilt Preferences page | 409ba2a, 0e1f983, 6ffb802 |
| [trainings-cleanup.md](trainings-cleanup.md) | Per-person training expiry, editing trainings in the site, revoke with a reason and undo, an above-stage flag on the type | f252d43, 72d0e73, 6f03cb87 |
| [ui-cleanup.md](ui-cleanup.md) | One look across the whole app, based on finance's | 8cad6e4..0e4ef4e |
| [ui-overhaul-2.md](ui-overhaul-2.md) | Search, go-to pages, the shared pager, the meeting form and meeting emails | c1a7dc0..f8f7cca |
| [ui-overhaul.md](ui-overhaul.md) | App shell, navigation, Home, one event list, the event page | 095e499..a7ea179 |
| [bootstrap5.md](bootstrap5.md) | The whole app on Bootstrap 5.3.9, plus dark mode | 9906ef6 |
| [finance-overrides.md](finance-overrides.md) | Checks that can be saved past with a reason, and ways through the fixed rules | d443c68 |

Plans never hold real club data (names, amounts, PO or invoice numbers). The repository is public.
