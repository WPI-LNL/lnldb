"""
Client pickers for ajax_select (registered in ``AJAX_LOOKUP_CHANNELS`` in settings).

Like every lookup channel, ``check_auth`` must raise to refuse, because
``ajax_select`` throws away what it returns (see accounts/lookups.py).
"""
from ajax_select import LookupChannel
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils.html import escape

from events.models import Organization


def require_signed_in(request):
    if not request.user.is_authenticated:
        raise PermissionDenied


class OrgLookup(LookupChannel):
    """``Orgs``: any client that isn't archived, by name or short name. Logged-in people only."""
    model = Organization

    def check_auth(self, request):
        require_signed_in(request)

    def get_query(self, q, request):
        return Organization.objects.filter(Q(name__icontains=q) | Q(shortname__icontains=q)).filter(archived=False)\
            .distinct()

    def get_result(self, obj):
        return obj.name

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % escape(obj.name)


class UserLimitedOrgLookup(LookupChannel):
    """``UserLimitedOrgs``: only clients the person owns or is associated with (and the one with short name
    ``nl``, LNL itself)."""
    model = Organization

    def check_auth(self, request):
        # Each person sees only their own clients (and LNL), but they have to be someone.
        require_signed_in(request)

    def get_query(self, q, request):
        user = request.user
        return Organization.objects.filter(
            Q(user_in_charge=user) | Q(associated_users__in=[user.id]) | Q(associated_orgs__user_in_charge=user) | Q(
                associated_users__in=[user.id]) | Q(shortname="nl")).filter(
            Q(name__icontains=q) | Q(shortname__icontains=q))

    def get_result(self, obj):
        return obj.name

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % escape(obj.name)
