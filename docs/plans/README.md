# Plans

One file per large change: what was asked, the decisions made and why, the phases, and a Progress section. Build one phase at a time and stop for review before the next. Keep the decisions and progress current as you go. That is how the next person, or the next agent session, picks the work up.

A finished plan stays here as the record of why things are the way they are. Mark it done in its status line, with the commits.

| Plan | Status |
|---|---|
| [term-meetings.md](term-meetings.md): each term's GBM and Exec day, time and room set on the Secretary tab (with the terms' dates and calendar notes), warned about ahead of booking season, the weekly meetings made from them in bulk with one-week overrides, and read by the welcome email, the API and the club's website | Phase 1 done (acdad79d); phases 2 (making the weekly meetings), 3 (API and welcome email) and 4 (the website, on its `claudes-plan` branch) built, waiting for review |
| [event-series.md](event-series.md): showing the earlier times an event was done, probably as a named series of events across years, suggested from the name on New and carried by Duplicate; the old "What was written last time" link on Reports was removed meanwhile | Idea, parked to think about; nothing built |
| [equipment-rentals.md](equipment-rentals.md): the Rental kind for LNL renting its own gear out: no services, the pull list priced item by item (per week by default, kept generic), checked out and back, and sub-rentals named apart | Done (da2bdfd7, 2b3a5aa9), on `events-overhaul` |
| [services-editor.md](services-editor.md): one page for an event's services, their question answers and their extras, a card per category, opened from the Services tab; New makes events without services and goes straight there | Done (d488ce34), on `events-overhaul` |
| [terms.md](terms.md): WPI's terms in the DB, on the calendars, on each event and in the event list's filter, with every day counting in one term | Built on `events-overhaul`, waiting for review; finance's report waits |
| [event-analytics.md](event-analytics.md): a new `analytics` app that produces the Treasurer's yearly event analysis by itself (trends, client types, service mix, rentals and buy or rent), takes finance's two event reports, gives a client's type one answer everywhere, and keeps what a person decides about a charge. The figures to match and the real names are in a private addendum, kept out of git | Plan only, nothing built, waiting for review |
| [finance-books-transfer.md](finance-books-transfer.md): export the finance books as a zip of CSV files and import them into empty books, from the Django admin, with a format kept apart from the models so old files keep loading, bills matched to production's own, and history carried | Plan only, nothing built, waiting for review |
| [dev-data.md](dev-data.md): retire the fixture files: groups and their permissions in migrations, the club's lists exported from production through an allow-list script and a repo skill, and one `devdata` command that loads them and builds invented records, kept current by tests | Plan only, nothing built, waiting for review |
| [shared-pieces.md](shared-pieces.md): one page header for the whole site, finance on the shared panels, tiles, tables and tags, and tests that notice a page that drifts | All steps built, waiting for review, on `claudes-plan` |
| [documentation.md](documentation.md): audit of missing and confusing docs, docstrings across every app, an architecture page, a CLAUDE.md per area, and every comment in the maintainer's style | All phases built, waiting for review, on `claudes-plan` |
| [home-and-preferences.md](home-and-preferences.md): quick links edited in the admin and shown by group, Home sections chosen in the admin, new Home sections, a rebuilt Preferences page | Done (409ba2a..6ffb802), on `home-quicklinks` |
| [trainings-cleanup.md](trainings-cleanup.md): per-person training expiry, editing trainings in the site, revoke with a reason and undo, above-stage flag on the type | Done (f252d43..phase 3), on `trainings-cleanup` |
| [ui-cleanup.md](ui-cleanup.md): one look across the whole app, based on finance's (tokens, type, buttons, dates, empty values, shared components) | Done (8cad6e4..phase 7), on `claudes-plan` |
| [django-5.2-upgrade.md](django-5.2-upgrade.md): Django 4.2 to 5.2 LTS, every other dependency brought up to date, short dependency lists with a generated lock, then Python 3.14 | Phases 1 to 4 built (4 waits on the first CI run and the deploy); 5a built (code on 3.14, CI on 3.12 and 3.14); 5b waits on RHEL 9 |
| [dead-code-cleanup.md](dead-code-cleanup.md): remove Spotify, the API token flow, `acct`, the workorder wizard back end, the old event search, the Heroku files, and the `pages` app with every file loaded from the public website; later watson | Phases 1, 2, 5 and 6 built; 3 and 7 (deleting the empty `spotify` and `pages` apps) wait for production to migrate; 4 not started |
| [ui-overhaul-2.md](ui-overhaul-2.md): search, go-to pages, shared pager, meeting form and meeting emails | Done (c1a7dc0..f8f7cca) |
| [events-overhaul.md](events-overhaul.md): event kinds, one status, Programs and Groups, crew positions and check-in, frozen prices and documents, scheduled jobs. Security details and production counts are in a private addendum, kept out of git | Phases 1 and 2 built on `events-overhaul` (all but the intake form), waiting for review; its Progress section lists what differs |
| [crew.md](crew.md): crew chiefs with a lead per department, assigned crew and stagehands in place of the overhaul's positions, and who was expected against who came | All four phases built on `crew-redesign`, waiting for review; reopens events-overhaul 1.5 |
| [events-overhaul-dependencies.md](events-overhaul-dependencies.md): what finance needs from the events models, and what a rewrite would break | Reference for events-overhaul |
| [ui-overhaul.md](ui-overhaul.md): app shell, navigation, Home, one event list, event page | Done |
| [bootstrap5.md](bootstrap5.md): the whole app on Bootstrap 5.3.9, plus dark mode | Done |
| [finance-overrides.md](finance-overrides.md): checks that can be saved past with a reason, and ways through the fixed rules | Done |

Plans never hold real club data (names, amounts, PO or invoice numbers). The repository is public.
