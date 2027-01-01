# The maintainer's answers

Asked 2026-12-24 and 25, while the agent files were checked against the code. Status: **answers recorded, and built 2026-12-25** ([maintainer-changes.md](maintainer-changes.md)), except the names read by code, the last section, what is marked *By hand*, and what the two sections *Answered 2026-12-25* list as not built. Where an answer here differs from an older plan, a review or the code, this one is newer and wins.

*Change* means the code did something else when this was asked, and what follows it is how it was then. It has been changed since. *Keep* means the code is right and must not be "fixed". Answers about security are in a private file, not here.

## How work is done

- **Branches come off `claudes-plan` and go back into it.** There is no `dev` branch. What follows the deploy isn't decided.
- **CI runs by itself only for `master` and a pull request into it** (2026-12-28, to save Actions minutes). `claudes-plan` runs it by *Run workflow*. Agents run the full suite themselves.
- **Never commit without being asked,** each time. The migrations are collapsed once before the deploy, when the maintainer asks, and never otherwise.
- **The maintainer is the current Webmaster.** Finance's rules change through them too; they speak with the Treasurer.
- **A plan file is for work that takes several sessions or has decisions to record.** One phase at a time unless asked for more.
- **Several sessions work here at once:** each takes a worktree of its own.
- **No hardcoded vocabularies,** still. A list found in code is a debt to fix, not an exception. The membership numbers are settings, and group names, PIT short names and service category names are read by role and purpose (`admin.md`).
- **Real data:** rooms, services and types may be real. Prices, people, clients, events and money never are, nor anything that seems sensitive.
- **Permissions go on the Officer group.** No groups for elected offices. The helper-role groups stay and hold less than Officer.
- **After the deploy:** a client request form, equipment checkout through Snipe-IT, and more Slack. Also gear values, the rental price list, wear and depreciation, all read from Snipe-IT once it is accurate (`pricing.md`, 2026-12-27).

## Events

- **Paid goes by the latest bill everywhere.** *Change:* an event's status (`BaseEvent.paid`) says Paid when any bill is paid. This replaces the decisions of 2026-12-16 and 21. First put right the old events with an unpaid second bill (*By hand*, below), or they turn unpaid.
- **Checking out of a closed event is allowed,** so hours aren't lost. Checking in isn't. Keep the code; the warning on Close says otherwise (*change* its words).
- **Reprice is for officers.** *Change:* a crew chief can do it.
- **A crew chief who isn't Active, Alumni or Officer** can be saved past a warning. *Change:* refused today. Associates are refused (answered 2026-12-28, below).
- **Typed hours and crew chief reports are in the event's history.** *Change.* Sign-ups needn't be.
- **Only a film is Projection's.** Keep.
- **Anyone who can sign in may check in to a Public event,** since new people aren't members yet. Keep.
- **The site emails a client nothing about a confirmation, a decline or a cancellation, and no quotes.** It makes the quote; a person sends it. Keep, and don't build drafts.
- **Only LNL cancels an event.** Keep (the maintainer, 2027-01-01). The change answered here on 2026-12-25, letting a client cancel their own until it starts, was dropped: only officers cancel (`events/perms.py`).
- **Every chief owes a report, lead or not;** one for the group when chief of a group; none for a kind that needs none. *Lead* is only a label. Keep.
- **2012 events can be edited, never made.** Keep.
- **Edit emails:** *change.* The VP's list hears of big changes at once (date, place, charges, a cancellation) and of the rest in one daily summary, and nobody is emailed about their own edit. File changes still go to every chief.
- **A multi-day event is usually a group billed on one multi-bill,** but a group can also have several bills, for different clients. Don't assume one bill per group.
- **Setup and Strike stay public** once confirmed, as they are set. Links on the public calendar stay, though they lead a visitor to the login page. Keep.
- **The Workorder PDF button on My workorders goes.** *Change:* a client is offered it and refused.
- **Workorder PDFs go everywhere** (2026-12-27). The crew's emails and report reminders carry the link to the event, and the crew's keep the calendar invite. *My workorders* is *My requests*. The survey's old answers about the workorder form stay.
- **The calendar's box says *Canceled*,** not *Canceled or declined*. *Change.*

## Finance

