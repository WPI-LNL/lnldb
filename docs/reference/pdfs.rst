PDFs
====

This module draws PDFs: estimates, quotes and bills.

How it works
------------

- **One engine.** WeasyPrint draws every PDF, through ``write_weasyprint_pdf``: bills for events on the new discount
  system (the 2025 invoice template, ``pdf_templates/bill-itemized-2025.html``), older bills
  (``pdf_templates/bill-itemized.html``), quotes saved as HTML before documents were, finance's multi-bills and SGA's
  two report forms. An event's estimate or quote is drawn like its bill. A group's starts with a page of its events and
  their total (``pdf_templates/group-document.html``), then each event's own pages, joined by pypdf. An older bill was
  made for xhtml2pdf, which the site used to have: it is laid out in tables whose ``width`` attributes size the columns,
  so it is drawn with presentational hints. A saved quote that ends in ``<pdf:nextpage />`` keeps it, and WeasyPrint
  ignores it. WeasyPrint needs cairo and pango, which most Windows machines don't have, so most tests mock
  ``write_weasyprint_pdf``, and the few that read what it drew skip without pango (``finance.tests.util.WEASYPRINT_DRAWS``).
- **Looking keeps nothing.** A quote or estimate is kept only when an officer makes one (``events/documents.py``, which
  draws it with ``draw_document``), and a bill only when it is sent. ``view_quote`` shows the ones saved as HTML before
  that.
- **Only a quote or estimate expires.** The 2025 template prints *Expires on* (seven days from the day it is drawn, or as
  *Event rules* says) until the event is reviewed, and so does a group's page that lists its events. An invoice has no
  such line.
- **A quote and an estimate say different things under the total.** *Event rules* holds a note for each (*On quotes*,
  *On estimates*), and a group's page has its own.
- **The parts of a bill add up to its total.** Each category's part of a discount or fee is rounded down to the cent, so
  the 2025 template gives any cents that leaves over to the categories with the most of it
  (``views._category_shares``). What SGA funding takes off is a line below zero on both templates.
- **Only a 2019 event's invoice has a link to pay it.** One from the old system has no Workday form.
- **What a quote says about itself.** The 2025 template prints the requester (*Contact*), the event's worktag once it
  has one, and beside the date the officer who made it. A client reading their own quote is never named as its maker.
- **Who may open one.** An event's bill takes ``events.view_event_billing`` on the event, with ``events.bill_event`` too
  until it is approved. It also asks ``events.visibility.can_view``, so a hidden event's is for those who may see the
  event. An old saved quote (``view_quote``) asks what a bill asks, less ``bill_event``.
- **Checking a layout.** Add ``?raw=1`` to the address of an event's bill, an old saved quote or a multi-bill to get the
  HTML instead. A multi-bill gives its own page only, and the bills of several events in one PDF don't take it.
  ``?estimate=1`` on an event's bill prints ESTIMATE in a quote's corner.
- **The club's address, phone and emails** come from *Club details*, and the paragraph on a quote from *Event rules*, both
  in the admin.
- **Static files only.** ``url_fetcher`` lets WeasyPrint read the site's own static files: nothing
  people uploaded, and nothing from the internet. Any other picture is left out.
- **Several events at once** (``generate_event_bill_pdf_multi``) ask for the same permission on every event as its own PDF does.
  One refusal refuses the whole PDF. It takes 50 events at once (``MOST_AT_ONCE``), and a client gets the documents they were sent (``sent_to_client``), as from each event's own
  page, each by the document's own rule (``events.views.documents.can_read``). One difference: until an event is
  approved, the PDF of several refuses its client, where the event's own page hands the document over.

Views
-----
.. automodule:: pdfs.views
    :members:
    :undoc-members:
