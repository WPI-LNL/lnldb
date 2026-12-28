"""
Client pickers for ajax_select (registered in ``AJAX_LOOKUP_CHANNELS`` in settings).

Like every lookup channel, ``check_auth`` must raise to refuse, because
``ajax_select`` throws away what it returns (see accounts/lookups.py).
"""
from ajax_select import LookupChannel
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils.html import escape

from events.models import ClientCategory, Organization

#: The most clients a picker answers with. Typing more of the name narrows it.
LIMIT = 30
#: A picker waits for this many characters, in the browser and here, as the people pickers do (accounts/lookups.py).
MIN_LENGTH = 2


class OrgLookup(LookupChannel):
    """``Orgs``: any client that isn't archived, by name or short name. For those who can see every client
    (``events.view_org``), as the list of clients is."""
    model = Organization
    min_length = MIN_LENGTH
    plugin_options = {'minLength': MIN_LENGTH}

    def check_auth(self, request):
        if not request.user.has_perm('events.view_org'):
            raise PermissionDenied

    def get_query(self, q, request):
        return Organization.objects.filter(Q(name__icontains=q) | Q(shortname__icontains=q)).filter(archived=False)\
            .distinct()[:LIMIT]

    def get_result(self, obj):
        return obj.name

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % escape(obj.name)


class UserLimitedOrgLookup(OrgLookup):
    """``UserLimitedOrgs``: only clients that aren't archived and the person owns or is associated with (and those whose
    category counts as LNL's own, which is LNL itself). For anyone signed in. No form uses it now."""

    def check_auth(self, request):
        if not request.user.is_authenticated:
            raise PermissionDenied

    def get_query(self, q, request):
        user = request.user
        return Organization.objects.filter(
            Q(user_in_charge=user) | Q(associated_users=user) | Q(associated_orgs__user_in_charge=user)
            | Q(category__counts_as=ClientCategory.CountsAs.INTERNAL)
        ).filter(Q(name__icontains=q) | Q(shortname__icontains=q), archived=False).distinct()[:LIMIT]
