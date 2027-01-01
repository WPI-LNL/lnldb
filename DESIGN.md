---
name: LNLDB
description: The working database of WPI's Lens and Lights. Dense, quiet and consistent, with color kept for meaning.
colors:
  text: "#323f4b"
  text-soft: "#52606d"
  muted: "#5d6a78"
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
  edit: "#0a58ca"
  edit-bg: "#e7f0ff"
  edit-border: "#a9c9fb"
  main-gold: "#f2d04b"
  main-gold-edge: "#a88a1c"
  on-main: "#1c1c1c"
  link-blue: "#0d6efd"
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
  lnl-yellow: "#fff204"
  navbar-black: "#1c1c1c"
typography:
  record:
    fontSize: "1.8571rem"
    fontWeight: 600
    lineHeight: 1.25
  title:
    fontSize: "1.4286rem"
    fontWeight: 600
    lineHeight: 1.25
  section:
    fontSize: "1.1429rem"
    fontWeight: 600
    lineHeight: 1.3
  panel:
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.5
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
spacing:
  section: "1.75rem"
  block: "1rem"
  heading: ".5rem"
  form-buttons: ".5rem"
components:
  button-primary:
    backgroundColor: "{colors.main-gold}"
    textColor: "{colors.on-main}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
    height: "30px"
  button-secondary:
    backgroundColor: "{colors.button-bg}"
    textColor: "{colors.emphasis}"
    rounded: "{rounded.md}"
    padding: "5px 10px"
    height: "30px"
  button-edit:
    backgroundColor: "{colors.edit-bg}"
    textColor: "{colors.edit}"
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

This file says what the site should look like and why, and what an email or a PDF from it looks like. Read it before any change to a page. `docs/develop/front-end.rst` says how: which class, template tag or partial draws each piece. The values live in `static/css/lnl-theme.css`; if a value here disagrees with that file, the file is right and this one needs correcting.

## Overview

LNLDB is a working tool. Officers open it many times a day to find an event, a person or a line of money, change one thing and leave. Finance set the look and the rest of the site follows it: dense tables, small type, flat panels, thin borders and very little color.

**Key characteristics:**

- Color always means something. A page with nothing to say in color is gray, white and blue links.
- One mark per meaning, the same on every page. A person who learns it in finance can read it in events.
- Every page works in light and dark mode. The new member welcome is dark only, and the page for a failed site (500) is light only, because it runs no script.
- Navigation, headers, tables, tags and buttons are shared pieces. A page does not draw its own version.

## Colors

