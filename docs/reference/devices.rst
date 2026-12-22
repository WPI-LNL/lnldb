Devices
=======

This module stores the passwords for LNL's shared laptops and logs every time a member looks one up.

How it works
------------

- Laptops (``Laptop``) are added, changed and *retired* in the admin. A retired one is off the list, and its password
  and history pages are gone. A laptop whose passwords were looked up can't be deleted in the admin, because the log of
  who looked would be deleted with it; retire it instead. A password can be set in the admin but is never shown there, so looking one up always goes
  through the Laptops page.
- *Laptops* (``/db/laptops/``, under Equipment) lists the rest with ``devices.view_laptop``. Each has the buttons the
  person may use: *Password* (``devices.retrieve_user_password``), *Admin password*
  (``devices.retrieve_admin_password``) and *Who looked* (``devices.view_laptop_history``).
- Pressing a password button is what is logged (``LaptopPasswordRetrieval``), with who, when and which password. The
  buttons post, and a password page answers nothing else, so only a press on the list makes a line in the log. The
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
