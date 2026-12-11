"""Event views, one module per area: ``flow`` (an event's steps, crew and page), ``indices`` (front pages and
Home), ``list`` (the event list), ``mkedrm`` (new and edit), ``copies`` (duplicating), ``my`` (a person's own pages) and ``orgs`` (clients).
"""
from . import crew, flow, indices, list, my, orgs, reports  # NOQA
