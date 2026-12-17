"""Small helpers used across apps."""
from django.utils.text import slugify
from django.utils.crypto import get_random_string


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
