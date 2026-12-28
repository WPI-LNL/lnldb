# Deep review, December 2026

Status: **done.** Reviewed by the maintainer 2026-12-28. Run 2026-12-20 and 21, unattended, on branch `deep-review` from `claudes-plan` at cbe011dd. Six sweeps over the whole code base, in order, one commit each: how the pages look, speed, structure, docs, permissions, and bugs. Status: **finished, and merged into `claudes-plan` 2026-12-21. Its questions were answered 2026-12-24 and 25.**

## Summary

- **Every sweep had two readers:** one found and fixed, and another, who hadn't seen the work, tried to prove the fixes wrong. What the second reader found was fixed too.
- **The whole suite:** 3,902 tests on SQLite. The only failures are the three that always fail on Windows (two WeasyPrint, one path).
- **Four migrations,** each run forward, back and forward on empty SQLite, a copy of the local database, empty MariaDB 10.5 and a copy of production's old tables and rows: `accounts` 0033 (accounts with an empty password get one that can't be used; going back leaves it), `access` 0022 (a reason's month and day limits), `events` 0097 and `finance` 0022 (help texts only). No committed migration was edited.
- **Two new packages,** `drf-spectacular-sidecar` and `html5lib`: install `requirements.txt` before starting the site.
- **Security findings aren't here.** They are in `deep-review-private.md`, in no commit. Read that file first.
- **Questions wait for an answer** (below). None of them holds up a review.

The bug sweep (Sweep 6) by severity. The older open items it went over again (163 of them) aren't counted.

| Severity | Found and confirmed |
|---|---|
| High | 6 |
| Medium | 61 |
| Low | 113 |

Severity: **high** loses or corrupts data, or stops a page people rely on; **medium** gives a wrong result or an error page; **low** is a rough edge. What wasn't fixed is under "Left alone".

### Covered

- **Pages:** 295 addresses at phone, tablet and desktop width, in light and dark mode. After the last sweep the crawl was run again on a phone and a desktop: no page crashed, no script of ours failed and nothing scrolls sideways.
- **Who gets in:** 1,360 pairs of a page and a kind of person, before and after each of the last two sweeps. No server errors. Sweep 5 changed two answers on purpose, and Sweep 6 changed none.
- **Speed:** the number of database queries on every page, and loading on a slowed-down connection.
- **Docs:** every page, docstring and comment, each read by two readers against the code.

### Not covered

- **Production itself:** a real Microsoft sign-in, the Apache settings, and `local_settings.py`.
- **Real WeasyPrint,** which only CI runs. The suite ran on SQLite only; MariaDB ran the migrations.
- **Two people at the same moment.** The locks in finance and on document versions were tested for being asked for, not by racing two real requests.
- **Scripts have no tests in the repository.** The report autosave and the other changed scripts were run by hand in headless Chrome.

---

## Fixed

| Sweep | What changed | Commit |
|---|---|---|
| 1. Pages | Controls big enough for a thumb, long tables readable on a phone, nothing overlapping or sliding sideways | 0a7fb54b |
| 2. Speed | About a third as many database queries over all pages (a big client's page went from 2,965 to 29), and the site opens about twice as fast on poor wifi | c8b332f6 |
| 3. Structure | Long functions and the event page split into named pieces, finance's encumbrance rules out of the views, repeats merged, unused code removed. The pages stayed the same | 9f6fdcd7 |
| 4. Docs | Every page, docstring and comment brought in line with the code, and a new help page for radios | 06fec358 |
| 5. Permissions | Each page and form asks for its permission in one place, sign-in and typed text follow stricter rules, and changes to the books take turns | 35c55152 |
| 6. Bugs | Below | The commit that adds this file |

### What Sweep 6 changed that you will notice

- **Owed by clients is lower, and right.** A payment on a multi-event bill filed against one of its events now pays for the others too. The dashboard counted those as owed. The new figure was checked by adding up the bills by hand.
- **A correction billed after a payment** can be paid: the client's worktag form goes by the latest bill, as finance's pages do, and so does the warning about unpaid bills on Confirm. The event itself still says Paid once any bill is, as decided 2026-12-16 (Sweep 6 had changed that, and it was put back).
- **Films' payments** count for the film on the Projection side of finance's reports.
- **Refunds and encumbrances:** changing a refund's purchase or amount moves the encumbered money with it, and matching a page of purchase orders settles every line.
- **An event's times** are checked only when they change. An event can't end before it starts.
- **Retired choices stay:** a place, room, kind or film format no longer offered isn't cleared from a row that has it.
- **A form that ends in an error page saves nothing.** A meeting notice the mail server refuses is sent again, and reminders are too.
- **Reports:** a typed report survives a failed save, a closed page and a change of whose report it is.
- **Open positions** offer every booked department that has no crew chief.
- **Search** finds a whole email address, names in every alphabet, and a record with one word in its name and another in its text.
- **A date of 9999-12-31** in a filter no longer gives an error page.

Each has a test unless it is only words, a script or a sort order.

---

## Questions for the maintainer

**Answered 2026-12-24 and 25:** see `maintainer-answers.md`.

Each has the choice I'd make first. The ones about who may see or do what are in the private file.

### Records to put right by hand

1. **75 events have a second bill that was never marked paid,** 67 of them for the same amount as the paid first one, mostly from 2014 and 2015. I'd mark or delete the duplicates.
2. **Other rows already wrong:** events that end before they start, extras entered twice, one negative hours row, 14 accounts with no email, and one with class year 2092. I'd fix these in the admin.

### Finance and events

3. **Emailing a bill whose amount no longer matches the event** only warns. I'd keep that.
4. **The correction of a paid bill from before ISD numbers were kept** shows as Ready to bill until its number is recorded. I'd accept that.
5. **Reprice clears a number of weeks someone typed.** I'd keep it: the page says so and shows both prices.
6. **Open positions offers the other uncovered departments** while one chief is wanted. I'd keep it.
7. **The admin lets the last main location role or client-facing event kind be deleted.** I'd refuse that.
8. **A second press more than six seconds after the first** still sends a form twice. I'd leave it.
9. **The projectionist PDF lists alumni with PP under In Training.** I'd leave them out.
10. **The office hours reminder** isn't tried again when its email fails. I'd try again.

### People and meetings

11. **Membership suggestions** find PIT 1 and the general meeting by name, and keep their counts in code. Home finds the general meeting by name as well. I'd make them admin settings.
12. **Staying active counts hour entries, becoming active counts events.** I'd count events for both.
13. **A new account with no email gets `<username>@wpi.edu`.** I'd keep it, and say so on Add person.
14. **The Secretary's lists:** sort them by surname? I'd say yes.
15. **Changing a weekly meeting that has been made already** has no box for the new end time. I'd add one.

### Pages

16. **My events, training sessions and the Unaffiliated list** (about 3,000 people) have no pages. I'd add the pager to all three.
17. **PIT Complete** is one tap, beside Cancel. I'd ask first.
18. **Remind on Pending review** sends at once. I'd leave it.
19. **"Files" and "Attachments"** both name the same thing. I'd say Files everywhere.
20. **The Welcome letter mentions a Subscribe button** the public calendar doesn't have. I'd change the letter.
21. **Links on the public calendar lead to the login page** for visitors. I'd drop them there.
22. **Finance's Edit buttons are gray,** and `DESIGN.md` says blue. I'd change `DESIGN.md`.
23. **Hall of shame** lists people who are missing no reports, and nothing links to it. I'd hide those people and link it from Reports.
24. **The welcome page shows at every login** until it is finished. I'd keep it.
25. **The calendar's month and week views are dense on a phone.** I'd open the list there first.
26. **The letters' history shows only subjects.** I'd leave it.

### Code and server

27. **Split the largest files?** `finance/models.py`, `finance/forms.py`, `events/models.py` and `events/forms.py` each hold several subjects. I'd do it one at a time, when no other branch touches them.
28. **Three WSGI files:** `wsgi.py`, `lnldb/wsgi.py` and `passenger_wsgi.py`. I'd check which the server loads and delete the others.
29. **Apache's compression and caching lines** in `docs/develop/deploy.rst` still have to be put on the server. Part of Sweep 2's gain waits for them.
30. **A profile asks Slack twice while it loads.** I'd load that part afterwards.
31. **Slack is ending `files.upload`,** which `slack` uses. I'd move to `files_upload_v2`.
32. **MariaDB in CI?** I'd add it.

---

## Left alone

- Finance reads typed row numbers in about 20 places with a looser check than `helpers.util.row_id`. A strange one can still give an error page there.
- A credit with two refunds of the same purchase, both changed in one save, can put too little back on its encumbrance. The split page can't make that case.
- When a weekly meeting changes day in the last week of a term, nothing says that no meeting could move.
- A form that fails after its email went out can send the email twice when it is tried again.
- Four tests use dates in 2030 and will need new ones by then.
- Tidying that changes nothing for anyone: repeated small helpers, imports and blank lines.
