# LNLDB UI/UX overhaul, part 1: layout and navigation

Branch: `ui-overhaul` (from `bootstrap-update`). Brief approved 2026-12-09. Status: **done**, committed as 095e499..a7ea179.

## Who it serves
Crew and crew chiefs, officers and the Treasurer, at a laptop doing routine club work; phones must still work. Operate mode: success means finding the page and finishing the job fast. Clients keep their workorder and bill pages but are not the design target.

## Success
- Anyone gets to their usual task in one or two clicks from Home.
- Nobody has to know which of 11 lists an event is in.
- Every area works the same way, so learning one teaches the rest.
- Records stay exactly as they are: no change to how events, bills or money are stored or worded.

## Decisions (user, 2026-12-09)
- Projection (projectionists, PIT training, bulk movies) goes under **People**. Reversed 2026-12-10: it is its own area again, after Equipment, where the old menu had it. The club's projectionists look for it in the top bar, and that matters more than saving one entry. It holds Movies (a new list of events with projection), Projectionists and PIT training.
- Clients is a **tab under Events**, not its own area.
- Claude decides everything else; the user asked for as few questions as possible.
- Claude's calls: Home panels by permission (same rule as today's menus); the area/tab map lives in one Python module (`data/navigation.py`) read by a context processor, so menus, tab rows and Home share one source of truth and one permission rule.

## Top bar
Home · Events · People · Meetings · Equipment · Projection · Finance; search, colour mode and an account menu (profile, preferences, office hours, admin, log out) on the right. An area shows only if the user can open at least one of its tabs.

## Phases (each reviewed before the next)
1. App shell: top bar, tab row per area (with a "views" row for list families), shared page header partial, footer; every page mapped to an area; nothing unreachable.
2. Home ("my work").
3. Events: one list with status/date/"needs a chief" filters in the URL, calendar as a toggle; the 11 old URLs redirect.
4. Event page: smaller header with status and next step; quieter actions.
5. People, Meetings, Equipment, Clients onto the shared list/detail/form patterns.
6. Finance adapts to the shared shell; its own standards stay.

Out of scope: new visual look, public pages, emails, PDFs, data or wording rules.

## States to design for
New member with nothing to do; officer with dozens of items; empty filter result; 10 to 500+ events; users without a permission; every page at phone width.

## Layout intent
Full-width content; tables stay the main record view; filters in the URL; on phones the top bar becomes a menu button and tab rows scroll sideways.

## UX rules and why (every choice intentional; user asked 2026-12-09)
- **Area order** Home · Events · People · Meetings · Equipment · Projection · Finance: by how often the most people need it. Everyone has events; fewer people run meetings or equipment; only a few touch money.
- **An area appears only if you can open one of its tabs.** A crew member is not shown six doors they cannot open; the bar is short for the people who use the least.
- **Clicking an area opens its first tab you may see**, and tabs are ordered so the first is the everyday one (Events → the Upcoming list; People → Active members). The landing page is the most common reason to come.
- **Who owns what on a page:** the tab row owns moving between sibling pages and the area's main "make a new one" action; the page header owns actions on what's on the page (PDF select, Edit). A page never repeats a tab-row link as a button (the old "Calendar", "View All" buttons are removed).
- **One main action per tab, labelled with the thing it makes** (Add event, Add client, Add workshop, Add user, Record training, New meeting). On the Clients tab the action is about clients, not events: a tab's own action replaces the area's. Surveys and Finance have none in the bar: their actions belong to specific pages.
- **Event views are grouped by job**: "Coming up" (Upcoming, Needs a chief: what crew and chiefs check), "By stage" (Pre-request → Prospective → Incoming → Confirmed → Open → Pending review → Closed, left to right, the event's life; officers' and billing work), then All (archive). Upcoming is the default because "what's on soon" is the most common question.
- **List / Calendar is a toggle on the same list**, not a separate menu entry per list; switching list keeps you in the mode you were in.
- **Record pages (one event, one member) show their tab but not the list row**: you are on a record, not choosing a list; the row would be noise.
- **Search stays on events.** Events are what people look up; the Watson "search everything" view has no permission check (TODO in data/views.py), so wiring it to the bar would show records to people who can't otherwise see them.
- **Account menu** holds things about you (profile, preferences, office hours for officers, admin site for staff, log out), so the area bar is only about club work.
- **Phones:** areas fold behind the menu button; tab and view rows stay one line and scroll sideways, so content starts near the top; List/Calendar shrink to icons with labels kept for screen readers.
- **Finance's own tab links moved into the shell's tab row** (its filter bar stays): one tab row everywhere. Finance remembers the year/partition in the session, so plain tab links keep the filter.

## Progress
- 2026-12-09 (built in one long session, with a list of questions for the maintainer at the end):
  - Phase 1 done: shell, tab rows, views row, page header, footer; Finance's own tab links folded into the shell; Finance area actions Import Workday export / Add encumbrance (import-only users had no other way in). Tests: data/tests/test_navigation.py.
  - Phase 2 done: Home = events/home.py (sections by permission) + site_tmpl/admin.html. Tests: events/tests/test_home.py.
  - Phase 3 done: /db/events/?status=&from=&to=&view=calendar&projection= (events.views.list.event_list); old 20 list/calendar URLs redirect (302) keeping their query; date cookie no longer consulted; filter bar visible; sort/pager keep filters; empty state. Tests: OneEventListTests.
  - Phase 4 done: event page header (title + status label + date/location/client line + next-step sentence from events/progress.py; one primary lifecycle button, Edit, More menu).
  - Phase 5 under way: users.html, orgs.html, meeting_list.html on shared patterns + quick-find (static/js/lnl.js data-lnl-find).
  - Permission alignment: shell items now ask for what each page checks (events.view_events not view_event; review_event for Pending review; view_member / view_user; members.view_training).
  - Bug fixed on the way: meeting list attendance count was always blank (annotation typo).
  - Phase 5 continued: 53 pages moved onto lnl-page-head by a one-off script; per-event forms get "← event" back link (falls back to plain text when a view passes only the name); member/client/meeting/event/equipment detail headers; jumbotron.html draws the shared header; form_crispy* wrappers + .lnl-form-page width; loud btn-lg buttons quieted and relabelled (Edit crew chiefs, Write report / Edit report, Delete / Keep it...); projectionist views row (By PIT, Simple list | Request training...), Add projectionist action.
  - Docs: docs/develop/front-end.rst (app shell, page headers, event list); 13 help pages updated to new navigation paths; Home's link box keeps the name "Quick links".
  - Verified: full suite = only the 9 known failures; all 222 known pages load (only known 501 Snipe-IT offline + 500 mdm:edit); light/dark/phone screenshots checked.
- User answers (2026-12-09 morning): don't commit yet; leave the 1,946 never-closed events as they are; calendars now check events.view_events like their lists (done); search secured and wired to the top bar (done: data.views.search, a section per record type, each gated by the permission its page checks; Watson no longer used by the view).
- Open, for the user (superseded by the answers above): commit + split; 1,946 approved events never closed (since 2016) make Open useless; calendar views for incoming/confirmed check events.view_event while their lists check view_events; Watson search has no permission check; help screenshot docs/_static/img/home-annotated.png is out of date (needs invented data).
- Follow-ups (no input needed): phone-friendly event list rows; inventory legacy pages (view_all/type/item) still old inner layout; the new visual look is a later phase.
- Earlier 2026-12-09: Phase 1 under way: `data/navigation.py` (map + context processor `data.navigation.shell`), `admin.nav.html` rewritten, `base_page.html`, shell/page-head/footer CSS in lnl-theme.css; events list and training pages use the page header.