- **Only an open request fills from the memo.** A closed one gives a warning. Keep.
- **Legacy money on the Projection side** needs only the note and the ledger's badge. Keep.
- **An encumbrance stretches by up to 10% of the charge.** Built: it and the 25% within which a queue row warns are two settings on *Finance configuration*.
- **Fixed rules, not checks:** an event in a group, on a multi-bill or marked No bill needed gets no bill of its own, and a paid bill is marked unpaid before it is edited. Keep.
- **Closing from the Billing page while money is owed** can be saved past with a reason. *Change:* refused today.
- **An event that needs no bill closes itself; a paid one waits for a person.** Keep.
- **Confirming the worktag can be skipped with a reason.** *Change:* never skippable today.
- **SGA-funded shows pay for rentals and one-offs only, with no rental fee,** and everyone else pays in full, whatever kind of client. It goes by the event because a student organization can hold an event SGA says LNL has to charge for, and because the bylaw that stops LNL charging (campus-wide service neutrality) could be amended. Keep.
- **Event costs wait on every fund that carries forward,** Legacy and the Mandatory Transfer. Keep.
- **Forecasting may come back, and so may an expense linked to a multi-bill.** Don't build either unasked. Still rejected: automatic history, a separate revenue section, typed expected income, and an extra bill for added charges.
- **Finance looks like the rest of the site.** `DESIGN.md` decides, not rules of its own. *Change:* its Edit buttons are gray and should be soft blue, and its charts use a purple.
- **An invoice carries no date to pay by,** and *Money in* may go below zero in a month SGA took money back. Keep.

## Analytics

- `view_analytics` is enough to see billed amounts. Keep.
- **Finance or Analytics goes by who it is for** (2026-12-27). Finance has what the Treasurer needs to do the books, and statements made from them. Analytics has what exec uses to decide, money trends included, so three of the finance dashboard's panels moved there.
- **Analytics may show yearly totals of the ledger** to someone who can see the books (2026-12-27), and never a line of it. It read none of it before.
- No forecasting unless asked. A small chart that helps the task at hand may be proposed and added. Film attendance waits.

## People, meetings and access

- **Membership numbers** (Active: 5 events, 3 meetings and PIT 1 in 17 weeks; Inactive: under 4 hour entries and under 4 General meetings in 8 weeks) are right and become settings. *Change.*
- **The Django admin is the way through** for the odd case: it may revoke with no reason or move a member's radio with no log. Keep.
- **A session's training type** changes in the admin and not on the site. *Change:* it is the other way round.
- **A typed WPI ID has nine digits.** *Change* on Edit profile; the directory may still hand over fewer.
- **Active members may see a laptop's administrator password.** *Change:* the help page and the seeded groups say officers only.
- **New meeting types start on the public calendar,** 24 hours' notice covers General and Exec and only warns, and notices have public pages. Keep.
- **The CPD authorization page is open to any signed-in account.** Keep.
- **A missing key ring emails the President's list,** lnl-p@wpi.edu, because the President is in charge of keys and card access. *Change:* it goes to exec's list.
- **An office hours reminder whose email fails is tried again,** and changing a weekly meeting already made offers its new end time. *Change.*
- **The admin refuses to delete the last main location role or the last client-facing event kind.** *Change.*
- ***Complete* on a PIT request doesn't ask first.** Keep.
- **`lnl.wpi.edu/crew`** is a redirect on the server to `/db/events/crew/self-service/`. That address must keep working.

## Pages

- **On-page text is terse:** status lines, badges and empty states in the fewest true words. *CC* is fine for members. A warning keeps its consequence, and public pages stay friendlier.
- **Long lists are paged, and their search box looks through every row on the server.** *Change:* All members (which until now was to stay on one page), My workorders, finance's Events tab, Billing's *Paid* and *No bill needed*, a laptop's look-up log, training sessions and Unaffiliated members.
- **Red:** a link removes a row, a tinted button turns something down, a solid one is the last step of anything hard to take back.
- **A filter's button says *Show*** unless another word fits better for a reason, as *Find* does where the page looks for something to add.
- **Phones:** the pages used on phones are Home, events, calendar, crew, meetings, trainings, profiles, projection and films. Finance and analytics needn't be polished for one.
- **On a phone the calendar opens as the list.** *Change.*
- **The Hall of shame stays unlinked,** for those who know its address. Keep.
- **Files are *Files* everywhere,** never *Attachments*. *Change.* The Secretary's lists of people go by surname. *Change.*
- **LNL's yellow is #FFF204,** everywhere. *Change:* the site has #ffe303 and emails #ffff00.
- **The meeting form lists its sections at the left** like every long form. *Change.*
- *Change:* fourteen page subtitles that say what the page is for; profile links that refuse the reader; a tag's note that opens only on hover; *Student ID* in the admin and *Student information* in the wizard (*WPI ID*, *WPI information*); two *Email client* buttons on a multi-bill; *(license expired)* beside alumni on the projectionist PDF; no icon for crew chief reports in search; the footer's Help link (to the user guides); survey answers that can be deleted in the admin.

