# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Members and officers of LNL (Lens and Lights, WPI's student lighting and sound club), equally: officers run the club here, and members sign up, check in, and look up events, meetings and trainings. Secondary: clients, the campus groups LNL works for, who see their own events, quotes and bills and answer a survey; and visitors to the few public pages.

## Product Purpose
LNLDB is the club's internal database and website: it tracks events from request to billing, staffs crew, records meetings, trainings, card access, radios and shared laptops, and keeps the club's books. Success is routine work done quickly and correctly, with no spreadsheet on the side.

Officers enter event requests themselves today. A form for clients to ask on, and equipment inventory and checkout through Snipe-IT, are planned for after the deploy.

## Operating Context
- Server-rendered Django 5.2 app (Python 3.12), MySQL (MariaDB) in production, SQLite locally.
- The finance module follows WPI's Workday exports and SGA (Student Government Association) funding rules; its wording is fixed (for example "settle" a line, "encumbrance", figures below zero in parentheses).
- Finance is where the Treasurer does the books. Analytics is where exec reads how LNL is doing, money trends included. A figure belongs with whoever needs it.

## Capabilities and Constraints
- UI stays on Bootstrap 5.3.9 with Bootstrap Icons, rendered by Django templates. The whole app is on this base, in light and dark mode (`docs/plans/bootstrap5.md`).
- The UI and UX overhaul was done in parts (`docs/plans/ui-overhaul.md`, `ui-overhaul-2.md`, `ui-cleanup.md`, `events-ui.md`), and layouts can still change: an intuitive, working layout comes before looks.
- Phones are a target. Every members' page has to work at phone width with nothing overlapping, and the ones people use on a phone are polished for it: Home, events, the calendar, crew, meetings, trainings, profiles, projection and films. Finance and analytics are desk work and only have to hold together. A page may be rearranged for a phone, but it keeps the desktop page's look and does the same things, and a phone change never alters the desktop page.

## Brand Commitments
The club's name is Lens and Lights (LNL). No other brand rules have been made binding.

## Evidence on Hand
Real club data exists only in production and in a local copy of it; public screenshots and samples must use invented data, never real names or figures.

## Product Principles
- Intuitive and functional first, attractive second.
- Routine tasks come first, an officer's or a member's: the app is a working tool.
- Correctness of records (events, bills, money) outranks visual change.
- Consistency across modules: one look and one set of patterns, built on Bootstrap 5.
