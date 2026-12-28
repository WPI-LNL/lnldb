Devices
=======

This module stores the passwords for LNL's shared laptops and logs every time a member looks one up.

How it works
------------

- Laptops (``Laptop``) are added, changed and *retired* in the admin. A retired one is off the list, and its password
  and history pages are gone. A laptop whose passwords were looked up can't be deleted in the admin, because the log of
  who looked would be deleted with it; retire it instead. A password can be set in the admin but is never shown there, so looking one up always goes
  through the Laptops page. The admin has no old versions of a laptop to put back, since they would keep its old
  passwords.
- *Laptops* (``/db/laptops/``, under Equipment) lists the rest with ``devices.view_laptop``. Each has the buttons the
  person may use: *Show password* (``devices.retrieve_user_password``), *Show admin password*
  (``devices.retrieve_admin_password``) and *Who looked* (``devices.view_laptop_history``), the log, fifty to a page
  with a box to find a person. Active members and officers may see both passwords (``fixtures/groups.json``, and
  migration ``devices`` 0015 for an Active group already there).
- Pressing a password button is what is logged (``LaptopPasswordRetrieval``), with who, when and which password. The
  buttons post, and a password page opened any other way (such as coming back from signing in) goes back to the
  list, so only a press on the list shows a password and makes a line in the log. The
  browser is told to keep no copy of the page, so going back to it is another look, and logged again.

Models
------
.. automodule:: devices.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: devices.views
    :members:
    :undoc-members:
