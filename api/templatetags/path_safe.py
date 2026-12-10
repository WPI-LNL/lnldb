"""``path_safe`` filter."""
from django import template
register = template.Library()


@register.filter
def path_safe(string):
    """A path with ``/`` turned into ``-``, for use in an HTML id."""
    return string.replace('/', '-')
