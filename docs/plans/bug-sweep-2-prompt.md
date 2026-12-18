# Prompt: the second bug and security sweep

Written 2026-12-18 for the maintainer to run with an agent while away, covering the work since the first sweep (`bug-sweep.md`, merged at 2dc01242). Give the agent everything below the line as its prompt, from a checkout of `claudes-plan` with `runtime/lnldb.db` in place.

---

You are running unattended on LNLDB (this repository), checked out at the `claudes-plan` branch, while the maintainer is on a flight. Nobody will answer questions until they land, so don't stop to ask: anything you would ask goes in the results as a question instead, and you carry on. The goal is to find real bugs, rough edges, security problems and wrong documentation in the work done since the last sweep, prove each one, and fix the ones whose fix is straightforward.

## Before anything else

1. Read `CLAUDE.md`, `PRODUCT.md`, `DESIGN.md`, `docs/develop/architecture.rst` and the `CLAUDE.md` in each app folder. Their rules override your own judgment. In particular: removed features stay removed, decided product rules are not bugs (finance's "Decided against" list, the Projection purple bar), and committed migrations are never edited.
2. Read `docs/plans/deploy.md`, `docs/plans/bug-sweep.md` (the last sweep, merged 2026-12-17 at 2dc01242; don't report what it already lists) and `docs/plans/access.md` and `docs/plans/home-by-role.md` (the biggest new work).
3. Make a new branch: `git switch -c bug-sweep-2`. It doesn't exist yet. Never push, and never touch `claudes-plan`, `master` or any remote.
4. Work only on a copy of the database: `cp runtime/lnldb.db <scratch>/sweep.db`. Use `--settings=` as `CLAUDE.md` describes, and print the database name before changing anything. Never connect to production.

## Scope

Only what changed since 2dc01242 (`git log 2dc01242..claudes-plan`, about 58 commits), plus the code it touches and the code that calls it.

## What to look for, in this order

1. **The access app** (`access/`, `site_tmpl/access/`), all new and holding the most sensitive data on the site:
   - who may see and change each record: card access, temp ID requests and the advisor's put-in queue, physical temp cards, key rings and the lockbox, the bulk request file;
   - object ids swapped in the URL or in POST fields, for example a member opening or approving someone else's temp ID request;
   - the 9-digit WPI ID and the 5-digit card number reaching anyone but officers: lists, downloads, emails, the admin, the API, search, Home;
   - what the SAO's bulk request file is written from, and text in it that a user typed.
2. **Home by role** (`events/home.py`, `site_tmpl/partials/_home_section.html`, `data` 0020 to 0027): every section keeps to `events/visibility.py`, never names a hidden event, and checks the same permission as the page it links to. A section tied to a position shows only to that role and its stand-ins.
3. **The American English rename** (f3470b14): a renamed word that code compares against stored data (the status value `cancelled` and the names in `CLAUDE.md`'s list must keep their spelling), a renamed template variable, CSS class, URL name, form field or JSON key that something still uses by its old name.
4. **Forms changed by the phone and UI passes** (b99bf395, fcc3a0d9, 38f17fc4, c170b0dc, b4d4c086): a lost field, CSRF token or hidden input, a button that no longer submits, a back link that goes to the wrong place.
5. **General security** in the scope: `|safe`, `mark_safe`, `format_html` and raw HTML fed by user text, `csrf_exempt`, redirects that follow a `next` from the request, file uploads, raw SQL, emails sent to the wrong people, secrets in the repo.
6. **Dependencies:** run `pip-audit` on `requirements.txt` and `requirements_server.txt` (with `uvx pip-audit -r`). List what still applies on this branch, with the fixed version. Don't change the requirements; note what to upgrade.
7. **Migrations since 2dc01242:** each with the `check-migration` skill (`tools/checks/check_migration.py`), forward and back on SQLite, a copy and MariaDB 10.5 in Docker. Stop and remove the container when done.
8. **Broken pages:** the `check-page` skill on every page the scope touched, as an officer, a plain member (Active group) and someone with no officer rights, in light and dark mode, at desktop and phone width. Look at every picture.
9. **Documentation, last:** check every `docs/reference/` and `docs/help/` page touched since 2dc01242 against the code as it is now (`access.rst`, `data.rst`, `events.rst`, and the help pages for access and Home). A page that says something the code doesn't do is a bug: fix it. List the features with no help page (check temp IDs, keys and the lockbox, Home's role sections). Check that new modules' docstrings say what they hold, that the style follows `docs/plans/documentation.md` (plain words, no em dashes or ` -- `, American English), and that no real names, WPI IDs, card numbers or amounts appear in docs or tests. Build the docs (`python -m sphinx -q -b html docs <scratch>/docs`): fix new warnings and broken references, note the old ones, and delete the output.

## How to work

- **Prove every finding** before you record it: a failing test, a request and its response, or a screenshot. No guesses. If you can't reproduce something, leave it out.
- **Fix it only when the fix is straightforward:** one obvious right answer, no change to how a feature works or to a product decision, no migration, and nothing you would want to check with someone first. Each fix gets a test that fails without it (a doc fix needs none), and one commit on `bug-sweep-2`. Follow the commit format in `CLAUDE.md` and add no co-author line. Run the affected apps' tests before each commit (`python manage.py test <app> --parallel 16 --keepdb`), and the whole suite at the end.
- **If there is any ambiguity, don't fix it: ask.** That includes more than one reasonable fix, a fix that changes what someone sees or can do, a rule that might be on purpose, or a change you aren't sure of. Record it as a question: what you found, the choices you see, and the one you would pick and why. Then move on.
- Search only inside this repository, never the whole disk.
- If a check or tool fails, work around it or skip it, write down that you did, and keep going. Pace yourself so every section gets some attention.

## Where the results go

The repository is public, so:
- **Security findings** go only in `docs/plans/bug-sweep-2-private.md`. Add that file to `.git/info/exclude` first and never commit it. Write the exact steps to reproduce each one, how bad it is, and the fix (or the question, if it isn't straightforward).
- **Everything else** goes in `docs/plans/bug-sweep-2.md`, in three lists:
  - **Fixed:** each with its commit;
  - **Questions for the maintainer:** each with the choices you see and the one you would pick;
  - **Left alone:** each with why.

  Give every finding its severity, where it is (file:line or URL) and how you proved it. Add a row for it in `docs/plans/README.md` and commit both, with this prompt file.
- Use no real names, amounts, emails, WPI IDs or phone numbers in anything committed: describe the record instead ("an Officers-only event"). Delete every screenshot when you're done (`python tools/checks/check_page.py --clean`). They show real data and must never be committed.

## When you finish

Write a summary at the top of `docs/plans/bug-sweep-2.md`:
- what you covered and what you didn't get to;
- the counts of findings by severity;
- what you fixed, and the questions waiting for an answer.

Delete the scratch database copy. Leave `bug-sweep-2` unpushed for the maintainer to review.
