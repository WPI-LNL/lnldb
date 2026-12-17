"""
Steps that bring an older books file up to the current format, run before anything is loaded, the way a database runs
its migrations.

``STEPS[n]`` turns a version ``n`` file's rows into version ``n + 1`` rows: it takes and returns ``{csv name: list of
row dicts}``. Version 1 is the first, so there are none yet. A step is added only when ``format.VERSION`` goes up, with
a kept test file of the old version in ``finance/tests/books/``.
"""

STEPS = {}


def upgrade(sheets, version, to):
    """``sheets`` from a version ``version`` file, as a version ``to`` file has them."""
    while version < to:
        sheets = STEPS[version](sheets)
        version += 1
    return sheets
