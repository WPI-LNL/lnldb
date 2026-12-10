Pages
=====

This module holds pages written in the Django admin and the new member onboarding.

How it works
------------

- **Custom pages** (``Page``) are served at ``/<slug>/``. That pattern is the last in ``lnldb/urls.py``, so it never
  hides another page. The body is HTML; pages can carry their own CSS and a carousel of pictures, and can be listed in
  the API's sitemap for the club's website.
- **Onboarding screens** (``OnboardingScreen``) are shown once to chosen people or groups after they log in. Home
  (``events.views.indices.admin``) sends a person through the ones they haven't seen, and ``OnboardingRecord`` keeps
  which they have.
- **The new member wizard** (``OnboardingWizard``) asks a new member for their details, contact information and
  whether they want texts. If they do, it texts a six-digit code to check the number (``SMSVerificationForm``, valid
  for 30 minutes); the carrier is only saved once the code is confirmed.

Models
------
.. automodule:: pages.models
    :members:
    :undoc-members:

-----

Views
-----
.. automodule:: pages.views
    :members:
    :undoc-members:

-----

Forms
-----
.. automodule:: pages.forms
    :members:
    :undoc-members:
