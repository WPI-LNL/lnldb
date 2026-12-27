PDFs
====

This module draws PDFs: event workorders, estimates, quotes and bills, and the projectionist list.

How it works
------------

- **Two engines.** xhtml2pdf draws workorders, the projectionist list and old-style bills. WeasyPrint draws bills for
  events on the new discount system (the 2025 invoice template, ``pdf_templates/bill-itemized-2025.html``) and
  finance's multi-bills, through ``write_weasyprint_pdf``. An event's estimate or quote is drawn like its bill, on the
  same engine. A group's starts with a page of its events and their total (``pdf_templates/group-document.html``, also
  WeasyPrint's), then each event's own pages, joined by pypdf. WeasyPrint needs cairo and pango, which most Windows
  machines don't have, so most tests mock ``write_weasyprint_pdf``. The two in ``pdfs`` that draw with it for real fail
  on such a machine and pass in CI.
- **Looking keeps nothing.** A quote or estimate is kept only when an officer makes one (``events/documents.py``, which
  draws it with ``draw_document``), and a bill only when it is sent. ``view_quote`` shows the ones saved as HTML before
  that.
- **Only a quote or estimate expires.** The 2025 template prints *Expires on* (seven days from the day it is drawn, or as
  *Event rules* says)
  until the event is reviewed. An invoice has no such line.
- **The parts of a bill add up to its total.** Each category's part of a discount or fee is rounded down to the cent, so
  the 2025 template gives any cents that leaves over to the categories with the most of it
  (``views._category_shares``). What SGA funding takes off is a line below zero on both templates.
- **Only a 2019 event's invoice has a link to pay it.** One from the old system has no Workday form.
- **What a quote says about itself.** The 2025 template prints the requester (*Contact*), the event's worktag once it
  has one, and beside the date the officer who made it. A client reading their own quote is never named as its maker.
- **Who may open one.** A workorder takes ``events.view_event_reports`` on the event, and an event's bill
  ``events.view_event_billing`` on it, with ``events.bill_event`` too until the event is approved. Both also ask
  ``events.visibility.can_view``, so a hidden event's are for those who may see the event. An old saved quote
  (``view_quote``) asks what a bill asks, less ``bill_event``. The projectionist list takes ``projection.view_pits``.
- **Checking a layout.** Add ``?raw=1`` to the address of a workorder (one event's or several), the projectionist list,
  an event's bill, an old saved quote or a multi-bill to get the HTML instead. A multi-bill gives its own page only,
  and the bills of several events in one PDF don't take it. ``?estimate=1`` on an event's bill prints ESTIMATE in a
  quote's corner.
- **A long table says its headings on every page.** The projectionist list and the pull list have ``repeat="1"`` on the
  table, xhtml2pdf's own attribute for it.
- **The club's address, phone and emails** come from *Club details*, and the paragraph on a quote from *Event rules*, both
  in the admin.
- **Static files only.** ``link_callback`` and ``url_fetcher`` let the engines read the site's own static files: nothing
  people uploaded, and nothing from the internet. Any other picture is left out.
- **For emails**, ``generate_pdfs_standalone`` returns a workorder PDF as bytes to attach.
- **Several events at once** (``generate_event_pdf_multi``, ``generate_event_bill_pdf_multi``) ask for the same
  permission on every event as its own PDF does. One refusal refuses the whole PDF. They take 50 events at once
  (``MOST_AT_ONCE``), and a client gets the documents they were sent (``sent_to_client``), as from each event's own
  page, each by the document's own rule (``events.views.documents.can_read``). One difference: until an event is
  approved, the PDF of several refuses its client, where the event's own page hands the document over.

Views
-----
.. automodule:: pdfs.views
    :members:
    :undoc-members:
