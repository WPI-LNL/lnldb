# Card access

WPI's access levels for LNL and who holds each, the bulk requests to the Student Activities Office (SAO), temp IDs and cards, and the lockbox's key rings. `docs/reference/access.rst` explains how each works, and any change updates it. The decisions are in `docs/plans/access.md`.

## Rules that are easy to break

- **LNLDB doesn't open doors.** WPI's system does, and this records what LNL asked for. Someone's access here (`status`, `ends`) and what WPI has (`in_wpi`, `wpi_ends`) are different facts, kept in step by `Access.save`. Don't set one side alone, or with `update()`.
- **Take access away with `removal.remove`,** and undo it with `removal.keep`. Access WPI has waits for the next bulk request; access never sent goes at once.
- **A bulk request never changes once it is made,** and neither does its file. A correction goes in the next one. It holds WPI IDs, so the file is private.
- **Move a key ring only with `lockbox.move`,** which logs it and checks the box. A hand-off happens away from the box and checks nothing. The President is in charge of keys and card access, so a missing ring is told to the President's list (`tell_president`).
- **Hand over and change a temp card with `tempids.hand_over` and `tempids.change_card`,** never by editing the row.
- **Nothing here is seeded.** Levels, reasons and rings are the club's own, set in the admin. Never write a real door, level or WPI ID in the repository.
- **A reason that ends at graduation or next year has its own month and day,** set in the admin. Never write the date in code.
- **Card readers and the keys on a ring stay out.** They are in the club's wiki.
