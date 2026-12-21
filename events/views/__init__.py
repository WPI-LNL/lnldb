"""Event views, one module per area.

- **One event:** ``mkedrm`` (new and edit), ``flow`` (the event page, its details and hours, the client's Workday form),
  ``steps`` (changing its status), ``lines`` (services and extras), ``documents`` (estimates and quotes), ``crew`` (its
  crew and check-in), ``files`` (the pull list), ``reports`` (crew chief reports and notes), ``copies`` (duplicating).
- **Many:** ``list`` (the event list and the Calendar page), ``groups`` (programs and groups), ``interest`` (open
  positions), ``notes`` (calendar notes), ``indices`` (Home and the survey dashboard).
- **People:** ``my`` (a person's own pages) and ``orgs`` (clients).
"""
from . import crew, flow, indices, list, my, orgs, reports  # NOQA