The hex values above are light mode. Dark mode's values are in the `[data-bs-theme="dark"]` block of `lnl-theme.css`. A token that isn't there (the navbar, the yellow, most chart colors, a calendar's statuses) is the same in both.

### The two sides

LNL's work has two sides, and university rules keep their money apart. Each has one color, everywhere on the site.

| Side | Color | Token | Light | Dark |
|---|---|---|---|---|
| Event Production | Blue | `--lnl-production` | #31708f | #7cbbe0 |
| Projection | Purple | `--lnl-projection` | #6f42c1 | #c3aef0 |

Projection's tints are `--lnl-projection-bg` and `-border`. Event Production's are the accent's, `--lnl-accent-soft` and `-border`, since the two share a value. Words on the solid color use `--lnl-on-partition`: white in light mode and near-black in dark mode, where the two colors are pale.

There are three ways to show a side, and no others:

1. **The switch** (`lnl-partition`) chooses a side: *All*, *Event Production*, *Projection*, in that order and in those words. The chosen side is solid in its color. *All* is gray, because it is neither side.
2. **The bar** (`lnl-row-projection`) marks a Projection row in a list: 3px of purple down its left edge, with no fill. The row keeps its stripe.
3. **The tag** (`lnl-tag lnl-tag-projection`) says *Projection* where there is no row to mark, such as an event's page header, or beside the bar where a page already names the side.

**The Unmarked Default Rule.** Event Production is most of what LNL does, so its rows carry no bar and no tag. Blue shows only on the switch. Marking every row would hide the ones that differ.

**The Purple Is Taken Rule.** Purple means Projection and nothing else. Don't use it for decoration, a link, a status or a new feature.

What counts as Projection depends on the record:

- **An event** is marked if it is a film (its kind), whatever services it books. A projection service on any other event, such as a film on the quad run as an Event, doesn't mark it, and neither does crew from the Projection department. A film showing's nights may be of any kind, so the list of showings has no bars. The event list's *Projection* choice shows exactly the marked events and *Event Production* the rest, so every event is on one side.
- **A record of money** (an entry, a funding request, a budget line, a project) is marked if it is counted on the Projection side (`is_projection`).

On a calendar the fill is the event's status, so projection is a purple bar on the left of the event too, 4px wide with a hairline of the page beside it so the two colors don't touch. It is named by the partition switch in the Events menu, and in the key under the public calendar.

The Analytics charts take their series colors from the `--lnl-chart-*` tokens in a fixed order (`analytics.charts.COLORS`), starting as finance's charts do (blue, orange, green, red) and ending on brown, the dullest. Red is never first, because finance uses it for money out. The parts of a stacked bar have a hairline of the page between them, as the slices of finance's ring do, and a chart has lines only across its figures, with room between the figures on an axis, so a short chart has fewer lines and not crowded ones. A chart stays where it is when a menu changes what it counts: its side, its legend and the line under it keep a least size (`analytics.js`), and so do the names under a chart with a *Per* menu, so only a change of how many rows it lists moves it. A chart of more than 36 columns (ten years of months) is the exception: it is drawn taller, and names only every few of them, flat. A name down the side is never cut where it can be whole: a bar's gets one line as long as its card can spare, and a heatmap's a second line. `--lnl-chart-5` is never one of them, because it reads as purple beside a film's series, which is `--lnl-projection`. Gray (`--lnl-chart-quiet`, darker on a dark page) means last year, or something that can't be placed: *Not classified*, *No term*, *Nothing booked*, hours under no department. Events still to come are faint, nearer the page than what has happened: `--lnl-chart-booked`, and `--lnl-chart-unsure` for the ones not confirmed yet. A heatmap takes shades of one blue, `--lnl-heat-0` to `-5`, which run from pale to dark on a light page and from dark to light on a dark one. Bands that are a scale and are stacked in one bar (how far ahead people ask, how the work is shared) take those shades too, the weakest for the least, so they read as a scale, and the hairline between the parts keeps two near shades apart on a dark page (the maintainer, 2026-12-31, in place of the series colors chosen on 2026-12-29). Groups that overlap over time (services booked) are a heatmap, a row for each, and never a line for each. Every heatmap's cells are the same height, and at most 160 pixels wide.

Some places keep other colors on purpose. Service categories, spend categories and quick links take colors that officers set in the admin. Finance's own charts have a palette in Python (`finance/calculators.py`), with no purple in it. The survey charts (`events/charts.py`) write out the first six of the colors Analytics uses, in the same order. A card in finance's queue has a green or red left edge for money in or out, so its account tag shows the side instead.

The admin is Django's own templates in the site's shapes: the same black bar, page titles, buttons, boxes, tables and pager, and one choice of light or dark for both. The colors are Django's variables, set in `site_tmpl/admin/base_site.html` for light and dark (change one there when its token changes), and the shapes are in `static/css/admin.css`. It loads neither Bootstrap nor `lnl-theme.css`, which would fight Django's sheets. Its forms and lists keep Django's ways: the order of its Save buttons, its date box, lists that scroll sideways on a phone, and an event list whose Kind column says *Film* in place of the bar.

**The admin always says it is the admin.** Its black bar has an amber *Admin* tag beside LNLDB and *Be careful: it's easy to break things here.*, in place of the site's areas, which the admin leaves out (*View site* goes back). Nothing else on the site has an amber tag in the bar, so don't give a members' page one. It is a warning and not a barrier: officers are trusted there.

On its front page, *Shortcuts* is a row of buttons over the sections and not a panel like them, because its lists are in the sections too. A short list of what is used most looks different from the places things live.

**Working as someone else is just as loud.** A striped yellow bar stays along the foot of every page until the officer stops, the same in both modes, so nobody forgets whose account they are in.

### Other colors

- **Main gold** (`--lnl-main`, #f2d04b, and a stronger #ffd21f in dark mode), under near-black words (`--lnl-on-main`): the one main button of a group, and what is ticked, picked or the page you are on. On white its darker edge (`--lnl-main-edge`) is what shows it. It is never words, a link or a tint behind a row: gold words can't be read on white, and a gold tint reads as an amber warning.
- **Link blue** (#0d6efd, Bootstrap's link): links. It is not Event Production's blue. Its tint (`--lnl-edit`, with `-bg` and `-border`) is the Edit button.
- **Accent** (`--lnl-accent`): information, a selected row, "waiting" statuses. It has the same value as Event Production's blue. Use the `--lnl-production` name when the color means the side, so either can change without the other.
- **Green, amber, red** (`--lnl-ok`, `--lnl-warn`, `--lnl-alert`): done or paid, needs attention, wrong or overdue. Each has `-bg` and `-border`.
- **LNL yellow** (`--lnl-yellow`, #fff204, the one yellow of the site and its emails) on near-black (`--lnl-navbar`, #1c1c1c): the navbar and the underline of the open tab. Nowhere else in the members' pages. *Get started* on the black welcome screen is the one button in it; every other main button is the calmer gold, because the yellow glares on white. The GBM slides, which are pictures, are in the same two colors. The underline is a darker gold in light mode (`--lnl-tab-line`), where the yellow can't be seen on white.
- **Highlight** (`--lnl-highlight-bg`, a pale yellow): the row a link jumped to, and selected text. A calendar shades today, and search the words it found, in a similar tint. It says *look here* and nothing about the record.
- **The keyboard's focus** is one solid outline on everything that can be pressed (`--lnl-focus`): the links' blue, and yellow on the black bar. Never a faint halo.
- **Neutrals:** `--lnl-text`, `--lnl-text-soft` and `--lnl-muted` for words, `--lnl-surface` to `--lnl-surface-tint` for backgrounds. `--lnl-faint` is for marks that say nothing on their own and never for words.

**The Contrast Rule.** Any color that carries words is at least 4.5:1 against what it sits on, in both modes.

**The Never Color Alone Rule.** A color always comes with a word, for people who can't see it. The bar comes with the word *Projection*, hidden for screen readers where the page doesn't already show it.

## Typography

One family, the reader's system font (Bootstrap's stack). `1rem` is 14px. Seven sizes, so a size says what a thing is:

- **Record** (26px, `--lnl-fs-record`): the name of an event, at the top of its own page. Officers move between events all day, so the name is the first thing to read. Other members' pages keep the title size. A full-screen page that says one thing (an error, maintenance, the welcome) uses this size too.
- **Title** (20px, `--lnl-fs-title`): the page's `h1`.
- **Section** (16px, `--lnl-fs-section`): a section of the page.
- **Panel** (14px, `--lnl-fs-panel`): a card's title or a heading inside a section.
- **Body** (13px, `--lnl-fs-body`): sentences, tables, forms and menus.
- **Caption** (12px, `--lnl-fs-caption`): help text, notes and buttons.
- **Label** (11px, `--lnl-fs-label`): column names, a filter's label and a stat tile's label, in small capitals, and tags and counts, in ordinary letters. A form's own labels are body size, bold and in sentence case, above their box, and the labels of a table of facts are body size and quiet.

A stat tile's figure is 19px inside a panel and 22px on the page. Figures line up in columns (tabular numerals).

The pixel sizes above are for a reader who has changed nothing. In the stylesheets a size is a `--lnl-fs-*` token or in rem, never px, so the whole site grows for someone who has set a larger default font.

Headings, buttons and labels are in sentence case. Names keep their capitals: LNL, SGA, Workday, Event Production, Projection.

### Words on a page

Status lines, tags and empty states are the fewest true words: *No crew yet*, not a sentence about what crew are and how to add them. The line under a title gives facts about the record (*Sun, Jun 9, 2019 · Alden Hall*, after the status on the steps of an event), never what the page is for and nothing the way back or the title just said; what someone has to do or know first is a short gray paragraph at the top of the page. An error names the problem and what to do about it, and blames nobody. *CC* is fine for members. One thing has one name: an event has a *location*, a *requester* and a *payer*, and a list of people with no one in it says *Nobody*. What people add to an event or a meeting is a *file*, never an attachment, which is only what comes with an email. A warning keeps its consequence, however short it gets, and pages for clients and the public may be friendlier.

**A page's title is the words of the button that opens it** (*Edit crew*, *Add event*), without the record's name when the way back above it says which. A delete page asks its question (*Delete this meeting?*), and a record that is only its form has the record's name. The browser's title has no way back beside it, so it does say which: *Edit crew | Example Concert | Lens and Lights at WPI*, page first, then the record or the area.

**The same act has the same word.** *Add* makes something new, on the button that opens the form, in its title and on the button that saves it, never *New* or *Create* (*Add event* there, *Add a rental* under a table of lines). *Save changes* saves an edit. *Delete* destroys a record, and *Remove* takes one thing off something that stays. *Decline* turns something down.

## Layout

Every members' page has the same frame: the navbar of areas, the open area's tabs, sometimes a row of views, then the page. The left of the tab row is for going somewhere, and its right end is for doing something. A record, a form or a list under a tab starts with a page header: its title and its facts on the left and its actions on the right.

**The area's button never moves.** The button at the far right of the tab row is for the whole area (*Add event* in Events, *Import Workday export* in Finance) and is in the same place on every tab. The open tab's own buttons come just left of it (*Add client* on Clients, *Download CSV* on the Ledger, *Check in* on My calls). An area with nothing that fits every tab has no button there. The row is one line and never gets taller: where the tabs don't fit beside the buttons, the tab's buttons keep only their icons, then the area's, so each has an icon, and no two in a row have the same one. More than two for one tab go in a menu. **A thin line stands between the two:** left of it a button is for the open tab, right of it for the whole area. It is the only mark, because color already says which button is the main one. It stays when the buttons shrink to icons, and it isn't there when only one of the two kinds is, since there is nothing to tell apart. What narrows a whole area is a strip joined to the tab row and in view as the page scrolls: finance's fiscal year and side, because they hold on every finance page.

**The lit tab is the title, and the page starts right under it.** A page that a tab or a view opens has no header line: not its name again, not a count or the dates it covers. Its first content is the same distance under the tabs (or the views, or finance's strip) on every tab of the site, whether that is a table, a heading, cards, filters or an amber box. The title is kept for screen readers and paper, and so is what a printed list needs. A fact someone acts on goes in the page where they use it (*You're checked in to ...* opens My calls, the size of a long list is in its pager), and one nobody acts on goes nowhere. Home keeps its greeting, which isn't the tab's name, and a record, a form or a list under a tab keeps its title and its facts.

**One gold button at the top of a list or a report.** It is the area's when it has one, with the tab's own in gray beside it, else the tab's first. On a record, a gold button in the header is its next step (*Mark paid*).

A list's filters are the first thing on its page, right under the tabs or its title, over a thin line, all in one row, so what the list is and what narrows it read as one block over the table. They are plain controls with no box, each a field label in small capitals beside its box, close together, with more room between one filter and the next; a range of dates is one filter (*From* ... *to* ...). Two or three choices that are always wanted (*Current*, *Ending soon*, *Ended*) are a switch of joined gray buttons, the chosen one darker; more than that is a dropdown. Lists are tables or row lists at full width. Sentences stop at about 75 characters a line, however wide the page is; the small line under a chart may run to 110. A page that is one form is kept narrow enough to read, labels above their boxes; only a table of lines takes the full width. A long form is one page in sections, in the order the person has the answers, never tabs that hide required boxes. When it is long enough to need it, its sections are listed at the left, marking the one on screen and how many boxes in each need fixing, and Save stays at the foot of the screen. Every form in parts is laid out this way (the event form, a client, the Confirm step): tabs are for reading a record, the list at the left for editing one.

**What holds for a whole area has a bar of its own.** A choice that every tab of an area has, and that stays as the reader goes from one tab to the next, stands in a tinted bar joined to the tab row: Finance's fiscal year and side, and Analytics' *Years*, *Building*, *Funding*, partition switch and *More filters*. Only what is on every tab goes there. A filter that is one page's own (*Which events* on Finance's Events, *Service value* or *Count* on an Analytics tab) is under the bar, on the page, even when most tabs have it, so the bar looks the same on every tab and what it holds is known to reach all of them. A page under a tab (a report, a list) has the bar with only the parts that change it, and none when nothing in it does. **One thing is set in one place:** two menus never set the same thing (a period is one filter of a first and a last, not a length and an end), and a menu on a chart changes only that chart. Where a page reads a choice it has no menu for, the bar says so beside what is narrowing the page (*Applied*), as a tag that lets it go. On a wide screen the bar stays in view as the page scrolls.

**Check in and check out are the exception,** because they are used one-handed on a phone at a venue: one narrow column with larger boxes, one button as wide as the screen, no Cancel beside it, and other ways to go as links under it. On a phone Home puts the check-in strip above its greeting for the same reason.

Below 768px most lists become a stack of labeled lines, the name first and then the date, without the lines that have nothing in them (an event with no crew chief still says so). A grid read across (the projectionists by PIT) and a long list of people or clients scanned by name scroll sideways instead, with the first column kept in place. Tabs and views scroll sideways and never wrap.

### Spacing

One gap for each thing, on every page (1rem is 14px). The shared pieces have them already, so a page adds no margin and no line (`<hr>`) of its own between its sections.

| Between | Gap |
|---|---|
| A section and the next | 1.75rem |
| A section's heading and what is under it | .5rem |
| Blocks on a page, and a form's last box and its buttons | 1rem |
| A form's buttons, and those in a section heading | .5rem |
| The page and the edges of the screen | 1.5rem |

A form in parts has .75rem under a heading and a thin line between its sections, and filters sit .75rem under a title because they are part of the header.

## Elevation & Depth

The site is flat. Panels are told apart by a 1px border and a slightly different background. Only things that float over the page have a shadow: menus, dialogs, a picker's list, a calendar, the search box's list and the bar for ticked rows. A tooltip has none, because it is already darker than a light page and lighter than a dark one. A queue card has one under the pointer, and so does the card on the signed-out pages, which sits over a photo.

## Shapes

Corners are nearly square: 3px on buttons, boxes and tags. Home's quick links are the one softer shape. Round is for the pill on the open view, a count beside a tab's name, and marks as small as a dot.

## Motion

Menus, pickers and lists open at once, because people are in the middle of something, and charts are drawn at once. What folds or slides takes a fifth of a second. Only the welcome's fade and the gears of the maintenance page move for show. All of it stops for someone whose device asks for less motion.

## Components

- **Page header:** on a record, a form or a list under a tab: the way back, the title, a line of facts, and this page's own actions on the right, over a thin line as wide as the page. A page that a tab opens has none on screen, and its actions are in the tab row. `base_admin.html` draws both. Only a page with nothing above it has no way back: Search, the public pages, and the survey, which opens from an email.
- **Panels:** a white box with a thin border, for a group of things that belong together. Its heading is a row: the title at the left, and a quiet note, a link or a compact button at the right.
- **Stat tiles:** a label in small capitals, a figure, and a line of context under it. Red and green figures are money out and money in, or a bad and a good result.
- **Buttons:** gold for the one main action of a group (the buttons in the tab row are one group, and so is each row of a list of things owed), soft blue for changing what is on the page (*Edit*, *Edit schedule*, *Add report*), soft gray for any other, and a link for quiet ones. Red has three strengths: a link removes one thing from a list, a tinted button turns something down (*Decline*, *Revoke*), on the page that finishes it too, and solid is the last step of canceling an event, deleting or removing. Edit has a pencil in a page header or a section heading, and none in a row. The gray one has a fill, a border and full-strength semibold words, never an empty outline, which looks thin and unfinished. A button says what it does (*Save changes*, *Send*, *Mark as reviewed*, *Add the films*), never a bare *Submit*, *Update* or *OK*. The button that applies a filter says *Show*, unless another word fits better for a reason, as *Find* does where the page looks for something to add. Size comes from where the button sits: 30px, or 24px in a table row, a list row, a card heading, a section heading or an alert. On a touch screen those are 44px and 38px, big enough for a thumb, and a button in the tab row is 38px too, so the row stays short.
- **A form's foot:** the main button first, at the left, then Cancel in gray, then a quiet Delete or Remove. No line over it, except on a long form, where the foot stays at the bottom of the screen and the line parts it from the form going under it. Where *Cancel* could mean two things, the way out says what it keeps (*Keep the event*).
- **A form sent back:** a red notice at its top says that it was not saved, how many boxes to fix and in which parts. Each of those boxes is red with its reason under it, or under the row in a table of lines, where the reason names the box.
- **Notices:** a flat tinted box with a thin border, across the top of what it is about. Red is something that was not saved or has to be put right first. Amber is something to know or fix that stops nothing. Blue is a fact that changes how the page is read. Green only says that something was just done. A sentence or two, with its consequence.
- **Boxes to type in or pick from:** the edge is darker than any other line, at least 3:1 against the page in both modes (`--lnl-field-border`).
- **On a touch screen:** a link that stands alone is 38px tall, and one among words is smaller. A form's table of lines stacks on a phone and a touch tablet, every box under its column's name.
- **Tables and row lists:** column names in small capitals on a gray band, and every second row lightly tinted. A plain list of links, such as the events on someone's profile, has thin lines and no tint. Filling a whole row with color is for a problem (an expired license, a purchase with no receipt), never for a category. A list with nothing in it shows no column names. A list that keeps growing has the shared pager, and its search box looks through every row on the server, not only the page in sight.
- **A record's tabs:** an event's and a meeting's. A tab starts with a section heading, its Edit button at the right, or with panels when it is only facts (an event's Detail). A meeting is edited as a whole, so its one Edit is in the page header. A tab's name can carry a count of what is in it, or an amber tag for what is missing (*chief needed*, *1 due*, *2 not back*), never both.
- **A folded section:** a part of a form whose defaults are nearly always right (the event form's Billing), closed under one line that says what it holds, with *Change* to open it. It opens by itself when something in it is wrong. More to read or to filter by folds under a plain blue line with a triangle instead.
- **What happens next:** a sentence under an event's facts, tinted in its status label's color, with an icon. A quote that no longer matches the event has a line of its own above it, in amber. An event with nothing left to happen has no sentence.
- **Tags:** small, square and tinted by meaning. A tag with more to say has a note: a tooltip under the pointer, on a tap or on the keyboard's focus. The event status label has the same shape.
- **Called off is not closed:** a canceled or declined event is hollow wherever it shows. On a calendar it is a dashed outline with its name struck through, where a closed one is solid gray; its status label is hollow and dashed with the slashed circle; a list puts the slashed circle before the word and strikes the name through. Shape and the word say it, not color alone.
- **A chart's controls** (Analytics): one row over the drawing, the same on every chart. The chart's own choices come first, then *Show*, a menu of boxes to tick for what is on it, then *As*, a switch between its numbers and percents. A chart where one of them would do nothing goes without it.
- **A saved copy of a report** says so beside its title and says the day it was saved over its figures. The report as it is today is a link there, never a second button in the list of copies, where the two were taken for each other. It has no Projection bars, because the file it is drawn from doesn't say.
- **The partition switch, the Projection bar and the Projection tag:** see *The two sides*.
- **Removing a row:** an X at its end, never a box to tick.
- **A long list of things to do:** what is owed comes first, each with the one gold button; the rest is a quiet list a page at a time, its actions in a *More* menu. A form per line (Crew wanted) is folded behind a quiet button until it is wanted.
- **Asking first:** one dialog in the site's look, for anything that is hard to take back: the question in plain words, then Cancel (which has the focus) and a button that names the action, red for a removal. Never the browser's own popup.
- **An event's schedule:** its own start and end at the top, then its occurrences hour by hour on a calendar grid: one column for each day it runs (a week at most, then arrows), only the hours that have something in them, each occurrence a block in the accent tint with its times, its name and its place when it isn't the event's, and the event's own run a gray shading behind them, said in a line under the grid. Occurrences at the same time sit side by side. *Week* and *Month* show the whole week or month around it instead. A phone and a printout get the occurrences listed day by day.
- **A calendar:** one piece on every calendar (`lnl-calendar.js`), the same week from Monday, button words and clock. The members have one calendar, the Calendar tab; an event list has no calendar of its own to switch to. Under the header is one control, *Show*: a chip for each kind, with a tick box and a sample of that kind, so it is the key to the kinds; *Events* is a split chip whose menu is one list of tick boxes, never a menu in a menu: where the events stand, each in its status color, so the menu is the key to the colors and the members' calendar has no other (*Not confirmed yet* for exec only); their occurrences and *Only ones that need a chief*; and the partition switch. *Meetings* is a split chip in the same way when there are kinds of meeting to choose. The side and the chief box are said on the chip in quieter words (*Events Projection · Need a chief*), so they are never hidden. The public calendar, with no stages to choose, keeps the key under it. Every choice in it is drawn at once, with no new page, and keeps your place: the week at the top stays put, another view opens on the day you are looking at (today if it is in sight), and *Week* on the hour you had. Solid means an event, in its status color, so LNL's work is found first. An occurrence (a load in, a rehearsal) is a light tint of its event's color, edged in it, and says its own name and then its event's (*Load in · VOX Mean Girls*); an event that has occurrences is a band over them, in the all-day row on *Week* so it doesn't cover their hours. A meeting has no fill, a gray edge and the people icon. Office hours (a door) and academic dates (a mortarboard: WPI's terms and breaks and the notes officers type) have no box and quieter words. A break, or any academic date of several days, is a shade of fine diagonal lines over its days (unlike a weekend's flat gray), its name small on the first day of each week of it, behind the events and taking no row; a list can't shade, so there it is one line on its first day in sight, naming its days. Pointing at or focusing an event with occurrences, an occurrence, or an event in a group outlines everything that goes with it, and its tooltip starts by saying what that is. Things at the same time sit side by side. One LNL isn't doing is a gray outline with quiet words, never a color that means something else. A phone gets a list with no filled rows, at its full length on the page: the color is in each dot, a ring for an occurrence or one LNL isn't doing, and dashed for one called off. The ticks are remembered in the browser. The public calendar's key shows only the colors a public event can have.
- **Tables of lines to fill in** (Edit crew, Edit schedule, rentals): the saved lines and no blank ones under them, or one blank line when nothing is saved, with *Add* under the table. Boxes at a table row's size, a date and its time on one line, a yes or no as a switch, and several boxes to tick folded into one line that says what is ticked (*All occurrences*, *2 of 7*) and opens a menu of them like the Columns menu. The menu floats over the table, so opening it never moves a column. No stripes: the boxes already mark each row. Cancel beside Save.
- **Dates and times:** the box shows the date the way a page writes it (*Thu, Aug 13, 2026*) or the time (*1:00 PM*), with a calendar or clock icon. It opens the site's own calendar, drawn like the site's other menus: a plain title (*December 2026*) between two chevrons, weekday names in small capitals, square days at a table's size, today outlined, the chosen day in the main gold, a quiet *Clear* and a small gray *Today* at its foot. The year can be typed over. A phone keeps its own picker.
- **Pickers:** a field that takes one name shows it inside the box, with an × to change it. A field that takes several shows each as a gray chip with its own ×, above a box that says *Add another*. The two never look alike, so nobody has to guess which a field takes, and an empty one says so too: *Type to search* or *Type to add one or more*.
- **Nothing to show:** a page or a list with nothing in it says so in a dashed box, a section in one quiet line, and a single value is a gray dash. Never `None` or `N/A`, and no heading over nothing, except over a list of work, where *Nothing is waiting* is the answer. A list narrowed to nothing offers the way out (*Clear the dates*).
- **What only finance has:** `?` for a figure not known yet, where $0 is zero and the dash means it doesn't apply, and parentheses for money below zero. A gray panel with a lock is what came from Workday and can't be changed here. A dashed caption under a box it filled in says where the value came from, in amber when it is a guess. The bar for ticked rows is dark, so it stands apart from the page it covers.
- **A person's name:** one way everywhere in the members' pages, `First "Nickname" Last`, the nickname left out when it only repeats the name. A public page, a client document and an official list (the people WPI may be called by, on the CPD page) keep `First Last`. A name is a link only where the profile opens for the reader.
- **A kept file:** named as it was uploaded, never by where it is stored, with *Remove* where it may be left out. One shared box draws it on every form.
- **Getting past the bars:** every page starts with *Skip to the page*, which shows when the keyboard reaches it.

## Emails and PDFs

Neither can read the site's stylesheets, so each family has one base that holds its look, and a new one starts from that base. They are always light, and they write their own colors: black and grays on white.

**Emails** all extend `site_tmpl/emails/email_base.html`: a black band with *WPI Lens and Lights* in yellow at the top, the message on white, and a black footer with *Contact us* (and *Unsubscribe* on the meeting notice). The text is 15px Helvetica or Arial in near-black under a 20px title, and links are one blue, underlined. Styles are written inline on each element, because mail clients drop style sheets, so an email builds itself from the shared pieces in `site_tmpl/emails/parts/` (title, heading, button, the event's details) rather than writing its own. One yellow button, in the site's yellow (#fff204), for the one thing the reader is asked to do, and only that. No pictures or anything else loaded from another site. Every email has a plain-text part with the same words and the links written out. The message is at most 680px across, and narrower on a phone. A list of events in an email or a PDF has no purple bar: a film is told by its name. Emails and Slack messages write a day as *Thu, Dec 31 · 5:00 PM*, leaving out the year when it is this one, and a crew chief report is a *CC report*. Officers can see every email with invented data under People, *Emails*. `docs/reference/emails.rst`, "Email layout", has the rules that keep it working in Outlook.

**PDFs** come in three families:

| Family | Base | For |
|---|---|---|
| Invoices, quotes, estimates and a group's document | `site_tmpl/pdf_templates/invoice-2025-style.html`, included by each | Clients |
| Older bills | `site_tmpl/pdf_templates/pdf_base.html` | Clients |
| SGA's report forms | `site_tmpl/finance/frrf_pdf.html` and `site_tmpl/finance/brf_pdf.html`, which share `site_tmpl/finance/partials/_report_form_style_pdf.html` | SGA |

The LNL logo is on every bill and report form. Light gray fills the box around *INVOICE* and every second row, and green italics mark what SGA pays for, with the words beside it. Nothing else is colored. Invoices write a credit as `-$25.00`, and SGA's forms show positive figures, as SGA's own do; the parentheses finance uses are for its pages only.

A change to one document of a family is a change to all of them. Put it in the base.

## Do's and Don'ts

### Do:

- **Do** use the `--lnl-*` tokens or Bootstrap's variables for every color.
- **Do** use the shared piece, and extend it for everyone if it falls short. Finance once kept its own panel, tile, table and tag, and they drifted from the site's.
- **Do** mark Projection in any new list of events or money, with the bar.
- **Do** look at the page in light and dark mode, and at phone width, before calling it done.
- **Do** make everything that is pressed easy to press with a thumb. On a touch screen the shared pieces grow by themselves (`lnl-theme.css`, "Touch screens"); a mouse keeps the dense sizes.
- **Do** lay a page out for a phone inside a phone-width media query, so the desktop page stays exactly as it was. On a phone the page is rearranged, not restyled: same pieces, same colors, same order of importance. `docs/develop/front-end.rst`, "Tables on a phone" and "The rest of the phone layout", has the shared phone rules.
- **Do** open the site's own pages in the same tab, so a phone doesn't collect tabs and the back button comes back. A new tab (`target="_blank" rel="noopener"`) is for another site, a link in the middle of a form, where leaving would lose what was typed, and finance's PDFs and receipts, which people compare with the page on a desktop.
- **Do** update this file in the same change when a rule here changes.

### Don't:

- **Don't** write a color (hex, `rgb()` or `hsl()`) in a template, a script, or any stylesheet but `lnl-theme.css`, and there only to name a token. The exceptions are emails and PDFs, the GBM slides (`events/slides.py`), the admin's `base_site.html`, which gives Django's variables our values, and the chart colors in `finance/calculators.py` and `events/charts.py`.
- **Don't** write a page header in a page. Fill in the header's blocks.
- **Don't** replace the purple bar with a tinted row. It was tried: a design checker objected to side bars, the rows were filled with purple instead, and the maintainer asked for the bar back because it is quieter and easier to read. The bar is the rule, and a checker that flags it is wrong here.
- **Don't** use a colored side bar for anything else, or put two on one row. The one exception is a card in finance's queue, whose left edge is green or red for money in or out.
- **Don't** use other words for the two sides in a filter, such as *Include* or *Leave out*.
- **Don't** add green or amber buttons, shadows on panels, gradients, or color for decoration. The stripes on the bar for working as someone else and the shading of a break on a calendar are the only two gradients.
