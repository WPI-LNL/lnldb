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
  machines don't have, so local tests mock it and only CI runs it for real.
- **Looking keeps nothing.** A quote or estimate is kept only when an officer makes one (``events/documents.py``, which
  draws it with ``draw_document``), and a bill only when it is sent. ``view_quote`` shows the ones saved as HTML before
  that.
- **Only a quote or estimate expires.** The 2025 template prints *Expires on* (seven days from the day it is drawn)
  until the event is reviewed. An invoice has no such line.
- **What a quote says about itself.** The 2025 template prints the requester (*Contact*), the event's worktag once it
  has one, and beside the date the officer who made it. A client reading their own quote is never named as its maker.
- **Checking a layout.** Add ``?raw=1`` to the address of a workorder, an event's bill or a multi-bill to get the HTML
  instead.
- **Static files only.** ``link_callback`` and ``url_fetcher`` let the engines read the site's own static files: nothing
  people uploaded, and nothing from the internet. Any other picture is left out.
- **For emails**, ``generate_pdfs_standalone`` returns a workorder PDF as bytes to attach.
- **Several events at once** (``generate_event_pdf_multi``, ``generate_event_bill_pdf_multi``) ask for the same
  permission on every event as its own PDF does. One refusal refuses the whole PDF. They take 50 events at once
  (``MOST_AT_ONCE``), and a client gets the documents they were sent (``sent_to_client``), as from each event's own page.

Views
-----
.. automodule:: pdfs.views
    :members:
    :undoc-members:
