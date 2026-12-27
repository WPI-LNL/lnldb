---
name: ui-pass
description: Bring new or changed LNLDB pages in line with the site's UI rules (DESIGN.md, docs/develop/front-end.rst) - find what a branch or a merge changed, check each page against the checklist, fix it with the shared pieces, and look at it in a browser. Use after merging someone else's branch, before opening a pull request, or when asked to apply the UI rules or the UI fixes to new code.
---

# Bring pages in line with the UI rules

Most of the site's look comes for free: a page that extends `base_admin.html`, a date box, a picker, a table of lines drawn with `{% formset_table %}` and a name printed as `{{ person }}` already look right. This pass finds the code that went its own way and moves it onto the shared pieces. It changes how pages look and read, never what they do.

## 1. Find what changed

- A branch about to be merged: `git diff --name-only <base>...HEAD`. The other side of a merge, before or after it: `git diff --name-only <ours>...<theirs>` (three dots: what they changed since the two split). Keep the list.
- Keep the files a person sees: templates (`site_tmpl/`), `static/js/` and `static/css/`, forms (`*/forms.py`), views, `data/navigation.py`. Note each page a changed template or view draws; those are what you will look at.

## 2. Run the scans

`python manage.py test data.tests.test_front_end --parallel 1` checks most of the rules below on every file. Fix whatever it reports first: each message names the rule and the shared piece to use. No scan checks the Projection bar, a pager on a long list, terse words, dark mode or a phone, so look for those yourself.

## 3. Go through the checklist

For each changed page, read the template and its view. Where the page has the thing on the left, it must do what is on the right.

| The page has | It should |
|---|---|
| Anything at all | Extend `base_admin.html` and fill in its blocks (`page_title`, `page_sub`, `page_actions`, `page`); a menu entry only in `data/navigation.py`, with the permission the page checks. |
| A list | `lnl-table` inside `lnl-table-wrap`; `lnl-stack-table` with `data-label` cells if it must read on a phone; `{% pager %}` under one that keeps growing, with its search done on the server; `lnl-empty-state` when empty. |
| A title | The words of the button that opens it (*Edit crew*); the browser's title adds the record or area. The line under it is facts (date · place), or nothing. |
| Sections | `<section class="lnl-section">` with an `lnl-section-head`, never `mt-4`, `mb-4` or `<hr>`. |
| Filters over a list | A `form.lnl-filters` straight after the header, each filter an `lnl-filter` with a `label` and its box. A date range is one filter (*From* box *to* box). No box or color of its own. |
| Events or money in a list | The Projection bar (`projection_marks`), and `{{ event\|off_mark }}` before a called-off event's status. |
| A date or a time shown | `when`, `day`, `daterange` or `timerange` (`lnldb_tags`) for when something is on, the plain `{{ value }}` for a moment that is past, never a format string. |
| A date or time box | `<input type="date">` or `"time"` (the form widgets already are), which `lnl.js` turns into the site's calendar and clock. A script that sets its value sends `change` after. |
| Nothing to show | `{{ value\|or_dash }}`, never *None* or *N/A*; `lnl-empty-state` for a whole page or list, `lnl-empty` for a section, and the fewest true words. |
| A person | `{{ person }}`, or `{% person_link person %}` where the profile opens for the reader. `get_full_name` only in the files the scan lists: public and client pages, official lists, and some members' pages it allows. |
| A form | Crispy forms, labels above the boxes. A long one in parts with `data.forms.Section`, listed at its left. Buttons named for what they do (*Add event*, *Save changes*, *Send*), the main one first, then Cancel, then a quiet Delete. A refused form includes `partials/_form_refused.html`. |
| Lines to fill in | `{% formset_table %}` and a formset on `data.forms.LinesInlineFormSet` or `LinesModelFormSet`, so it opens with its saved lines only. A field of several boxes gets `none_text` and `all_text`. |
| A person, client or event to choose | django-ajax-selects' `AutoCompleteSelectField` (one) or `AutoCompleteSelectMultipleField` (several); nothing else is needed. |
| Something hard to take back | `data-confirm="The question?"`, with `data-confirm-danger` for a removal. Never `confirm()`. |
| A row to remove | The X (`lnl-x`), never a box to tick. |
| A script, or a form with scripts of its own | `defer` on the tag; `{{ form.media\|deferred }}` for a form's (`{% crispy form %}` does it). |
| An icon nobody used before | `uv run --no-project --with fonttools --with brotli python tools/icon_font.py` run after, so it is in the small font. |
| Something to press | The shared pieces, which grow on a touch screen by themselves; a plain list of links takes `lnl-tap-list`. |
| Color, size, a button, a tag | `--lnl-*` tokens and `--lnl-fs-*` sizes only; `lnl-tag`; buttons as `DESIGN.md`, "Components" says, red ones included. No `<style>` or `style=""`. |
| A column name | A `th` with a `scope`. |
| An event's own page | Its tabs start with a section heading and the tab's Edit button. |

Something the checklist doesn't cover: find the nearest page that does the same job and copy how it does it. If no shared piece fits, make one for everyone (`DESIGN.md`, "Do") rather than a one-off.

## 4. Look at it

Use the `check-page` skill on every page you changed and every page a changed template draws: light and dark, desktop and phone. Open what moves (menus, dialogs, a calendar, a table's Add) as well as the page.

## 5. Write it down and stop

- A new shared piece goes in `docs/develop/front-end.rst`; a changed rule in `DESIGN.md`, in the same change.
- Run the tests of each app you touched, or the whole suite if you changed something shared.
- Report what you changed, page by page, and anything you left because it needs a decision. Don't commit or push unless the developer asked for it.
