"""Survey score filters: a score on the 0 to 4 scale, and the colour to show it in."""
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

NOTHING = '<span class="lnl-na" title="None">&mdash;</span>'


@register.filter
def gpa_scale_clean(value):
    """ A survey score on the 4.0 scale to one decimal, or the grey dash when nobody answered. """
    if value is None or value < 0:
        return mark_safe(NOTHING)
    return format(value, '.1f')


@register.filter
def gpa_scale_class(value):
    """ The text class for a score: red up to 1.0, amber up to 2.0, green above 3.0, plain otherwise. """
    if value is None or value < 0:
        return ''
    if value <= 1.0:
        return 'text-danger-emphasis'
    if value <= 2.0:
        return 'text-warning-emphasis'
    if 3.0 < value <= 4.0:
        return 'text-success-emphasis'
    return ''
