Emails
======

This module builds and sends the site's emails.

How it works
------------

- **One generator per kind of email** in ``generators.py``. ``DefaultLNLEmailGenerator`` takes a template base name
  and renders ``<name>.txt`` and ``<name>.html`` from ``site_tmpl/emails/``; the subclasses (event, crew chief added,
  report reminder, bill, survey, generic) fill in the template and context. ``BasicEmailGenerator`` sends plain text
  from the no-reply address (used for texts through carrier gateways).
- **Attachments** are dicts with a ``name`` and a PDF ``file_handle``, or ready-made MIME parts such as a calendar
  invite.
- **Meeting notices** have web versions at ``/email/announce/<uuid>/`` and ``/email/announcecc/<uuid>/`` (no login),
  linked from the emails.
- **The post-event survey** is sent by ``send_survey_if_necessary`` when an event's page is opened after it ends: once,
  within 30 days, if the event was approved, not cancelled, has a contact and ``send_survey`` is on.
- ``manage.py send_start_end``, run each minute from cron, emails a list about events starting or ending. It sends
  nothing unless ``SEND_START_END_EMAILS`` is on (it is off), and leaves out cancelled, sensitive and test events.
  Check ``EMAIL_TARGET_START_END`` before turning it on.

Email layout
------------

Every HTML email extends ``site_tmpl/emails/email_base.html``. It is fluid: its tables are ``width="100%"`` inside a
wrapper with ``max-width:680px``. Outlook for Windows ignores ``max-width``, so the wrapper is also opened and closed in
an ``<!--[if mso]>`` table 680px wide. Don't add fixed pixel widths to email tables, or phones will scroll sideways
(#605). The opt-out link is ``https://lnl.wpi.edu/legal/opt-out``. It must not have a trailing slash, because the
version with the slash is a broken page (#995).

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
