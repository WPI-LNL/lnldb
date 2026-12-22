"""``sub`` filter for PDF templates."""
from django import template
register = template.Library()

@register.filter(is_safe=False)
def sub(value, arg):
    """``value - arg``, cents kept. Two values that can't be subtracted as they are, are subtracted as whole numbers.
    If they aren't numbers it tries ``value + arg`` instead, then gives ""."""
    try:
        return value - arg
    except TypeError:
        pass
    try:
        return int(value) - int(arg)
    except (ValueError, TypeError):
        try:
            return value + arg
        except Exception:
            return ""
