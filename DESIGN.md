---
name: LNLDB
description: The working database of WPI's Lens and Lights. Dense, quiet and consistent, with colour kept for meaning.
colors:
  text: "#323f4b"
  text-soft: "#52606d"
  muted: "#616e7c"
  faint: "#9aa5b1"
  emphasis: "#1f2933"
  surface: "#ffffff"
  surface-faint: "#fafbfc"
  surface-soft: "#f5f7fa"
  surface-tint: "#eef1f4"
  border-soft: "#eceff1"
  border: "#dfe3e8"
  border-strong: "#cbd2d9"
  button-bg: "#e9edf1"
  button-border: "#bcc5ce"
  action-blue: "#0d6efd"
  production-blue: "#31708f"
  production-blue-bg: "#e8f2f8"
  production-blue-border: "#d7e5ee"
  projection-purple: "#6f42c1"
  projection-purple-bg: "#f3effa"
  projection-purple-border: "#e3d9f5"
  ok: "#3c763d"
  ok-bg: "#e9f5e9"
  warn: "#7d6330"
  warn-bg: "#fcf3d9"
  alert: "#a94442"
  alert-bg: "#fdeceb"
  lnl-yellow: "#ffe303"
  navbar-black: "#1c1c1c"
typography:
  title:
    fontSize: "1.4286rem"
    fontWeight: 600
    lineHeight: 1.3
  section:
    fontSize: "1.1429rem"
    fontWeight: 600
    lineHeight: 1.3
  panel:
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontSize: "0.9286rem"
    fontWeight: 400
    lineHeight: 1.5
  caption:
    fontSize: "0.8571rem"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontSize: "0.7857rem"
    fontWeight: 600
    letterSpacing: "0.4px"
rounded:
  sm: "2px"
  md: "3px"
  lg: "4px"
  xl: "6px"
components:
  button-primary:
    backgroundColor: "{colors.action-blue}"
    textColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
    height: "30px"
  button-secondary:
    backgroundColor: "{colors.button-bg}"
    textColor: "{colors.emphasis}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
    height: "30px"
  partition-event:
    backgroundColor: "{colors.production-blue}"
    textColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
  partition-projection:
    backgroundColor: "{colors.projection-purple}"
    textColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
  tag-projection:
    backgroundColor: "{colors.projection-purple-bg}"
    textColor: "{colors.projection-purple}"
    rounded: "{rounded.md}"
    padding: "1px 7px"
  row-projection-bar:
    backgroundColor: "{colors.projection-purple}"
    width: "3px"
---

# Design System: LNLDB

This file says what the site should look like and why. Read it before any change to a page. `docs/develop/front-end.rst` says how: which class, template tag or partial draws each piece. The values live in `static/css/lnl-theme.css`; if a value here disagrees with that file, the file is right and this one needs correcting.

## Overview

LNLDB is a working tool. Officers open it many times a day to find an event, a person or a line of money, change one thing and leave. Finance set the look and the rest of the site follows it: dense tables, small type, flat panels, thin borders and very little colour.

**Key characteristics:**

- Colour always means something. A page with nothing to say in colour is grey, white and blue links.
- One mark per meaning, the same on every page. A person who learns it in finance can read it in events.
- Every page works in light and dark mode.
- Navigation, headers, tables, tags and buttons are shared pieces. A page does not draw its own version.

## Colors

The hex values above are light mode. Dark mode has its own value for every token, in the `[data-bs-theme="dark"]` block of `lnl-theme.css`.

### The two sides

LNL's work has two sides, and university rules keep their money apart. Each has one colour, everywhere on the site.

| Side | Colour | Token | Light | Dark |
|---|---|---|---|---|
| Event Production | Blue | `--lnl-production` | #31708f | #7cbbe0 |
| Projection | Purple | `--lnl-projection` | #6f42c1 | #c3aef0 |

Each has a `-bg` and a `-border` token for tints. Words on the solid colour use `--lnl-on-partition`: white in light mode and near-black in dark mode, where the two colours are pale.

There are three ways to show a side, and no others:

1. **The switch** (`lnl-partition`) chooses a side: *All*, *Event Production*, *Projection*, in that order and in those words. The chosen side is solid in its colour. *All* is grey, because it is neither side.
2. **The bar** (`lnl-row-projection`) marks a Projection row in a list: 3px of purple down its left edge, with no fill. The row keeps its stripe.
3. **The tag** (`lnl-tag lnl-tag-projection`; `fin-tag is-projection` in finance) says *Projection* where there is no row to mark, such as an event's page header, or beside the bar where a page already names the side.

**The Unmarked Default Rule.** Event Production is most of what LNL does, so its rows carry no bar and no tag. Blue shows only on the switch. Marking every row would hide the ones that differ.

**The Purple Is Taken Rule.** Purple means Projection and nothing else. Don't use it for decoration, a link, a status or a new feature.

What counts as Projection depends on the record:

