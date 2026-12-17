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
  nothing unless ``SEND_START_END_EMAILS`` is on (it is off), and names only Public events that aren't cancelled.
  Check ``EMAIL_TARGET_START_END`` before turning it on.

Email layout
------------

Every HTML email extends ``site_tmpl/emails/email_base.html`` and fills in its ``content`` block. The base draws the
subject as the title (an email can change its ``title`` block) and the footer, and the meeting notice adds its opt-out
in the ``unsub`` block.

- **Styles are inline.** Gmail, Outlook and phone clients each drop some or all of a ``<style>`` block, so every style
  that matters is written on the element. The block in the base only adds the phone padding and the link colour.
  An email takes its pieces from ``site_tmpl/emails/parts/``: ``title.html``, ``heading.html``, ``button.html`` (the
  yellow button) and ``event.html`` with ``event.txt`` (an event's name, place, times, services and link; ``client``
  adds who is billed). Don't write a new style in an email's own template.
- **Fluid up to 680px.** Its tables are ``width="100%"`` inside a wrapper with ``max-width:680px``. Outlook for Windows
  ignores ``max-width``, so the wrapper is also opened and closed in an ``<!--[if mso]>`` table 680px wide. Don't add
  fixed pixel widths, or phones will scroll sideways (#605).
- **Always light**, with ``color-scheme: light`` declared. Nothing is loaded from another site: no pictures, fonts or
  style sheets.
- **The text part is real text.** Each ``.txt`` template is wrapped in ``{% autoescape off %}``, so an ampersand or an
  apostrophe in a name stays one, writes its links out, and ``generators.render_text`` cuts the blank lines its tags
  leave. A message passed as ``body`` is plain text: the HTML part escapes it and turns line breaks and addresses into
  ``<br>`` and links. Don't pass HTML in it.
- **Email addresses are** ``mailto:`` links. The opt-out link is ``https://lnl.wpi.edu/legal/opt-out``. It must not
  have a trailing slash, because the version with the slash is a broken page (#995).

**The preview**, under People, *Emails* (``/email/preview/``, any officer or superuser), draws every email with
invented data from ``emails/previews.py``: the HTML in a frame, a link to it without its ``<style>`` block (what a
client that drops it shows), and the text part. Nothing is sent. A new email template needs a sample there, or
``emails.tests`` fails; the same tests check that every email renders, loads nothing from elsewhere, fits a phone and
has a clean text part.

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
