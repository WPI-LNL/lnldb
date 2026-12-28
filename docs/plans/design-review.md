# Design review of every page (2026-12-26)

Status: **done 2026-12-27, reviewed by the maintainer 2026-12-28.** Asked for by the maintainer: go over every page, check it against the impeccable design rules and `DESIGN.md`, and make the whole site consistent, or write down where something should differ. It starts from `claudes-plan` at ff884b57, once finance's own page pass had landed, so it covers finance too.

## How it was reviewed

Every page was photographed on a copy of the database, in light and dark mode, at desktop and phone width, and every picture was looked at: about 1,500 pages and states. Twenty-six readers then took one part or one subject each.

- **By area:** event lists and clients, an event's record and forms, home and the public pages, people and analytics, access, meetings and projection, finance (three readers), the Django admin, emails and PDFs.
- **By subject, across the site:** buttons, page headers, words, forms, tables, menus and dialogs, spacing, the stylesheets, dark mode, phones (two readers), what each role sees, empty and very long data, accessibility, scripts and loading, and every sentence of `DESIGN.md` against the code.

Most pages already followed the rules. What was off was mostly one job done several ways, such as five gaps between Save and Cancel, and a handful of real faults.

## The worst of what was found

1. The purple Projection bar was missing from films on every calendar: another rule beat it.
2. A keyboard user could not leave the text editor, so never reached Save.
3. The keyboard's focus was nearly invisible on tabs, buttons and the black bar.
4. Save covered the focused box on long forms.
5. In a table of lines, a refused box didn't say why to a screen reader.
6. Text selected in the editor could not be read in dark mode.
7. The admin's lists opened already scrolled down, with their titles out of sight.
8. A box in finance's queue that failed a check stayed gray.
9. The Surveys tab was blank with no answers, and a revoked training still showed a running date.

## Decisions

Each is the site's most common way of doing it, or what `DESIGN.md` or `maintainer-answers.md` already says. The rules themselves are in `DESIGN.md` and `docs/develop/front-end.rst`; this is why.

1. **The main button comes first at the left, then Cancel, then a quiet Delete.** The rest of the site did this and finance did the reverse. Nobody had asked for finance's order, so finance follows the site.
2. **A form's foot has no line, unless it stays at the foot of the screen.** There the line parts it from the form scrolling under it.
3. **One gap over a section: 1.75rem.** There were seven.
4. **A page's title is the words of the button that opens it,** without the record's name when the way back says it. The browser's title keeps the name, because a tab has no way back.
5. **Add, never New or Create.** *Save changes* when editing, *Add ...* when making.
6. **Decline, never Turn down,** and it is tinted red on the page that finishes it too. Solid red is only for canceling, deleting and removing.
7. **A refused form says so at its top,** with how many boxes need fixing and where. The event form did; the others take the same piece.
8. **The keyboard's focus is one solid outline everywhere,** yellow on the black bar.
9. **Tab leaves the text editor.** It no longer indents a list.
10. **Labels sit above their boxes everywhere,** finance's entry page included.
11. **Analytics' and the film list's facts go in the line under the title,** not inside it.

12. **Get started stays the one yellow button.** It is the only button on the welcome page, on black, and `DESIGN.md` names it as the exception.
13. **Edit event shows what a person can't change in gray,** as it did before the review. The review had hidden those boxes. The maintainer wants them seen.

## Phases

1. Review and plan.
2. Fix, one owner for each set of files: shared styles, shared scripts and pieces, an event's record, its forms, lists, home and clients, people, access, meetings, projection, analytics, finance (two), the admin, emails and PDFs, and the documents and their tests.
3. Photograph every page again, compare, and fix what the fixes broke.
4. The whole test suite, then into `claudes-plan`.

## The maintainer's answers (2026-12-27)

1. A piece of an event's schedule is an **occurrence** wherever people read it, never a part.
2. **Sub-rentals** in Analytics and Finance too, not *hired-in gear*. A migration renames the kind of charge called *Hired in*, unless somebody has renamed it.
3. A crew chief report is sent with **Send report**.
4. Links inside a sentence stay as they are, told apart by color.
5. *Get started* stays yellow.
6. Edit event shows locked boxes in gray (decision 13).
7. *Ask to transfer* stays.
8. The two bill letters sign **Lens and Lights**. A migration changes the last line where nobody has reworded it.

## Left as it was

- Titles that come from a model's name in the Django admin, such as *Change 2019 event*. Renaming the model would make two permissions read the same.
- Splitting a Workday line scrolls sideways under about 1140px. It has too many columns for a narrow window, and needs a different layout.
- A short form shows its errors at the boxes only. The red summary at the top is for long ones, and for one whose reason isn't at a box.
- *Submitted on* takes two lines on two event lists. On one line, the list would scroll sideways on a laptop.
- The order of LNL contact and crew chief on the Open list, which differs from the other lists.

## Progress

- **Phase 1** done 2026-12-26.
- **Phase 2** done 2026-12-27: sixteen owners, about 475 files. New rules are in `DESIGN.md`, the pieces in `docs/develop/front-end.rst`, and the tests now fail on the faults a scan can find (old classes, written margins, inline styles, a heading cell with no scope, Cancel before the main button, and *New* or *Create* on a button).
- **Phase 3** done 2026-12-27: every page photographed again, looked at by ten readers beside the first pictures and fixed, while three others read the code for bugs. They found an email that lost the name of a person with no name on file, and a list on the event page that asked the database more as it grew. Both are fixed.
- **Phase 4** done 2026-12-27: the whole suite passes but for the three tests that always fail on Windows. On MariaDB no query was refused.
- **The answers** built 2026-12-27.
- **To run:** eleven migrations. Seven come with the review and four with the answers. Of the seven, six change only labels and help. `events/0111` gives the permission to add files to an event its new name on existing databases.
- **The PDFs checked 2026-12-28** on a Mac, from invented data: the 2025 invoice, quote and estimate, the group's quote and estimate, and the multi-bill invoice. Fixed: a long corner word (PREVIEW: ESTIMATE) pushed the letterhead off the page, an estimate said "this quote", the total and closing lines could sit alone on a page, and the multi-bill wrote dates its own way. Estimates have their own note in *Event rules*, and a group's page says when it expires (`events/0129`). Pictures in the help pages were not taken again.
