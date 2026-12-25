Inventory
=========

LNL's equipment is tracked in Snipe-IT. The old equipment inventory that lived in this module has been removed; what
remains is the Snipe-IT API client (``inventory/api.py``), kept on purpose so that rental checkout and checkin can be
rebuilt on it. No page, job or command calls it now, and the app has no models: its migrations only make and then
drop the old tables. It reads ``SNIPE_URL`` (with or without a slash at its end) and ``SNIPE_API_KEY`` from the
environment, both empty unless set, and with either empty every call answers an error without asking Snipe. A call waits
at most 5 seconds (``TIMEOUT``). Snipe gives a list a page at a time, so the two calls that read one (the rental clients,
and who has an accessory) ask for every page (``all_rows``).

API Methods
-----------
.. automodule:: inventory.api
    :members:
    :undoc-members:
