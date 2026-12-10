"""Values every template gets (listed in ``TEMPLATES`` in settings)."""
from django.conf import settings


def flags(request):
    """Site switches templates read: airplane mode and whether WPI login (SAML) is on."""
    return {'AIRPLANE_MODE': settings.AIRPLANE_MODE,
            'SAML2_ENABLED': settings.SAML2_ENABLED}


def analytics(request):
    """The Google Analytics ID, if one is set."""
    return {'GA_ID': settings.GA_ID}


def revision(request):
    """The running release's git commit, short and full, for the page footer."""
    return {'GIT_RELEASE': settings.GIT_RELEASE[:7],
            'GIT_RELEASE_FULL': settings.GIT_RELEASE}
