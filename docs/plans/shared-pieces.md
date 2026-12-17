# One copy of each shared piece

Status: **done**: all four steps built on `claudes-plan`, reviewed by the maintainer 2026-12-16.

## Goal

A new page matches the rest of the site without its author copying anything, and the tests notice when it doesn't. An audit on 2026-12-10 found that the site's look was documented and mostly shared, with these gaps: 54 templates each wrote out the page header, finance kept its own panel, tile, table, tag and utilities under `fin-*` names (a leftover of the order the apps were built in), all 72 of finance's font sizes were in px, and no test noticed a written colour or a missing header.

## Decisions

- **The header is blocks in `base_admin.html`, not an include or a tag.** Finance had done it this way in `base_titled.html` and it held up. Blocks let a page put buttons, permission checks and forms in its header, and a page that has nothing to say leaves the block out. `base_titled.html` is gone: finance's pages extend `base_finance.html` and fill in the same blocks as everyone.
- **A panel is Bootstrap's `card`.** The theme already drew it as finance's panel, so a separate `lnl-panel` (planned in `ui-cleanup.md`) would have been a second name for one thing.
- **The shared tag and tile won where the two had drifted,** except the tile's padding, where finance's was kept because finance has most of the tiles. Finance's utilities (`fin-mt-8`, `fin-nowrap`) became Bootstrap's, which differ by 2px at most.
- **The `--fin-*` colour names are gone.** They were aliases kept so finance's stylesheet could stay untouched during the cleanup.
- **`fin-*` names that are left are finance's alone:** the queue, the burndown, the bulk bar, the import panel and so on.
- **The tests allow no exceptions in the members' pages.** The few colours still written outside the tokens were given names instead of being listed as allowed.
- **Emails and PDFs keep their own styles.** They can't read the site's. `DESIGN.md` now says which base each one starts from.

## Steps

1. The page header, once, in `base_admin.html`. Built.
2. Finance onto the shared pieces, colours and type scale. Built.
3. Tests for a written colour, a px size, a hand-made or missing header, and finance's old classes coming back. Built.
4. `AGENTS.md`, and *Emails and PDFs* in `DESIGN.md`. Built.

## Progress

- Every page that could be opened (90) was photographed before and after each step, in light mode at 1400px, then checked at phone width and in dark mode. What changed on purpose: the header's line runs the full width on the few pages that kept it inside a column, the client survey sits in the site's form width, finance's tags are 2px shorter so its tables are slightly denser, and red and green figures in tiles use the shades tables already used (3.2:1 before in dark mode).

- Afterwards, the two things first left for later:
  - **Form pages.** `form_crispy_cbv.html` and `form_crispy_meetings.html` are gone into `form_crispy.html`, and the event and approval forms share `form_crispy_tabs.html`. The meeting notices and attachments now sit in the site's form width. The survey, bill payment, projectionist and public forms and the list of added movies keep their own templates: they are different pages whose names happen to match.
  - **Sideways scrolling on a phone.** Words for screen readers hung outside the box the table scrolls in and stretched the page. The box is positioned now, for every table. `mywo.html` also stacks like the event list.
  - **Phone numbers.** The cleanup had deleted the script that formatted them on the client forms, while the pages still asked for it. It is not back as it was: it rewrote the number as soon as a form opened, which saved an empty one as "(" and broke up extensions. `data-lnl-phone` in `lnl.js` tidies only a full US number, after it is typed. A test now fails when a template names a static file that isn't there.
