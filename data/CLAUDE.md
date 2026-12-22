# Data

What the whole site shares: navigation, search, Home's quick links and sections, template tags, form tools, the permission shim, redirects, website notices, the scheduled jobs and file storage. `docs/reference/data.rst` explains quick links and Home sections; `docs/develop/front-end.rst` the app shell; `docs/develop/architecture.rst` the permission layers; `docs/develop/deploy.rst` the jobs and private files.

## Rules that are easy to break

- **Menus come only from `navigation.py`.** The top bar, the account menu under the person's name (`ACCOUNT`), tab rows, page actions and search's "Go to" all read that one map. Give a new page a `Link` there with the same permission the page checks, so nobody is offered a page that then refuses them; `all_of()` when the page checks several. `tests/test_navigation.py` opens every link as a user holding exactly its permissions, and fails on any that refuses.
- **Search decides who sees what** (`search.py`, its module docstring explains matching and ordering). Each kind of record has its own `allowed` and `visible` rules, mirroring the pages: hidden events, closed minutes and internal notes only for those allowed. A new searchable field must follow its page's permission. The kinds are shared by every request at once, so keep what one search found on its own hits, never on the kind. The names a kind reads are kept for 30 seconds per person (`kept_rows`): never key them by less than the person, and never change the rows it returns.
- **`PermissionShimBackend` makes global permissions count for every object.** Removing it, or reordering `AUTHENTICATION_BACKENDS`, locks officers out of object checks across the site. The first backend has to stay a `ModelBackend` (`SignInLimitBackend` is one): Microsoft's sign-in gives people whichever is first.
- **Markdown goes through `markdown.py`** (`render`, which the `|markdown` filter and the letters call): it decides which HTML may reach a page. Never call `markdown_deux` or `markdown2` directly, or mark what they return safe.
- **`FieldAccessForm`** removes excluded fields, makes enabled ones editable, and shows everything else read-only and ignores what the browser sends for it. A field that should be editable must be enabled by some level.
- **Home sections are code; the admin only switches, orders and limits them.** `HOME_SECTIONS` in `models.py` lists them, `events/home.py` draws them. A section with no admin row still shows, so adding a section needs no migration. Groups narrow a section; they never skip its page's permission. Positions, or role groups for a role that is a group (Repeater Manager), put it in that role's block at the top.
- **Every scheduled job must be safe to run twice** (`jobs.py`). A new one goes in its app's `jobs.py` and in the table in `docs/develop/deploy.rst`; the server's cron line never changes.
- **An uploaded file only some people may open is a `PrivateFileField`** (`storage.py`), sent by a view that checks permission and calls `data.views.serve_file`. A plain `FileField` or `ImageField` is public to anyone with its address.
- **Quick links** are edited in the admin, never written into a template. A link with no groups is for every LNL member; clients never see them.
- **Dates and empty values** have one form each: use the `lnldb_tags` filters (`when`, `day`, `daterange`, `or_dash`) and `lnldb/formats/en/formats.py`, never a format string in a template.

## Old code

`StupidCat` (a log of refused pages) and `GlobalPerms` (it holds the `data.search` permission) have no other use. `MIGRATION_MODULES` points Django's redirects app at `redirects_migrations/`.
