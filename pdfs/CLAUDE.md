# PDFs

Workorders, quotes, estimates, bills and the projectionist list. Finance draws its own: SGA's forms are in `finance/`. `docs/reference/pdfs.rst` explains each, and any change updates it. How they look is in `DESIGN.md`, "Emails and PDFs".

## Rules that are easy to break

- **Two engines, two sets of limits.** xhtml2pdf draws workorders, the projectionist list and old bills, with little CSS. WeasyPrint draws the 2025 invoice and what shares its look. Its version is held back by the server's Pango, so don't raise it or use newer CSS (`docs/plans/django-5.2-upgrade.md`).
- **WeasyPrint doesn't run on most Windows machines,** and its tests are mocked. Say that a change to one wasn't seen, unless it was.
- **Check the permission and `can_view`,** as `check_can_view_workorder` and `check_can_view_bill` do. For several events at once, one refusal refuses them all, and `MOST_AT_ONCE` is the most.
- **A document may load only the site's own static files** (`link_callback`, `url_fetcher`). Never let one fetch an address, which would let what someone typed reach the server's files or network.
- **Workorders are for the crew, not clients.** What a client may open is a quote, an estimate or a bill.
- **A frozen price stays frozen.** A document prints what the event says (`events/pricing.py`), never the price list.
