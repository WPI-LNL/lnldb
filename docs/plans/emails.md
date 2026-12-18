# Emails: one new look, and the letters edited by their officers

Status: **Phase 1 (the new look) built and reviewed 2026-12-17. Phase 4 (meeting notices sent at a set time, and a nudge) built 2026-12-17. Phase 2 (editable letters: the welcome email and the meeting notice's starting words) built 2026-12-17. Phase 3 (the other letters) built 2026-12-17. Phases 2, 3 and 4 reviewed 2026-12-17, and all four go out with the deploy (E11). That finishes the plan.** The meeting notice's *Add to calendar* link stays as it is, behind sign-in, beside the attached invite (maintainer's review). It goes out with the deploy; Phases 2 and 3 come after it (E11). Written 2026-12-16 on `claudes-plan`.

## Goal

Every email the site sends shares `site_tmpl/emails/email_base.html`, an old mail-builder template: fixed-width spacer tables, social icons loaded from icons8.com that show as broken boxes when images are blocked (Outlook's default), placeholder image blocks nobody uses, 13px grey text, and styles in a `<style>` block that some mail clients drop. Templates fill it in differently. The welcome email doesn't use the padded content wrapper at all, so its text runs to the edge of the card in browser-blue links.

The words are a problem too. The longer messages people actually read (the welcome email, the first-time crew chief resources, the survey) are written in templates or Python code, so changing a room, an address or a sentence needs a code push. The project rule is that what people may want to change is data, not code.

So this plan:

1. Gives every email one refreshed look on a new base, keeping LNL's identity.
2. Makes the **letters** editable on the site, each by the officer it belongs to, with a preview and a test send.
3. Lets a meeting notice be written ahead and sent at a set time, and reminds the Secretary when a meeting has none, because the bylaws ask for notice 24 hours before a meeting and notices often go out later than that.

## What is there now

The text of each email comes from one of three places:

- **In templates** (`site_tmpl/emails/`, `site_tmpl/finance/emails/`): welcome, crew chief or crew added (`email_ccadd`, with the first-time crew chief resources), report reminder, post-event survey, bill (`email_billing`), meeting notice and crew chief meeting notice, client transfer, self-service request, the Treasurer's billing digest.
- **In Python**:
  - every status notice, among them the client's "We can't do your event" and "Event cancelled" (`events/notices.py`)
  - event edited (`events/views/mkedrm.py`)
  - attachments changed and Workday info received or updated (`events/views/flow.py`)
  - PIT requested and scheduled (`projection/views.py`)
  - meeting invites (`meetings/views.py`, on `email_basic`)
  - the crew and exec messages from `events/tell.py`
- **Typed by an officer each time, from a default:**
  - the bill's subject and message (`email_billing_subject.txt` and `email_billing_message.txt`, and finance's `multibill_*`)
  - the meeting notice's message

Every HTML email extends `email_base.html`. `emails.generators.DefaultLNLEmailGenerator` renders `<name>.txt` and `<name>.html`, and its subclasses add an event's details. `email_selfmember` is unused (its generator is commented out).

## Decisions

| # | Decision | Date |
|---|---|---|
| E1 | **Refresh the look, don't redesign it.** The identity stays: a black band with LNL in yellow, the message on white, and a black footer. The base is rebuilt cleanly: proper margins on every side; 15px text and a 20px title in near-black on white; one button style; one "details" block for an event's name, place, times and link; links underlined in one blue; the footer has the club's address, a contact link and the opt-out where it applies. No images loaded from other sites. The social links become text links in the footer, or go. Fluid up to 680px with the Outlook table around it (`docs/reference/emails.rst`, "Email layout"). (Maintainer's choice, 2026-12-16.) | 2026-12-16 |
| E2 | **Styles are written inline** on each element of the shared pieces (`style="..."`), because Gmail, Outlook and phone clients each drop some of a `<style>` block. The few rules that can only live in `<style>` (the phone width, dark mode hints) stay there as extras. Each email's own template uses the shared pieces (template includes or tags for the title, paragraph, button, details block and list) instead of writing styles, so the look lives in one place. No CSS-inlining package is added. | 2026-12-16 |
| E3 | **Always light**, as `DESIGN.md` says for emails: white message, dark text. The header is black with yellow text, which reads in a mail client's dark mode too. `color-scheme: light` is declared so clients that honour it don't invert the colours. | 2026-12-16 |
| E4 | **The plain-text part is real text**, kept in step with the HTML: the same words, links written out, and no HTML entities or empty template lines. | 2026-12-16 |
| E5 | **Which emails are editable: the letters** (maintainer's choice). These are the longer, mostly fixed messages a person reads: the welcome email, the first-time crew chief resources in the crew chief email, the post-event survey, the report reminder, the client's "We can't do your event" and "Event cancelled" notices, and the bill's default subject and message (single and multi-bill). Short automatic notices (event edited, attachments changed, Workday info, PIT requests, status notices to crew and exec, meeting invites) keep their words in code and only take the new look. | 2026-12-16 |
| E6 | **A letter is a row**, `emails.Letter`: a fixed key (which letter), a subject, a body in Markdown, and who changed it last and when, registered with django-reversion so every edit is kept and can be put back. The list of keys, the placeholders each one offers, and who may edit it are in code, because code decides when a letter is sent and what it knows. The words are data. A data migration seeds each row with today's wording, tidied up. If a row is missing, a copy of that wording kept in code is sent, so a letter never fails to go out. | 2026-12-16 |
| E7 | **Placeholders, not template code.** A body uses `{first_name}`, `{event}`, `{meetings}` and the like, from the list its key offers, filled by a small substitution of our own, never Django's template engine. An officer can't break an email or reach data through it. Saving with a placeholder the letter doesn't know, or without one it needs (say `{meetings}` in the welcome email), is a warning that can be saved past, not a refusal ("hard to get wrong, never impossible"). A placeholder that fills a list, such as `{meetings}`, puts a real list in the HTML and dashes in the text. | 2026-12-16 |
| E8 | **One central page for every email, editing by each letter's owner.** The Emails page under People, which already previews every email, becomes where letters are edited too: an *Edit* button shows on a letter only to whoever may change it (the welcome email the Secretary, `accounts.change_membership`; the crew chief, survey, report reminder and client notices the VP; the bill's message the Treasurer). The emails that aren't letters stay on it, preview only. One shared editor does it all: the subject, the body, the placeholders it offers, a live preview in the real layout with invented data, "Send me a test" to the editor's own address, and the history with "put this one back". (Maintainer's choice, 2026-12-17; it replaces an editor on each officer's own tab, so there is one place to look.) | 2026-12-17 |
| E9 | **Greeting by first name.** Letters greet `{first_name}` (the nickname if one is set, else the first name), never `str(user)`. Today that prints the full name with the nickname in quotes. | 2026-12-16 |
| E10 | **Email addresses are `mailto:` links** in emails, not Outlook-on-the-web links, which only work for someone signed in to WPI's Outlook in a browser. | 2026-12-16 |
| E11 | **Every phase goes out with the deploy.** At first only Phase 1 was to, with the editable letters after, so they wouldn't hold it up; they were built and reviewed before the deploy, so they ship too, and officers can change the words on the site after it. (Maintainer's choice.) | 2026-12-17 |
| E12 | **The social icons are dropped**, not made text links. The footer has *Contact us*, the club's name and, on the meeting notice, *Unsubscribe*. (Maintainer's choice.) | 2026-12-17 |
| E13 | **The preview is for any officer** (the Officer group) or superuser, as a tab under People. It shows invented data only and sends nothing. (Maintainer's choice.) | 2026-12-17 |
| E15 | **A meeting notice or crew list can be sent at a set time.** The form has *Send now* and *Schedule*, with the time set to 32 hours before the meeting (8 hours to spare over the bylaws' 24). Until it goes, the meeting page shows it as scheduled with *Edit* and *Cancel*. The `send-meeting-notices` job sends it within 15 minutes of its time. (Maintainer's choice, 2026-12-17.) | 2026-12-17 |
| E16 | **A scheduled notice goes with the events that were ticked** and doesn't change them when it sends (maintainer, 2026-12-17). To change them, the Secretary edits it. This replaces bringing them up to date when it went, built first and taken out before review: the Secretary should know exactly what goes out. | 2026-12-17 |
| E17 | **Less than 24 hours before the meeting is a warning, not a refusal.** A notice sent or scheduled that late saves and sends, and the page says the bylaws ask for 24 hours. | 2026-12-17 |
| E18 | **The Secretary is nudged 48 hours before** a meeting with no notice written or scheduled, by an email to `EMAIL_TARGET_S` (the Secretary's list, so it follows elections). Once per meeting. (Maintainer's choice.) | 2026-12-17 |
| E19 | **Only General and Exec meetings need 24 hours' notice** (maintainer). Which types do is `MeetingType.notice_required`, ticked for those two by a data migration and changeable in the admin, not a list in code. The warning (E17) and the nudge (E18) apply only to them; any meeting's notice can still be scheduled. | 2026-12-17 |
| E20 | **The meeting notice's starting words are a letter too** (maintainer, 2026-12-17): a new notice's subject and message start from it, with `{meeting_type}`, `{date}`, `{time}` and `{place}` filled in, and the Secretary changes them before sending. It is edited from the meeting notice's row on the Emails page. | 2026-12-17 |
| E21 | **A new notice starts on the default list, with the events from the meeting on ticked** (maintainer, 2026-12-17). The default list is a *Default* tick on mailing lists in the admin, set on LNL General Body (`lnl-news@wpi.edu`) by a migration, not an address in code; the old code made "LNL News" at a wrong address (`lnlnews@wpi.edu`), which 57 notices went to from 2022. In the last 80 notices the Secretary listed 22 of 286 events from before the meeting and 292 of 527 from after it, so only those from the meeting on start ticked. (*Select all* and *Select none* were built and taken out: the right ones are already ticked.) Dates in meeting emails are written the US way (Wednesday, January 14). | 2026-12-17 |
| E22 | **The client is never emailed by the site about a decline or a cancellation** (maintainer, 2026-12-17: "those emails should be human"). The two notices and the decline and cancel forms' "Email the contact" boxes are removed; the page says to tell the client yourself. So they are not letters (E5 listed them). | 2026-12-17 |
| E23 | **A letter can be a part of an email.** The crew chief's resources, the survey's opening and the report reminder's paragraphs are drawn inside their own templates by ``{% letter %}``, which keep the logic (chief or crew, report or hours, the buttons). The bill drafts are plain text, as the Treasurer edits them before sending. Owners: the VP's letters need `events.approve_event`, the Treasurer's `events.bill_event`. Every officer holds both in the default groups. | 2026-12-17 |
| E14 | **A message passed in code is plain text.** The HTML part escapes it, so a name typed by a client can't put markup in an email. The two PIT emails, the only ones that wrote HTML into their message, now write plain text with the links spelled out, and meeting invites moved from the bare `email_basic` onto the shared layout. | 2026-12-17 |

## Phases

### Phase 1: the new look

- Write the new `email_base.html` and the shared pieces (E1 to E3).
- Move every HTML email onto them and tidy every text part (E4). Remove `email_selfmember` and the unused placeholder blocks.
- Fix the welcome email's margins, greeting (E9) and links (E10).
- Add a preview page that renders each email with invented data, for whoever can edit emails or `is_superuser`, so a change can be looked at without sending.
- Tests:
  - every email renders, HTML and text
  - no image or style is loaded from another site
  - no fixed pixel width wider than a phone
  - the opt-out link is right (#995)
- Check the pictures at desktop and phone width, and in Outlook's no-`<style>` case: render with the `<style>` block taken out.
- Update `DESIGN.md` ("Emails and PDFs") and `docs/reference/emails.rst`.

### Phase 2: editable letters, starting with the welcome email

- Add `emails.Letter` and its migration, the substitution, the warnings, and the shared editor with preview, test send and history (E6 to E8).
- The welcome email becomes the first letter, edited from a *Welcome email* view on the Secretary tab. `{meetings}` is filled from the term's meetings (plan [term-meetings.md](term-meetings.md)).
- Write help for the Secretary in `docs/help/`.

### Phase 4: notices sent at a set time, and the nudge

Built before Phases 2 and 3, because it fixes a bylaws problem and needs nothing from them (maintainer's choice, 2026-12-17).

- `send_at` on `MeetingAnnounce` and `CCNoticeSend` (empty once sent), `notice_nudged` on `Meeting`, and `notice_required` on `MeetingType`. One schema migration, and one data migration ticking General and Exec.
- *Send now* and *Schedule* on both notice forms (E15), the warning (E17), and *Edit* and *Cancel* for a scheduled notice on the meeting page.
- `meetings/notices.py`: the events offered and sending, shared by the views and the jobs.
- Jobs in `meetings/jobs.py`: `send-meeting-notices` and `nudge-meeting-notices` (E18), every 15 minutes.
- Tests, `docs/reference/meetings.rst`, the help page, and the jobs table in `docs/develop/deploy.rst`.

### Phase 3: the other letters

- Move the first-time crew chief resources, the survey, the report reminder, the client's declined and cancelled notices, and the bill's default message onto `Letter`, each on its owner's page (E8).
- The client notices still go through `events/notices.py`, whose rows take their subject and body from the letter instead.

## Follow-ups

- **To do before the deploy: review and update the words of every email** (maintainer, 2026-12-17). Phase 1 only tidied them lightly. Go through each email in the preview (People, *Emails*) with the officer it belongs to: whether it is still right (rooms, addresses, links, who to write to), still needed, and says it plainly. A letter's words are changed on the site with *Edit* by its officer, before or after the deploy. A change before the deploy can also go into a new seed migration so fresh installs match. Any other email's words are changed in its template or in code (`events/notices.py` and the senders listed under "What is there now").

## Progress

- 2026-12-16: plan written with the maintainer's choices (E1, E5, E8). Nothing built.
- 2026-12-17: Phase 1 built, waiting for review. A new `email_base.html` with inline styles and the shared pieces in `site_tmpl/emails/parts/` (title, heading, button, event details); every HTML email and the billing digest moved onto them; every text part unescaped and tidied (`generators.render_text`); `email_selfmember` and the unused placeholder blocks removed; the welcome email greets by nickname or first name with `mailto:` links. Fixed on the way: the bill's text part now has the payment link's verification code, the crew list's text part showed no additional message, and the drafts of the bill's message no longer turn `&` into `&amp;`. The preview is at People, *Emails* (`emails/previews.py`). Tests in `emails.tests`. The wording is lightly tidied only; the letters' words become editable in Phase 2.
- 2026-12-17: Phase 4 built. `meetings/notices.py` (events offered, sending), `meetings/jobs.py` (`send-meeting-notices`, `nudge-meeting-notices`), *Send now* and *Schedule* on both notice forms, *Scheduled* with *Edit* and *Cancel* on the meeting page, migrations `meetings` 0008 (fields) and 0009 (General and Exec need notice). Dev data showed why: of 770 notices, most went 22 to 30 hours before the meeting, some under 24. Tests in `meetings.tests.ScheduledNoticeTest`.
- 2026-12-17: Phase 2 built. `emails.Letter` (migration `emails` 0008, seeded by 0009 with the welcome email's wording from its template and the meeting notice's starting words), `emails/letters.py` (the kinds, placeholders, warnings, Markdown to HTML with inline styles and to text), the editor at People, *Emails*, *Edit* (live preview, test send, history, put back), `emails/email_letter` in place of `email_welcome`. The welcome email (`accounts.views`) and a new meeting notice's subject and message (`meetings.forms`) take their words from it. Help: `docs/help/accounts/edit-emails.rst`. Tests in `emails.tests.LetterTests` and `LetterEditorTests`. Then (E21): the default mailing list (`meetings` 0010 and 0011), the events from the meeting on ticked, a scheduled notice keeps the events that were ticked (E16), US dates in meeting emails, and `{meeting}` renamed `{meeting_type}`.
- 2026-12-17: Phase 3 built. Letters `crew-chief`, `survey`, `report-reminder` (parts, drawn with `{% letter %}`), `bill` and `multibill` (plain drafts), seeded by `emails` 0010 with their templates' wording; the bill's and multi-bill's draft templates and the client's declined and cancelled notices are removed (E22, E23). Tests in `emails.tests.PartLettersTests`, the bill draft tests in `emails.tests` and `finance.tests.test_billing`.
- 2026-12-17: Phases 2, 3 and 4 reviewed by the maintainer on a local copy; nothing to change. They go out with the deploy (E11).
