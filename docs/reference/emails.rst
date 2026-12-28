Emails
======

This module builds and sends the site's emails.

How it works
------------

- **One generator per kind of email** in ``generators.py``. ``DefaultLNLEmailGenerator`` takes a template base name
  and renders ``<name>.txt`` and ``<name>.html`` from ``site_tmpl/emails/``; the subclasses (event, added to an
  event's crew, report reminder, bill, survey) fill in the template and context. Used as it is, it draws the plain
  ``email_generic``.
- **Attachments** are dicts with a ``name`` and a PDF ``file_handle``, or ready-made MIME parts such as a calendar
  invite.
- **Meeting notices** have web versions at ``/email/announce/<uuid>/`` and ``/email/announcecc/<uuid>/`` (no login),
  linked from the emails.
- **The post-event survey** is emailed by the ``send-surveys`` scheduled job once an event has happened. The rules are
  in ``events/surveys.py``; see "Survey" in :doc:`events`.
- **Letters** (``letters.py``) are the emails whose words officers change on the site: the welcome email; the words a
  new meeting notice starts with (``meetings.forms``); the first-time crew chief's resources, the survey's subject and
  opening line and the report reminder's paragraphs, which are *parts* drawn inside their own templates with
  ``{% letter %}`` (``templatetags/letters.py``); the plain-text drafts a bill starts from, for one event and for
  several (``finance.views.billing``); and the message Slack sends someone who joins (:doc:`slack`). The welcome email
  says what makes someone active with placeholders filled from the Membership settings and the categories *Required for
  activation* (``letters.activation_values``), so it can't disagree with them. Each kind is listed in code with its
  label, the permission that edits it, its placeholders and the wording a new install starts from; the words are a
  ``Letter`` row, kept by django-reversion. ``letters.words`` reads the row, or the starting wording if there is none,
  so a letter always goes. A body is Markdown with placeholders such as ``{first_name}``, filled by ``letters.fill`` and
  never by Django's templates; a list fills one ``- item`` line each. The Markdown style ``email`` (settings, drawn by
  ``data.markdown.render``) shows typed HTML as text, makes bare links and addresses into links and keeps new lines;
  ``letters.to_html`` writes the inline styles on each block, and ``letters.to_text`` writes out links and pictures for
  the text part. Both put the site's address before a link or a picture typed without one (``[the calendar](/list)``),
  since a mail client has no site to open it on. Both go into ``emails/email_letter``. A subject is filled by
  ``letters.fill_subject``, which keeps it to one line, since a list placeholder there would break the email's header;
  every other email's subject goes through ``generators.one_line`` for the same reason. ``{% letter %}`` fills its HTML
  with the values escaped (``letters.typed``), since they are what people typed, such as an event's name, and must not
  make a link in an LNL email, not even a bare address. Words of our own keep their Markdown: a list, or text marked
  safe. The text part has a typed value exactly as typed (``letters.text_of``).
- **The Emails page** (People, *Emails*, ``views.preview_list``) previews every email with invented data for officers.
  A letter has *Edit* for whoever has its permission (``views.letter_edit``): the subject (a part whose subject is
  written in code has none) and body, a preview that redraws a moment after you stop typing, and only for words it
  doesn't already show (``views.letter_draft``,
  ``static/js/letter-editor.js``), *Send me a test* to your own address (not for Slack's message), and the
  history with *Put this one back*.
  Placeholders a letter doesn't have, or ones it should have and lacks, stop the save until *Save anyway* is ticked.
  A save is held back when somebody else changed the same box since the page was opened (``data/since_opened.py``).
  The admin lists the letters too (``emails.view_letter``), to read only, each leading to that page.
  Help: :doc:`/help/accounts/edit-emails`.

Email layout
------------

Every HTML email extends ``site_tmpl/emails/email_base.html`` and fills in its ``content`` block. The base draws the
subject as the title (an email can change its ``title`` block) and the footer, and the meeting notice adds its opt-out
in the ``unsub`` block.

- **Styles are inline.** Gmail, Outlook and phone clients each drop some or all of a ``<style>`` block, so every style
  that matters is written on the element. The block in the base only declares the light color scheme and adds the
  phone padding, the link color and how a table of events (``lnl-events``: a meeting notice's, a crew list's) stacks on
  a phone, with a label only the stack needs in ``lnl-phone``.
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
- **Markdown somebody typed for one email** (a meeting notice's message, a crew list's) is drawn as a letter's body is,
  with ``|letter_html`` in the HTML part and ``|letter_text`` in the text part (``templatetags/letters.py``). So it has
  its styles on each tag, a new line stays a new line, a bare link is a link, an ``@name`` is not made a link into the
  site (an address with no host is broken in a mail client), and the text part has no stars or brackets. Never
  ``|markdown``, which is for pages.
- **A table of rows with headings** (the events in a meeting notice) has no ``role="presentation"``, so a screen reader
  reads its headings. Only a table that lays the email out carries it.
- **Paying a bill.** Its email has the *Pay with Workday* button only for an event with the Workday form
  (``workday_form_hash``). One from the old system has none.
- **People are First Last** in what a client or the public reads (a crew list, a handover): ``get_full_name``, so a
  nickname stays in the club.
- **Email addresses are** ``mailto:`` links. The opt-out link is in *Club details*:
  ``https://lnl.wpi.edu/legal/opt-out``. It must not have a trailing slash, because the version with the slash is a
  broken page (#995).

**The preview**, under People, *Emails* (``/email/preview/``, any officer or superuser; whoever may edit a letter also
opens that letter's own preview), draws every email with invented data from ``emails/previews.py``: the HTML in a frame,
a link to it without its ``<style>`` block (what a client that drops it shows), and the text part. The Slack welcome is
no email, so only its words are shown. Nothing is sent. A new template named ``site_tmpl/emails/email_*.html`` needs a
sample there, or ``emails.tests`` fails (the Treasurer's billing digest, in ``site_tmpl/finance/emails/``, is named in
that test, and a template put anywhere else must be added to it by hand); the same tests check that every email renders,
loads nothing from elsewhere, fits a phone and has a clean text part. The password reset email is not there: Django's
password reset sends it (``accounts.views.PasswordResetView`` only limits the tries), as text alone, from
``site_tmpl/registration/password_reset_email.txt`` (``accounts.urls``).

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

-----

Letters
-------
.. automodule:: emails.letters
    :members:
    :undoc-members:

-----

Previews
--------
.. automodule:: emails.previews
    :members:
    :undoc-members:
