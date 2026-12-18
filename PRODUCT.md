# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Primarily LNL (Lens and Lights, WPI's student lighting and sound club) members and officers running the club day to day: events and crew, meetings, and the Treasurer's finance work. Campus groups who ask LNL for events (workorders, bills) and visitors to the public pages are secondary audiences.

## Product Purpose
LNLDB is the club's internal database and website: it takes event requests, tracks events from request to billing, staffs crew, records meetings and equipment, and keeps the club's books. Success is officers getting their routine work done quickly and correctly without spreadsheets on the side.

## Operating Context
- Server-rendered Django 5.2 app (Python 3.12), MySQL (MariaDB) in production, SQLite locally.
- The finance module follows WPI's Workday exports and SGA (Student Government Association) funding rules; its wording is fixed (for example "settle" a line, "encumbrance", figures below zero in parentheses).

## Capabilities and Constraints
- UI stays on Bootstrap 5.3.9 with Bootstrap Icons, rendered by Django templates. The whole app is on this base, in light and dark mode (`docs/plans/bootstrap5.md`).
- The UI and UX overhaul was done in parts (`docs/plans/ui-overhaul.md`, `ui-overhaul-2.md`, `ui-cleanup.md`, `events-ui.md`), and layouts can still change: an intuitive, working layout comes before looks.
- Phones are a target (decided 2026-12-17). Every members' page has to look clean at phone width, with nothing overlapping or squeezed. A page may be rearranged for a phone, but it keeps the desktop page's look and does the same things, and a phone change never alters the desktop page.

## Brand Commitments
The club's name is Lens and Lights (LNL). No other brand rules have been made binding.

## Evidence on Hand
Real club data exists only in production and in a local copy of it; public screenshots and samples must use invented data, never real names or figures.

## Product Principles
- Intuitive and functional first, attractive second.
- Officers' routine tasks come first: the app is a working tool.
- Correctness of records (events, bills, money) outranks visual change.
- Consistency across modules: one look and one set of patterns, built on Bootstrap 5.
