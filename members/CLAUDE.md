# Members (trainings)

Training types, sessions and each person's record. `docs/reference/members.rst` explains the rules and who can do what. Any change updates it. The plan behind the current design is `docs/plans/trainings-cleanup.md`.

## Rules that are easy to break

- **Each person has their own expiry** (`Trainee.expiration_date`), copied from the session's default when they are recorded. Validity uses the person's expiry, never the session's, and the expiry day itself still counts.
- **`current_standing` picks the record that counts** when someone has several of one type. Every list and the authorization page use it; a new page must too. A profile lists every record.
- **The trainer check is overridable**, not a refusal: *Record anyway* for a new type's first session or a trainer whose record isn't in the database. Keep that way through.
- **Revoke and restore** each need a reason, and restoring keeps both reasons in the person's notes. `Trainee.revoke` and `Trainee.restore` do it; anything new that revokes or restores calls them. The admin can revoke with no reason, on purpose: it is the way through for a fix.
- **A session's training type** changes in the admin and not on the site.
- **Why a training was revoked, and a person's notes,** show only where `Trainee.tells_why` says: the person, and whoever may revoke or edit the notes. A new page that shows either asks it.
- **All three models are registered with django-reversion.**
- **The CPD authorization page is open to any signed-in account on purpose.** Campus Police and campus administrators sign in with their own WPI accounts, which hold no LNL permissions. Don't add a permission check to `views.authorization`, and keep its menu entry without one too.
