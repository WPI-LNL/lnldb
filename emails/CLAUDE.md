# Emails

Every email the site sends, and the letters whose words officers edit. `docs/reference/emails.rst` explains both, with the layout rules, and any change updates it. How they look is in `DESIGN.md`, "Emails and PDFs".

## Rules that are easy to break

- **A new email needs a sample** in `previews.SAMPLES`, with invented data, and a plain-text part with the same words. A test fails without the sample.
- **A letter's words are data.** `letters.fill` puts in the placeholders. Never run one through the template engine, which would let whoever edits it read anything. What a person typed goes through `escape_markdown`.
- **Changing a letter's starting words in code changes no saved letter.** An existing site needs an officer to edit it, or a data migration.
- **Who an officer's or the club's email goes to comes from `ClubDetails`** (`data/CLAUDE.md`). The addresses the site sends from stay in settings, and so does `WEBMASTER_EMAIL`, where errors go.
- **What makes someone active is filled into the welcome letter** by `letters.activation_values`, never typed.
- **`slack-welcome` is a letter in Slack's formatting,** not an email.
- **A subject goes through `one_line`,** so a line break in a name can't break the email.
- **Several people who don't know each other go in bcc,** or get an email each.
- **Meeting notices and crew lists have public web pages,** on purpose, found by an ID nobody can guess. Put nothing in one that the mailing list shouldn't see.
- **Send from `events/tell.py` or the app's own sender,** after the change is saved, never from the middle of a view. Clients get no emails about a status (`events/CLAUDE.md`).
