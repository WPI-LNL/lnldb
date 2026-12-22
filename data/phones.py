"""Phone numbers in one form: a US number is stored as (508) 555-0100, however it was typed.

Anything else (an extension, a number from abroad, "n/a") is kept exactly as typed, so nothing is lost. People and
clients tidy theirs when they are saved, and ``lnl.js`` does the same in the box as it is left (``data-lnl-phone``).
"""
import re

_PLAIN = re.compile(r'\s*(\+\s*1)?[\d\s().-]+')
#: Ten digits whose area code and next three each start with 2 to 9, as every US number's do. A 1 in front counts only
#: when it is written apart, or an eleven-digit number from abroad would lose its first digit.
_US = re.compile(r'\s*(?:\+\s*1|1(?=\D))?\D*([2-9]\d\d)\D*([2-9]\d\d)\D*(\d{4})\D*')


def tidy(text):
    """``text`` with a US number written as (508) 555-0100, or as it was when it is anything else."""
    if not text or not _PLAIN.fullmatch(text):
        return text
    found = _US.fullmatch(text)
    return '(%s) %s-%s' % found.groups() if found else text