## Code

- *Change:* jQuery UI cut down to Autocomplete; Google Analytics out of the docs; the typed `https://lnl.wpi.edu` links in `meetings/views.py` and `projection/views.py`; `csv_response` out of a finance view; `User.owns` and `User.orgs` with watson; the author line in `events/tests/__init__.py`; real figures and names in finance's docs and comments replaced by invented ones.
- By hand, development databases: the old analytics tables.
- By hand, production: old events with a second bill never marked paid (mark or delete it), events that end before they start, extras entered twice, a negative hours row, accounts with no email and an impossible class year.
- Before the deploy, open in a browser: multi-bill charges, Keys and Radio checkout, Billing, the meeting form.
- **The rest of `deep-review-2026-12-21-2.md`'s questions:** its suggestion to keep what is built is approved. So are those of `deep-review.md` that no line here names.

## Answered 2026-12-25, in the afternoon

The questions of the fourth deep review (`deep-review-2026-12-24-2.md`). *Build* was a change; *Keep* means the code is right. **Built the same evening,** except: what Outlook wants in an invite (it waits for a test send), the 2025 invoice's font (it waits for a bill drawn by CI), and docutils and Pillow (the next round of updates). The admin work with Workday's fund types was built the next day (`admin.md`).

**Events**

- *Build:* moving an event on Edit moves its parts and its crew's call times by the same number of days, and says so.
- *Build:* everyone on its crew and signed up for it hears that an event moved, not only its chiefs.
- *Build:* a client reads words of its own before the review too, never the officers' to-dos.
- *Build:* *Upcoming* leaves out every canceled and declined event. They are under *Called off*.
- *Build:* the payer's people see an event's billing and quote on the site.
- Four that the maintainer wasn't sure of here (a second survey, odd dates, a reminder for someone not on Slack, old gear prices) were answered in the evening, below.

**People and meetings**

- *Build:* a deactivated account counts nowhere: not toward quorum, in the pickers, as an event's chief or for reminders. The quorum figure changes that day.
- *Build:* wherever two people can edit one record, the page warns that it changed since it was opened, as an event's pages do. Minutes, profiles and ledger entries are the known ones.
- *Build:* moving or deleting a meeting whose notice went out warns, with a link to write a new one.
- *Build:* changing a meeting's type offers, with a box to tick, an email to the new type's list and a cancellation to the old one's.
- *Build:* a trainee sees, changes and cancels their open PIT requests, and the other side is emailed about a cancellation.
- *Build:* a warning when someone gets an officer title without the Officer group. A first name is required on Edit profile, and a failed save doesn't show the unsaved name in the title.
- *Build:* what Outlook wants in a calendar invite (`SEQUENCE`, `ORGANIZER`), with the crew invites, after a test send.
- *Build:* *Add to calendar* on a public notice works for anyone, signed in or not.
- `edit_mdc` is for both Officer and the Repeater Manager. *Build:* give it to existing databases' Officer group.
- Card access that was removed is not offered again on the site. *Keep.*
- Three that weren't decided here (a crew list scheduled after its meeting starts, one with nothing ticked, a meeting under way) were answered in the evening, below.

**Finance**

