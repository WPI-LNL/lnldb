"""People pickers for ajax_select, registered by name in ``AJAX_LOOKUP_CHANNELS`` in settings."""
from ajax_select import LookupChannel
from django.contrib.auth import get_user_model
from django.db.models import Q, Count
from django.utils.html import format_html

from . import ldap
from . import graph


class UserLookup(LookupChannel):
    """``Users``: anyone, by username, first name, nickname or last name, Active members first. If nobody matches,
    it searches WPI's directory and makes accounts for who it finds. Members only."""
    model = get_user_model()

    def check_auth(self, request):
        if request.user.groups.filter(Q(name="Alumni") | Q(name="Active") | Q(name="Officer")).exists():
            return True

    def get_query(self, q, request, search_ldap=True):
        qs = Q()
        for term in q.split():
            qs &= (Q(username__icontains=term) | Q(first_name__icontains=term) |
                   Q(nickname__icontains=term) | Q(last_name__icontains=term))
        results = get_user_model().objects.filter(qs).\
            annotate(is_prioritized=Count("groups", filter=Q(groups__name="Active"))).\
            order_by("-is_prioritized", "last_name", "first_name", "class_year").\
            prefetch_related('groups').distinct().all()
        if (results or search_ldap is False):
            return results

        results = graph.search_or_create_users(q)
        if results:  # search again, so the new accounts come back ordered and prefetched like the rest
            return self.get_query(q, request, search_ldap=False)
        return []

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        if obj.groups.all():
            return '&nbsp;<strong>%s</strong> <i>(%s)</i>' % \
                (self.get_result(obj), ", ".join(map(str, obj.groups.all())))
        return '&nbsp;<strong>%s</strong>' % self.get_result(obj)


class AttendeeLookup(UserLookup):
    """
    ``Attendees``, for taking attendance at a meeting: matches first and last names only, never nicknames or
    usernames (#1007: typing one member's first name put a different member, nicknamed that, at the top). Nicknames
    are still shown. Only when no real name matches does it fall back to the wider search, which can also find
    someone new in the WPI directory.
    """

    def get_query(self, q, request, search_ldap=True):
        terms = q.split()
        if not terms:
            return []
        qs = Q()
        for term in terms:
            qs &= (Q(first_name__istartswith=term) | Q(last_name__istartswith=term))
        results = get_user_model().objects.filter(qs)             .annotate(is_prioritized=Count("groups", filter=Q(groups__name="Active")))             .order_by("-is_prioritized", "first_name", "last_name", "class_year")             .prefetch_related('groups').distinct()
        if results.exists():
            return results
        return super(AttendeeLookup, self).get_query(q, request, search_ldap)

    def format_item_display(self, obj):
        groups = ", ".join(map(str, obj.groups.all()))
        if groups:
            return format_html('&nbsp;<strong>{}</strong> <i>({})</i>', self.get_result(obj), groups)
        return format_html('&nbsp;<strong>{}</strong>', self.get_result(obj))


class OfficerLookup(LookupChannel):
    """``Officers``: people in the Officer group, by the first word typed."""
    model = get_user_model()

    def check_auth(self, request):
        if request.user.groups.filter(Q(name="Alumni") | Q(name="Active") | Q(name="Officer")).exists():
            return True

    def get_query(self, q, request):
        for term in q.split():
            return get_user_model().objects.filter(
                Q(username__icontains=term) | Q(first_name__icontains=term) |
                Q(nickname__icontains=term) | Q(last_name__icontains=term)
            ).filter(groups__name="Officer").distinct()

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % self.get_result(obj)


class MemberLookup(LookupChannel):
    """``Members``: Active members, officers and alumni, by the first word typed."""
    model = get_user_model()

    def check_auth(self, request):
        if request.user.groups.filter(Q(name="Alumni") | Q(name="Active") | Q(name="Officer")).exists():
            return True

    def get_query(self, q, request):
        for term in q.split():
            return get_user_model().objects.filter(
                Q(username__icontains=term) | Q(first_name__icontains=term) |
                Q(nickname__icontains=term) | Q(last_name__icontains=term)
            ).filter(Q(groups__name="Alumni") | Q(groups__name="Active") | Q(groups__name="Officer")).distinct()

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % self.get_result(obj)


class AssocMemberLookup(LookupChannel):
    """``AssocMembers``: members as above plus Associates, by the first word typed."""
    model = get_user_model()

    def check_auth(self, request):
        if request.user.groups.filter(Q(name="Alumni") | Q(name="Active") | Q(name="Officer")).exists():
            return True

    def get_query(self, q, request):
        for term in q.split():
            return get_user_model().objects.filter(
                Q(username__icontains=term) | Q(first_name__icontains=term) |
                Q(nickname__icontains=term) | Q(last_name__icontains=term)
            ).filter(
                Q(groups__name="Associate") | Q(groups__name="Alumni") |
                Q(groups__name="Active") | Q(groups__name="Officer")
            ).distinct()

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return '&nbsp;<strong>%s</strong>' % self.get_result(obj)
