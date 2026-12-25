---
name: check-page
description: Open real LNLDB pages in a headless browser on a copy of the database, photograph them in light and dark mode at desktop and phone width, and report broken layout, errors and missing files. Use after changing a template, CSS, JavaScript or a view, before calling any UI work done, or when asked to look at, screenshot or check a page.
---

# Check a page

`tools/checks/check_page.py` does the mechanical part. Your part is choosing the pages, looking at the pictures and fixing what is wrong.

Never start the site against `runtime/lnldb.db` for this, and never set up your own copy: the script copies the database, refuses to run on anything else, and turns off email, Slack and error reports.

## 1. Choose the pages

List every page the change can reach, not only the one you edited. For a shared template, tag, stylesheet or script, find what uses it (`grep` for its name in `site_tmpl/`) and take at least one page of each kind. Look up the paths in the app's `urls/` (or `urls.py`). A page about one record needs the ID of a record that shows the case you changed.

## 2. Run it

From the top of the repository, with your virtualenv's Python (`.venv/bin/python`, or `.venv/Scripts/python.exe` on Windows; a worktree may have to use the main checkout's):

```bash
uv run --no-project --python <venv python> --with playwright tools/checks/check_page.py db/finance/ db/events/
```

- Leave out the slash at the start of each path. Git Bash rewrites it.
- `--as <username>` signs in as someone else, and `--as anonymous` as nobody. The default is the first superuser, who sees everything. If the change depends on permissions, check again as someone with fewer.
- `--size phone` or `--theme dark` narrows it while you fix one thing. Run all four combinations at the end.
- `--db <file>` picks the database it copies. In a worktree with none, it copies the main checkout's, whose migrations may not match your branch.
- A picture stops at 4,000 pixels. For the rest of a longer page, open it on a record or a filter with less on it.
- No database to copy? See `docs/develop/dev-data.rst`.

It takes a few seconds per picture. For many pages, run it in the background.

## 3. Look at every picture

`ok` means no errors and no sideways scrolling. It does not mean the page looks right. Open the pictures and check each against `DESIGN.md`:

- the page header, buttons and tags follow the shared pieces
- text is readable in dark mode, and nothing stays white
- on a phone, tables stack or scroll inside their own box and buttons can be tapped
- Projection is purple, Event Production is blue
- empty values, long names and zero amounts look right

A `PROBLEM` line may have been there before your change. To find out, run the check in a clean checkout of the base branch, and say which it was.

The script doesn't click or submit anything. If the change is in a form or a menu, say that part was not checked here, and cover it with a test. A page used on a phone (`PRODUCT.md` lists them) has to look good there; finance and analytics only have to hold together.

## 4. Finish

Fix what you found and run it again. Then report which pages were checked, what was fixed and what is left.

The pictures show whatever is in the database, which may be real people and real money. Never commit, upload or post them, and never put them in a pull request. Delete them when the developer has finished looking:

```bash
python tools/checks/check_page.py --clean
```