- *Build,* each a check that can be saved past: a reason for a bill below zero, a question before billing a canceled or unreviewed event, and a word that a second *New bill* replaces the first.
- *Build:* billing freezes which kinds of service a discount covers. Bills from before prices were kept stay as they are.
- *Build:* no year or side picker on forms and records it doesn't change, and the multi-bill list follows it.
- *Build:* a few words on events of a paid multi-bill that also have an unsent bill of their own.
- *Build:* the weekly billing digest lists the newest open events and counts the rest.
- *Build:* Billing lists canceled events with costs nobody has billed.
- *Build:* Balances says how much is encumbered with no fund, with a link.
- *Build:* a warning when a new encumbrance matches one already there. It can be saved anyway.
- *Build:* Workday's fund types become rows edited in the admin.
- A queue row waits 30 seconds. *Keep.* No sentence on paying in a 2012 event's bill email. *Keep.*
- LNL has no SGA budget yet; one could come in FY28. Drop the reference's line that the events app holds no bills from before FY25.

**Words and looks**

- *Build:* "organization" on a client's own pages and "client" on officers'. "Owner", never "person in charge".
- *Build:* sentence case for *Awaiting payment*, *To be billed* and *No bill needed*; *Clients by type* on the dashboard; *This entry* for *Subledger metadata*; no "Are you sure you want to proceed?" on the import's warning.
- *Build:* darker borders on inputs and selects only; tables of lines stack on a touch tablet, and *Bulk add films* and a notice's events on a phone; links 38px tall on touch; the 2025 invoice's font, after looking at a bill drawn by CI.
- Anything else in the review's layout list that makes a page easier to use may be done without asking.

**Code and the deploy**

- **A migration never seeds** (2026-12-28, replacing "seeded data stays in the migrations for now"). The club's lists are in each app's `reference.json`, loaded by `load_reference` after every `migrate`; only a change to a row production already has is a rows migration. Invented records for developing on are in each app's `devdata.py` (`manage.py devdata`). The fixtures are gone. `dev-data.md` has the decisions.
- **The admin is to be clean, powerful, easy to use and in control of everything.** Nothing is hardcoded without a really good reason. The review's session does this work, and takes the names read by code with it.
- Close the site in Apache while the deploy migrates.
- *Build:* object rules in a fixed order, cheapest first; the rules in `finance/billing_forms.py` moved to `billing.py`; docutils and Pillow updated with the next round; the `ProjectTags` picker and the five Slack settings no code reads removed.
- Where Dependabot should point, and the dash in the online location's name, were settled in the evening, below.

## Answered 2026-12-25, in the evening

All of it is built, the help page's hyphen included.

