# PDFs

Quotes, estimates and bills. Finance draws its own: SGA's forms are in `finance/`. `docs/reference/pdfs.rst` explains each, and any change updates it. How they look is in `DESIGN.md`, "Emails and PDFs".

## Rules that are easy to break

- **WeasyPrint draws every PDF.** Old bills (`bill-itemized.html`) were made for xhtml2pdf, which is gone: they are laid out in tables sized by `width` attributes, so `_draw` passes `presentational_hints`. WeasyPrint's version is held back by the server's Pango, so don't raise it or use newer CSS (`docs/plans/django-5.2-upgrade.md`).
- **WeasyPrint doesn't run on most Windows machines,** and its tests are mocked (`finance.tests.util.blank_page`; `PdfViewTest.draws()` for the ones that read the page, which skip without pango). Say that a change to one wasn't seen, unless it was.
- **Check the permission and `can_view`,** as `check_can_view_bill` does. For several events at once, one refusal refuses them all, and `MOST_AT_ONCE` is the most.
- **A document may load only the site's own static files** (`url_fetcher`). Never let one fetch an address, which would let what someone typed reach the server's files or network.
- **A frozen price stays frozen.** A document prints what the event says (`events/pricing.py`), never the price list.
