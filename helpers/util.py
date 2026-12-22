"""Small helpers used across apps."""
from django.utils.http import url_has_allowed_host_and_scheme


def own_page(request, address, default):
    """``address`` if it is a page of this site, else ``default``. For an address the browser sent, such as ``?next=``,
    which could otherwise send someone on to a look-alike site."""
    if address and url_has_allowed_host_and_scheme(address, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return address
    return default


def row_id(text):
    """The id a row could have, from what an address or a form sent, or None for nothing, words, a digit ``int`` can't read
    (a superscript 2, which ``str.isdigit`` lets through) or a number longer than any id."""
    text = (text or '').strip()
    return int(text) if text.isdecimal() and len(text) <= 18 else None


def row_ids(texts):
    """The ids in a list of them (``row_id``), without the ones that can't be."""
    return [pk for pk in map(row_id, texts) if pk is not None]


def curry_class(cls, *args, **kwargs):
    """
    A subclass of ``cls`` with some of its constructor's arguments filled in, such as a form for a formset
    (``formset.form = curry_class(SomeForm, event=event)``).

    A subclass and not ``functools.partial``: from Python 3.14 a partial stored on a class binds like a method,
    so the formset would be passed to the form as its first argument.
    """
    def __init__(self, *more_args, **more_kwargs):
        cls.__init__(self, *args, *more_args, **{**kwargs, **more_kwargs})

    return type(cls)(cls.__name__, (cls,), {'__init__': __init__, '__module__': cls.__module__,
                                            '__qualname__': cls.__qualname__, '__doc__': cls.__doc__})
