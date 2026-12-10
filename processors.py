"""Template context helpers for the public custom pages."""
from pages.models import Page


def staticz(*args):
    """An old static path for the photo site. Unused (commented out in settings)."""
    return {'static': "/~photo/common"}


def navs(*args):
    """Custom pages for the public site's menu, in title order, leaving out hidden ones."""
    page_navs = Page.objects.filter(noindex=False).order_by('title')
    return {'navs': page_navs}
