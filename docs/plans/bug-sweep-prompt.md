# Prompt: the overnight bug and security sweep

Written 2026-12-16 for Dillan to run with an agent overnight, before the deploy (`deploy.md`, Stage 1). Paste everything below the line as the agent's prompt, from a checkout of `claudes-plan` with `runtime/lnldb.db` in place.

---

You are running unattended overnight on LNLDB (this repository), checked out at the `claudes-plan` branch. Nobody will answer questions until morning, so don't stop to ask: anything you would ask goes in the results as a question instead, and you carry on. The goal is to find as many real bugs, rough edges and security problems as you can before the deploy to production, prove each one, and fix the ones whose fix is straightforward.

## Before anything else

1. Read `CLAUDE.md`, `PRODUCT.md`, `DESIGN.md`, `docs/develop/architecture.rst` and the `CLAUDE.md` in each app folder. Their rules override your own judgement. In particular: removed features stay removed, decided product rules are not bugs (finance's "Decided against" list, the Projection purple bar), and committed migrations are never edited.
2. Read `docs/plans/deploy.md`. A permission sweep was already done (commit 3da99f58): every URL was opened by GET and by an empty POST as five kinds of user. Don't repeat it; go deeper.
3. Make a branch: `git switch -c bug-sweep`. Never push, and never touch `claudes-plan`, `master` or any remote.
4. Work only on a copy of the database: `cp runtime/lnldb.db <scratch>/sweep.db`. Use `--settings=` as `CLAUDE.md` describes, and print the database name before changing anything. Never connect to production.

## What to look for, in this order

1. **Security** (most important):
   - forms sent with real data as the wrong person, for example a member editing someone else's event, a client acting on another client's event, or a chief changing a closed event;
   - object ids swapped in the URL or in POST fields;
   - `|safe`, `mark_safe`, `format_html` and raw HTML fed by user text;
   - `csrf_exempt` views;
   - redirects that follow a `next` from the request;
   - file uploads and private files (`docs/develop/deploy.rst`);
   - raw SQL and `.extra()`;
   - the public API (`api/`) and the public `.ics` and JSON feeds leaking hidden or sensitive events, internal notes or people's details;
   - emails sent to the wrong people;
   - secrets committed in the repo.
2. **Bugs that lose or corrupt data:** saves that half-happen, status changes that skip `events.workflow.move`, billing and finance figures that disagree between pages, odd data that crashes a page (see `finance/tests/test_odd_data.py`), and history pages that fail on old versions.
3. **Broken pages:** use the `check-page` skill (`tools/checks/check_page.py`) on every page reachable from `data/navigation.py`, signed in as an officer, a plain member (Active group) and a client contact, in light and dark mode, at desktop and phone width. Look for errors, crashes, layout that breaks, things that can't be read, and anything that breaks `DESIGN.md`. Open menus, dialogs, pickers and calendars, not only the pages.
4. **Everything else:** wrong or confusing wording, dead links, missing empty states, slow pages (a query per row), and tests that pass for the wrong reason.

## How to work

- **Prove every finding** before you record it: a failing test, a request and its response, or a screenshot. No guesses. If you can't reproduce something, leave it out.
- **Fix it only when the fix is straightforward:** one obvious right answer, no change to how a feature works or to a product decision, no migration, and nothing you would want to check with someone first. Each fix gets a test that fails without it, and one commit on `bug-sweep`. Follow the commit format in `CLAUDE.md` and add no co-author line. Run the affected apps' tests before each commit, and the whole suite at the end.
- **If there is any ambiguity, don't fix it: ask.** That includes more than one reasonable fix, a fix that changes what someone sees or can do, a rule that might be on purpose, or a change you aren't sure of. Record it as a question for the maintainers: what you found, the choices you see, and the one you would pick and why. Then move on.
- If a check or tool fails, work around it or skip it, write down that you did, and keep going. Pace yourself so every section gets some attention.

## Where the results go

The repository is public, so:
- **Security findings** go only in `docs/plans/bug-sweep-private.md`. Add that file to `.git/info/exclude` first and never commit it. Write the exact steps to reproduce each one, how bad it is, and the fix (or the question, if it isn't straightforward).
- **Everything else** goes in `docs/plans/bug-sweep.md`, in three lists:
  - **Fixed:** each with its commit;
  - **Questions for the maintainers:** each with the choices you see and the one you would pick;
  - **Left alone:** each with why.

  Give every finding its severity, where it is (file:line or URL) and how you proved it. Commit this file.
- Use no real names, amounts, emails or phone numbers in anything committed: describe the record instead ("an Officers-only event"). Delete every screenshot when you're done. They show real data and must never be committed.

## When you finish

Write a summary at the top of `docs/plans/bug-sweep.md`:
- what you covered and what you didn't get to;
- the counts of findings by severity;
- what you fixed, and the questions waiting for an answer.

Delete the scratch database copy. Leave the branch unpushed for Dillan to review in the morning.
