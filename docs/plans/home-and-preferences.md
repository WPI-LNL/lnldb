# Home and preferences

Status: Phase 1 built, waiting for review. Branch `home-quicklinks` (worktree `.claude/worktrees/home-quicklinks`), off `claudes-plan` at 0e4ef4e.

## What was asked

1. Quick links on Home: editable in the Django admin instead of written into the template, each link shown to chosen groups, and nicer to look at, with colour.
2. Preferences: more useful, in the app's current look, without what duplicates something else (the theme setting, which the top bar's switch already does).
3. Home: think about how to make it more useful.

## Decisions

- **Quick links are a model, `data.QuickLink`,** edited in the admin: name, address, Bootstrap icon, colour, order, on/off, groups. `data` holds what the whole site shares, and Home's links are site-wide. (User's choice.)
- **Who sees a link:** the groups it lists; no groups means every LNL member. People outside LNL (clients) never see quick links. (User's choice.)
- **Look:** a row of tiles under the greeting, each with its icon on a chip in the link's own colour. They are what people open most, so they come first on the page. (User's choice.)
- **Colour is any hex colour**, picked with the browser's colour picker in the admin. The tile draws it as a tint behind the icon and mixes it toward the text colour for the icon itself, so a dark colour still reads in dark mode and a light one in light mode. A fixed palette would be a hardcoded vocabulary.
- **An address is a full `https://` link or a path on the LNLDB** (`/db/...`). Outside links open in a new tab and carry the small arrow; the LNLDB's own pages open in place.
- **An "Edit" link** beside the Quick links heading, only for people with `data.change_quicklink`, opens the admin list. (User's choice.)
- **The links that were in the template are seeded** by migration 0011: Wiki, SharePoint, Exec SharePoint (Officer only), Slack, Snipe-IT. If the Officer group doesn't exist, Exec SharePoint is seeded switched off rather than shown to everyone.
- **Home sections become admin-controlled** (Phase 2): each section can be switched on or off, put in order and limited to groups; a section still also needs the permission its page checks. (User's choice.)
- **New Home sections** (Phase 2): next meeting, check-in on every screen size while an event is on, hours this term. (User's choice.)
- **Preferences** (Phase 3): on the normal app layout; theme field removed from the form; accordions replaced by one table with a row per notification and Email and Slack columns; saving stays on the page. The theme column stays in the database. (User's choice.)

## Phases

1. **Quick links.** Model, admin, seed migration, Home tiles, Edit link, tests, docs.
2. **Home sections.** `data.HomeSection` (key, on/off, order, groups), seeded with today's sections; `events/home.py` reads it. New sections: next meeting, check-in, hours this term.
3. **Preferences.** Page rebuilt as described above; tests and help page.

## Progress

- 2026-12-09: plan written. Phase 1 built: `data.QuickLink`, migration `data/0011_quicklink.py` (model and seed in one, reverse removes both), admin with colour picker, tiles on Home, Edit link, tests in `data/tests/test_quick_links.py`, reference and help docs updated. Migration checked forward, back and forward on a SQLite copy of the dev database and on a fresh MariaDB 10.5 database (where no Officer group exists yet, so Exec SharePoint is seeded switched off, as intended).
- Follow-up: `docs/_static/img/home-annotated.png` still shows the links in the side column. Retake it with invented data when Home settles (after Phase 2).
