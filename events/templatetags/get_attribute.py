"""``getattribute``: read an attribute by name in a template, for tables whose columns are chosen in code."""
from django import template

register = template.Library()


def getattribute(value, arg):
    """Gets an attribute of an object dynamically from a string name"""

    try:
        return getattr(value, str(arg))
    except AttributeError as error:
        raise AssertionError("Invalid %s in %s" % (arg, value)) from error


register.filter('getattribute', getattribute)
