---
name: next-phase
description: Build the next phase of an LNLDB plan in docs/plans/, and only that phase - read the plan, build, test, update the docs and the plan's progress, then stop for review with a proposed commit message. Use when asked to start, continue or build the next phase of a plan, or to pick up a plan someone else started.
---

# Build the next phase of a plan

Large changes are built one phase at a time, with a review after each. This takes one phase from the plan to a diff that is ready for review.

## 1. Find the phase

- The plan is the one the developer named, or the one `docs/plans/README.md` lists as under way (some with nothing built yet, *Plan only*, are filed under Waiting for review). If more than one could be meant, ask.
- Read all of it: the goal, the decisions, the phases and Progress. `docs/plans/maintainer-answers.md` may have newer decisions, which win, and questions still open. Then check Progress against `git log` and the code, since a plan can be behind.
- The next phase is the first one not built. If the phase before it is still waiting for review, say so and ask before building on it.
- Read the `CLAUDE.md` of each area it touches, and `PRODUCT.md` and `DESIGN.md` if anyone will see the result.

## 2. Agree on it

In a few lines, say what the phase will change and what it leaves for later. Ask about anything the plan leaves open that the developer has to decide, all in one go. Don't reopen a decision the plan records. If the code has made one impossible, stop and explain.

If nothing is open, start building. Check `git status` first, and don't mix the phase with someone else's uncommitted work. Work on a branch off `claudes-plan`, in a worktree of your own if another session is using the checkout.

## 3. Build only this phase

- Write tests along with the code, including one for each rule the phase adds.
- Something wrong outside the phase goes in the plan as a follow-up, not in the diff, unless the phase can't work without it.
- A new model or field needs a migration. Use the `check-migration` skill. A migration never seeds: a new row of a club's list goes in the app's `reference.json`, and only a change to a row production already has is a rows migration.
- A new model gets sample rows in its app's `devdata.py` (or a reason in `NO_ROWS`), and a new required field a value there. Run `python manage.py test data.tests.test_devdata`.
- A change to anything people see: use the `check-page` skill.

## 4. Check it

- Run the tests of each app you touched: `python manage.py test <app> --parallel 16`. Run the whole suite if you changed something shared.
- Some tests always fail on Windows (see the root `CLAUDE.md`). Compare with a clean checkout before calling a failure old.
- Read your whole diff once, as a reviewer would.

## 5. Write it down, in the same change

- `docs/reference/<app>.rst` for how it works now, and `docs/help/` for anything users do differently.
- `DESIGN.md` or a `CLAUDE.md` if a rule changed.
- The plan: the decisions made while building and why, what was built in Progress, follow-ups, and its status line. Update its row in `docs/plans/README.md`.
- The repository is public. No real names, amounts or account numbers in any of it, and nothing from a plan or file that git doesn't track.

## 6. Stop

Don't commit, push, open a pull request or start the next phase. Finish with:

- what was built, and anything that differs from the plan
- what was tested, and what was not
- what the developer has to do, such as a migration to apply or a setting to add
- a proposed commit message: one long descriptive subject line, a blank line, then one line per point, with no hard wrapping
