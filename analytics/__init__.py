"""Event analytics: what LNL did, who for, what it was worth and what was hired in, read from events and their prices.

It reads the events app and finance's price sums (``finance/activity.py``), never the Workday ledger. Nothing in events
or finance imports it. ``docs/reference/analytics.rst`` explains it, and ``docs/plans/event-analytics.md`` is the plan.
"""