- *Build:* undoing a ledger entry in the admin when its amount or Workday line has changed since is allowed, with a warning that its encumbrance and line then have to be put right by hand.
- Putting back an old version of an event that still exists stays refused in the admin. *Keep.* A deleted event can still be recovered.
- **Both client warnings.** *Build:* a warning when an event or bill would charge a client that counts as a student organization (an event's Edit page already gives one, ``events.clients.sga_warning``). *Keep:* the one on a client's page when its category and its Workday fund disagree. Asked twice; this is the later and clearer answer.
- *Build:* on Edit and Services, a save is stopped only when someone else has changed the same box since the page was opened. Confirm and Review still tell of every change.
- *Build:* an event put back to Confirmed that then happens sends its client a new survey only if the first was never answered.
- *Build:* a question before saving an event more than two years ahead or more than a year back. Saving again goes through.
- *Build:* a crew list can be scheduled for a time after its meeting has started. A meeting notice still can't.
- *Build:* a question before sending or scheduling a crew list with no events ticked. It can be sent anyway.
- *Build:* a meeting under way stays with the upcoming ones on the Meetings page until it ends.
- Old prices on the pull list of a rental that became an ordinary event stay stored, hidden and not charged. *Keep.*
- **Slack is for later.** The maintainer: "All of the Slack integration in the DB needs work/thought, flag it for the future". So what happens to a reminder for someone who chose Slack alone and isn't on it stays as it is. See number 10 below.
- **Dependabot stays as it is.** Change nothing.
- The online location's name has a plain hyphen, `Zoom - Virtual Meeting`. *Build:* correct the long dash in `docs/help/meetings/meeting-details.rst`.

## Answered 2026-12-26, on the admin

All of it is built on `admin-panel` (`admin.md`, A7 to A9).

- **Officers are trusted.** "In general, officers should be able to edit anything, except for things that will potentially break things, which only superusers should be able to do." That covers deleting too. The AVP can edit anything officers can that is about events.
- *Club details* and *Event rules* are for any officer.
- Officer positions stay with superusers, and officers lose the permission to add one.
- Key rings and radios go by permission, whatever group someone is in. *Keep.*
- LNL's own client is put in *LNL itself* by hand, after the deploy.
- Before the deploy, the server's settings file is compared with the repository's (`deploy.md`).
- **Where Dependabot points is open again** ("TBD"). Change nothing until it is decided.

## Answered 2026-12-28, after the fifth deep review

- **Officers may look at groups in the admin and don't delete accounts.** Only a superuser changes a group. *Built,* accounts 0042.
- **A projection license is valid on its last day,** as trainings and card access are. *Built.*
- The review's other questions wait (`deep-review-2026-12-27.md`, 3 to 12).

## Answered 2026-12-28, after the fifth deep review

- **Notifications:** someone who chose Slack alone and isn't on Slack gets edit notices and report reminders by email, as every other message. Status changes are for the crew chiefs who tick Status, as the Preferences page already says.
- **Groups:** an event added after the group's one survey went out is allowed, with a warning. Groups made before the box existed start with it off (events 0125).
- **Crew posting:** posting for stagehands needs a confirmed event, like the other posts.
- **The fifth deep review's questions** are answered in `deep-review-2026-12-27.md`.
- **The deploy:** HSTS and an Apache limit on login attempts a week after the deploy. The reprice email says why. A laptop password page opened as an address goes back to the list. `/api/v1/events` gives at most 200.
- **MCP** waits until after the deploy.
- **SGA-funded bills** charge sub-rentals and transportation in full, as they do now: SGA covers LNL's own work and the sub-rental fee, and LNL doesn't pay for what it hires in.

## Answered 2026-12-28, stepping through what was open

- **Associates can't be crew chiefs,** not even past the warning, on the crew form or Crew wanted (`crew.refused_chief`). They still can't use the people pickers, radios or key rings. Anyone else who isn't usually a chief is still a warning. *Built.*
- **ATD, Away and Inactive have what production gives them.** The fixture gave ATD the laptop user password and Away the laptops page, which they have through Active anyway, and Inactive the events list, which they shouldn't see. All three are taken out (accounts 0045). *Built.*
- **Only officers change an event's charges.** Crew chiefs see them and ask. They also no longer move a confirmed rental's dates or the start of an event that has begun, which go with the price. *Built.*

## For the other developer

The maintainer wasn't sure of these and asked to save them. Nobody has decided them, so ask before building on any.

1. ~~**Associates:** may they be crew chiefs, past a warning, be found in the people pickers, or hold a radio or key ring?~~ Answered 2026-12-28, above.
2. ~~**Charges:** crew chiefs can change an event's. Should only officers?~~ Answered 2026-12-28: officers only.
3. ~~**Slack uploads:** move to Slack's new upload method (`files_upload_v2`), since Slack is ending the one the site uses?~~ Answered 2026-12-28: nothing sent files any more, so the upload code was removed.
4. ~~**The largest files:** split finance's and events' models and forms, one at a time?~~ Answered 2026-12-28: yes, now, one at a time, starting with `finance/models.py`.
5. ~~**CI:** run the tests on MariaDB, what production runs?~~ Answered 2026-12-28: yes, as a job beside SQLite, for `master` and a pull request into it only, to save Actions minutes; any other branch by *Run workflow*. *Built.*
6. ~~**A profile's Slack part:** load it after the page, since it asks Slack twice?~~ Answered 2026-12-28: yes. *Built.*
7. **Crew invites** (`crew-invites.md`): answered 2026-12-28 and built. Kept here only as the record.
8. ~~**Event series** (`event-series.md`): its five questions.~~ Answered 2026-12-28: a someday idea, for both crew chiefs and officers; the old link stays deleted.
9. ~~**Development data** (`dev-data.md`): who runs the export?~~ Answered 2026-12-28: the maintainer, on a copy made from a dump. The plan is rewritten with the rest of that day's answers. Which rooms and services count as in use is decided from the first export.
10. **Slack as a whole** (flagged by the maintainer 2026-12-25; a long-term pipe dream, 2026-12-28): all of the site's Slack integration needs thought before more is built on it. Numbers 3 and 6 belong to it, and so does what to do for someone who chose Slack alone and isn't on it. That last part is done (2026-12-28): when Slack can't find them, they get the email.
