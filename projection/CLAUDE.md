# Projection

Projectionists and their licenses, Projectionist in Training (PIT) levels and requests, and films: a showing for each run, with its nights. `docs/reference/projection.rst` explains how it works, and any change updates it. The decisions are in `docs/plans/films.md` and `projection-by-kind.md`.

## Rules that are easy to break

- **An event is Projection's when its kind is Film,** never because of a booked service (`events/CLAUDE.md`).
- **Films and their nights change only through `film_showings.py`,** so names, formats and booked services stay in step. An event that is closed or billed (`_settled`) keeps its name and services.
- **`/films/` is public.** It shows only nights `events.visibility.public` allows, and never an event's name or client. A new field on it needs a decision that it is public.
- **A new run of a film is a new `FilmShowing`,** even of the same film.
- **Placeholder names are read by code** (`TBD_NAMES`, and the weeks the bulk form leaves to be filled in). Changing their words loses the events that have the old ones.
- **PIT levels' short names are read by code** (`L`, `PP`, `P1`), so renaming one in the admin breaks licensing and membership. That is a debt to fix: don't add another.
- **An approved PIT request whose time or level changes goes back for approval,** on purpose.
