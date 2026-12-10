Data
====

This module handles various external or otherwise miscellaneous data sources.

Quick links
-----------

The row of links at the top of Home comes from ``QuickLink``, edited in the admin site (*Data > Quick links*). Each
link has a name, an address, a Bootstrap Icons name, a colour, an order and a *Shown* switch. Its groups decide who
sees it: a link with no groups shows to every LNL member, and one with groups only to members of one of them. People
outside LNL never see quick links. ``QuickLink.objects.visible_to(user)`` applies these rules, and Home's view
(``events.views.indices.admin``) passes the result to ``admin.html``.

A full address (``https://...``) opens in a new tab; a page on the LNLDB (``/db/...``) opens in place. The colour
tints the chip behind the icon and is mixed toward the text colour for the icon, so any colour stays readable in
light and dark mode. People with ``data.change_quicklink`` get an *Edit links* link beside the row. Migration
``data/0011_quicklink.py`` seeded the links Home used to have written into its template.

Models
------
.. automodule:: data.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: data.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: data.forms
    :members:
    :undoc-members:

-----

Decorators
----------
.. automodule:: data.decorators
    :members:
    :undoc-members:
