Emails
======

This module is used to manage LNL's email communications.

Email layout
------------

Every HTML email extends ``site_tmpl/emails/email_base.html``. It is fluid: its tables are ``width="100%"`` inside a
wrapper with ``max-width:680px``. Outlook for Windows ignores ``max-width``, so the wrapper is also opened and closed in
an ``<!--[if mso]>`` table 680px wide. Don't add fixed pixel widths to email tables, or phones will scroll sideways
(#605). The opt-out link is ``https://lnl.wpi.edu/legal/opt-out``. It must not have a trailing slash, because the
version with the slash is a broken page (#995).

Known leftovers: the design checker flags the low-contrast greys and tight line spacing in the header links, title,
footer and sample content of ``email_base.html``. These come from the original template and were left for a future
restyle of the emails.

Models
------
.. automodule:: emails.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: emails.views
    :members:
    :undoc-members:

-----

Generators
----------
.. automodule:: emails.generators
    :members:
    :undoc-members:
