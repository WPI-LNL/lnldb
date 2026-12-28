# Slack

Posting to Slack, looking people and channels up, and the one address Slack calls. `docs/reference/slack.rst` explains how it works, and any change updates it.

## Rules that are easy to break

- **Slack may be down or slow, and a page never fails for it.** Every call goes through `api._call`, which gives up after `TIMEOUT` seconds and answers `ok: False`. Read that answer; don't call Slack's client yourself.
- **`/slack/events/` acts only on requests Slack signed.** It is open to the internet, so never loosen that check or skip it when the secret is missing.
- **What a person typed goes through `api.typed`** before it is in a message, so it can't ping a channel or fake a link.
- **`views.py` builds messages and `api.py` sends them.** `slack.views` imports `slack.api`, never the reverse at the top of the file.
- **The welcome message's words are the `slack-welcome` letter,** edited by officers, never in code.
- **Tell people through `events/tell.py`,** which picks Slack or email as each person prefers.
- **The old message reports are gone and stay gone.** More Slack is planned for after the deploy, when the maintainer asks. Nothing sends files to Slack; the old upload code was removed (2026-12-28), so a feature that needs it uses Slack's current method.
