"""
The books file: finance's records as a zip of CSV files that any spreadsheet can read, and that a later lnldb can load.

``format.py`` says what is in the file and which model field each column comes from, apart from the models, so a
renamed field changes one line there and nothing in the file. ``export.py`` writes one, ``load.py`` reads one back
into empty books, and ``upgrades.py`` turns an older file into the current form first. The plan is
``docs/plans/finance-books-transfer.md``; how it works is in ``docs/reference/finance.rst``, "The books file".
"""
