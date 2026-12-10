"""``append_to_get``: build a link to the same page with some query parameters changed."""
from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def append_to_get(context, replace=True, **kwargs):
    """
    The current query string with some parameters changed, for links that keep the page's filters.

    :param replace: If true, a parameter already in the query takes the new value. If false, the new value is added
        beside it.
    :param kwargs: Parameters to set. A value of None removes the parameter (pass the string "None" to keep it).
    """
    updated = context['request'].GET.copy()

    if not replace:
        updated.update(kwargs)
    else:
        for arg, val in kwargs.items():
            updated[arg] = val

    for arg, val in kwargs.items():
        if val is None:
            updated.pop(arg, None)
    if updated:
        return "?" + updated.urlencode()
    else:
        return ""
