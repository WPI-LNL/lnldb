# API

Public, read-only endpoints under `/api/v1/`, read by the club's static website. `docs/api/overview.rst` explains them, and any change updates it.

## Rules that are easy to break

- **Everything here is public.** `authentication_classes` is empty on purpose, so nobody's login changes an answer. Events come only from `events.visibility.public`.
- **A field is added one at a time, by name.** Never `fields = '__all__'`, and never a person's email, phone or ID without a decision that it is public.
- **Read-only, and lists only.** `ReadOnlyRouter` makes no other address. The token flow and the crew attendance endpoint were removed and stay removed.
- **The static website is a separate repository that relies on the field names and on an empty answer being a 204.** Add a field freely. Renaming or removing one, or changing what an answer means, breaks the website: ask first.
- **A viewset's docstring and its `extend_schema` text are the reference people read,** so write them for someone outside the club. The page that shows them needs a login.
- **Test it signed out:** what it answers, and what it leaves out (`tests.py`).