- **An event** is marked if any projection service is booked on it, even beside lighting or sound. The event list's *Projection* choice shows exactly the marked events. *Event Production* leaves out events that are only projection, so an event with both is on both lists.
- **A record of money** (an entry, a funding request, a budget line, a project) is marked if it is counted on the Projection side (`is_projection`).

On a calendar the fill is the event's status, so projection is the same purple bar on the left of the event, named in the key under the calendar.

Two places keep other colours on purpose. The service mix chart uses chart colours that officers set in the admin. A card in finance's queue has a green or red left edge for money in or out, so its account tag shows the side instead.

### Other colours

- **Action blue** (#0d6efd, Bootstrap's primary): links and the one main button of a group. It is not Event Production's blue.
- **Accent** (`--lnl-accent`): information, a selected row, "waiting" statuses. It has the same value as Event Production's blue. Use the `--lnl-production` name when the colour means the side, so either can change without the other.
- **Green, amber, red** (`--lnl-ok`, `--lnl-warn`, `--lnl-alert`): done or paid, needs attention, wrong or overdue. Each has `-bg` and `-border`.
- **LNL yellow** (#ffe303) on black (#1c1c1c): the navbar and the underline of the open tab. Nowhere else in the members' pages.
- **Neutrals:** `--lnl-text`, `--lnl-text-soft` and `--lnl-muted` for words, `--lnl-surface` to `--lnl-surface-tint` for backgrounds. `--lnl-faint` is for marks that say nothing on their own and never for words.

**The Contrast Rule.** Any colour that carries words is at least 4.5:1 against what it sits on, in both modes.

**The Never Colour Alone Rule.** A colour always comes with a word, for people who can't see it. The bar comes with the word *Projection*, hidden for screen readers where the page doesn't already show it.

## Typography

One family, the reader's system font (Bootstrap's stack). `1rem` is 14px. Six sizes, so a size says what a thing is:

- **Title** (20px, `--lnl-fs-title`): the page's `h1`.
- **Section** (16px, `--lnl-fs-section`): a section of the page.
- **Panel** (14px, `--lnl-fs-panel`): a card's title or a heading inside a section.
- **Body** (13px, `--lnl-fs-body`): sentences, tables, forms and menus.
- **Caption** (12px, `--lnl-fs-caption`): help text, notes and buttons.
- **Label** (11px, `--lnl-fs-label`): column names and field labels, in small capitals.

A stat tile's figure is 19px inside a panel and 22px on the page. Figures line up in columns (tabular numerals).

Headings, buttons and labels are in sentence case. Names keep their capitals: LNL, SGA, Workday, Event Production, Projection.

## Layout

Every members' page has the same frame: the navbar of areas, the open area's tabs, sometimes a row of views, then the page header with its title on the left and its actions on the right. The tab row is for going somewhere. The page header is for doing something.

Filters sit in one grey bar above the list they change. Lists are tables or row lists at full width. A page that is one form is kept narrow enough to read.

Below 768px the event list becomes a stack of labelled lines. Tabs and views scroll sideways and never wrap.

## Elevation & Depth

The site is flat. Panels are told apart by a 1px border and a slightly different background. Only things that float over the page (menus, dialogs, tooltips) have a shadow, and it is Bootstrap's.

## Shapes

Corners are nearly square: 3px on buttons, boxes and tags. The one round shape is the pill on the open view.

## Components

- **Buttons:** blue for the one main action of a group, soft grey for any other, a link for quiet ones, a red link for removing, and solid red only on the last step of a delete. The grey one has a fill, a border and full-strength semibold words, never an empty outline, which looks thin and unfinished. Size comes from where the button sits: 30px, or 24px in a table row, a list row, a card heading or an alert.
- **Tables and row lists:** column names in small capitals on a grey band, and every second row lightly tinted. Filling a whole row with colour is for a problem (an expired or delinquent record), never for a category.
- **Tags:** small, square and tinted by meaning. The event status label has the same shape.
- **The partition switch, the Projection bar and the Projection tag:** see *The two sides*.
- **Removing a row:** an X at its end, never a box to tick.
- **Empty values:** a grey dash for nothing here. Never `None` or `N/A`.

## Do's and Don'ts

### Do:

- **Do** use the `--lnl-*` tokens or Bootstrap's variables for every colour.
- **Do** use the shared piece, and extend it for everyone if it falls short.
- **Do** mark Projection in any new list of events or money, with the bar.
- **Do** look at the page in light and dark mode, and at phone width, before calling it done.
- **Do** update this file in the same change when a rule here changes.

### Don't:

- **Don't** write a hex colour in a template, or in any stylesheet but `lnl-theme.css`.
- **Don't** replace the purple bar with a tinted row. It was tried: a design checker objected to side bars, the rows were filled with purple instead, and the maintainer asked for the bar back because it is quieter and easier to read. The bar is the rule, and a checker that flags it is wrong here.
- **Don't** use a coloured side bar for anything else, or put two on one row.
- **Don't** use other words for the two sides in a filter, such as *Include* or *Leave out*.
- **Don't** add green or amber buttons, shadows on panels, gradients, or colour for decoration.
