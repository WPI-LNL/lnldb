"""Small helpers used across apps."""
from django.utils.http import url_has_allowed_host_and_scheme


def own_page(request, address, default):
    """``address`` if it is a page of this site, else ``default``. For an address the browser sent, such as ``?next=``,
    which could otherwise send someone on to a look-alike site."""
    if address and url_has_allowed_host_and_scheme(address, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return address
    return default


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
