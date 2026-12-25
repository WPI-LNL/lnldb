# Instructions for AI agents

The instructions for this repository are in `CLAUDE.md`. Read it before anything else, whichever agent you are. Nothing in it is specific to Claude.

Then read what your change touches:

| Working on | Read |
|---|---|
| Any app but `inventory` and `helpers` | The `CLAUDE.md` in its folder |
| Anything a person sees: a page, an email, a PDF | `PRODUCT.md` (who it is for), `DESIGN.md` (what it looks like and why), `docs/develop/front-end.rst` (which class, tag or template draws it) |
| Anything the maintainer may already have decided | `docs/plans/maintainer-answers.md` |
| How an app works | `docs/reference/<app>.rst` (the API's is `docs/api/overview.rst`) |
| Finding your way around | `docs/develop/architecture.rst` |
| A large change, or one already under way | `docs/plans/README.md` |

Some jobs have step-by-step instructions, also plain files any agent can read. Claude Code offers them as skills.

| Job | Read |
|---|---|
| Checking a page after a change to a template, CSS, JavaScript or a view | `.claude/skills/check-page/SKILL.md` |
| Checking a migration before it is committed or merged | `.claude/skills/check-migration/SKILL.md` |
| Building the next phase of a plan | `.claude/skills/next-phase/SKILL.md` |
| Bringing new or merged pages in line with the UI rules | `.claude/skills/ui-pass/SKILL.md` |

Keep rules in those files, not here, so there is one copy of each.
