# What is new since production

Everything `claudes-plan` adds, changes and removes compared with `master`, in short, for telling people what will change and for checking the release. Written 2026-12-27 from the branch's history and code, and brought up to date 2026-12-28. `docs/reference/` says how each part works. Keep this page current until the deploy (`deploy.md`).

## The whole site
- New design on Bootstrap 5, with dark mode and layouts for phones and tablets
- New menus: a bar of areas with tabs, in place of the long drop-downs
- One search across events, people, clients, meetings and pages, which forgives typos and looks inside minutes and reports
- Home shows each person's own work, with a section for each officer position and quick links set in the admin
- Preferences rebuilt, with one table for email and Slack notifications; Slack that can't find someone falls back to email
- Pictures can be dropped or pasted into any Markdown box
- Two people can edit the same record without wiping out each other's changes
- Pages load faster and ask the database for much less

## Events
- Every event has a kind (such as Event, Film, Rental or Internal), one status and a visibility
- Programs and groups for events that belong together, reviewed and billed in one go
- An event's schedule is made of occurrences, such as load in and rehearsals
- New event page and event form, with services, answers and extras on one page
- Copy an event or a whole group, once or as a weekly series
- Crew chiefs with leads per department, assigned crew and stagehand sign-ups
- Calls for crew chief interest: members say which events they would chief, and exec picks from the answers
- Slides for the general body meeting drawn from the events, to show full screen or download for PowerPoint
- *Crew wanted* lists only the positions exec or a crew chief posted
- Calendar invites for crew for when they are needed, updated when the event moves and canceled when it is off, and *Add to my calendar* for anyone
- A group's page in tabs like an event's, with its own files, pull list and one survey for all its events
- Crew chief reports that save drafts by themselves, with one report for a whole group
- Check-in follows the event's own times, and shows who was expected and who came
- Quotes and estimates kept as they were made, with prices that don't change afterward
- Pull lists that work at the shelf, and rentals of LNL's gear priced from them and checked back in
- Post-event survey questions edited in the admin
- Clients sorted by category, with warnings when SGA funding looks wrong
- WPI's terms on events, filters and calendars
- One calendar for everything, with a choice of what shows, and a cleaned-up iCal feed

## Finance (new)
- Workday imports, with every line settled by hand from suggestions
- Ledger, fund balances, encumbrances and purchase orders
- SGA funding requests and yearly budgets, with their report forms as PDFs
- Billing by stage, from the bill to the worktag, the ISD, payment and closing
- Multi-bills with their own page, charges and invoice
- Projects, profit and loss for each event, year close and board reports
- Profit and loss and Balance sheet for the whole club, without depreciation
- Rules the Treasurer can save past with a reason
- Export and import of the whole books, for moving them to production

## Analytics (new)
- Tabs for Overview, Timing, Clients, Services, Money, Crew and Explore
- Explore: pick what to count and split it two ways at once
- Filter any tab by several buildings, client types, kinds or services at once, by one service or add-on, or by a client you type
- People report: hours, events, crew chief work and meetings by person, for those allowed
- The first chart counts events, service value, full price, charged, not charged or crew-hours, by kind, client type, service, building, funding or client category, per term, year or month
- What if report: what a year would cost on another price list
- Spending targets by category and year
- Reports and a yearly Excel workbook, with a list of the events behind the figures
- What each charge was for, sorted by rules edited in the admin

## Meetings
- New meeting form, weekly meetings made for a whole term, and rooms and times set by term
- Meeting notices and crew lists sent now or scheduled
- Calendar invites fixed, with a choice of which kinds of meeting to get
- Office hours by term

## People and access (mostly new)
- Card access: who holds each level, and the SAO's bulk request form filled in
- Temp IDs: requests, approval, reminders and physical cards
- Keys and the lockbox, checked out and handed off from a phone
- Radios: checkout from the charger, members' own radios with approval, and transfers
- Repeater guidelines agreed to online, as part of onboarding
- WPI IDs filled in from WPI's directory
- Training: an expiry for each person, editing on the site and revoking with a reason

## Projection
- Film pages with a poster and showings, a public films page, and bulk scheduling with "TBD" weeks
- Films are Projection and nothing else is, marked in purple everywhere

## Email and the admin
- Every email redesigned, with previews, and letters that officers edit themselves
- Admin reorganized by job, matching the site, with search, history and safer deletes
- Lists, rules, rates, roles and club details are settings in the admin, not in code
- Next year's price list started in one click

## Under the hood
- Django 5.2, current packages and Python 3.12 to 3.14
- Regular jobs run from one cron line, with a warning when they stop
- Private files kept apart from public ones, and permissions gone over on every page
- Five deep reviews, two bug sweeps, a speed pass and a design review
- Over 5,700 automated tests
- New help pages, developer docs and guides for AI agents

## Removed
- The old equipment inventory, Snipe checkout pages, MDM and software inventory
- Workshops, Spotify requests, the Messages page and texts, Slack message reports
- Everything that talked to RT, the workorder wizard, workorder PDFs and the API's token sign-in
- The public pages kept in the database, which are on the static website now
