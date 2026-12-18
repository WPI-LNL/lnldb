"""Phone numbers in one form: a US number is stored as (508) 555-0100, however it was typed.

Anything else (an extension, a number from abroad, "n/a") is kept exactly as typed, so nothing is lost. People and
clients tidy theirs when they are saved, and ``lnl.js`` does the same in the box as it is left (``data-lnl-phone``).
"""
import re

_PLAIN = re.compile(r'\s*(\+\s*1)?[\d\s().-]+')


def tidy(text):
    """``text`` with a US number written as (508) 555-0100, or as it was when it is anything else."""
    if not text or not _PLAIN.fullmatch(text):
        return text
    digits = re.sub(r'\D', '', text)
    if len(digits) == 11 and digits[0] == '1':
        digits = digits[1:]
    if len(digits) != 10:
        return text
    return '(%s) %s-%s' % (digits[:3], digits[3:6], digits[6:])
