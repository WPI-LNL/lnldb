"""
The people pickers behind the site's autocomplete boxes.

The channels are registered and named in ``settings.AJAX_LOOKUP_CHANNELS`` and
reached at ``/db/lookups/ajax_lookup/<channel>``, by anyone who knows the
address. Each answer names people and their groups, and the Users channel can
look someone up in WPI's directory and make them an account, so every channel
refuses whoever may not search.

``check_auth`` must **raise** ``PermissionDenied``. ``ajax_select`` calls it
and throws away what it returns, so a check that returns ``False`` (or, as
these did, ``True`` or nothing) protects nothing. ``finance/lookups.py`` has
the longer story.
"""
from ajax_select import LookupChannel
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Count, prefetch_related_objects
from django.utils.html import format_html

from . import graph

#: Members of these groups may look people up.
LOOKUP_GROUPS = ('Alumni', 'Active', 'Officer')


def require_member(request):
    """ Refuse, by raising, anyone who is not signed in and in one of ``LOOKUP_GROUPS`` (or a superuser). """
    user = request.user
    if user.is_authenticated and (user.is_superuser or user.groups.filter(name__in=LOOKUP_GROUPS).exists()):
        return
    raise PermissionDenied


class UserLookup(LookupChannel):
    """``Users``: anyone, by username, first name, nickname or last name, Active members first. If nobody matches,
    it searches WPI's directory and makes accounts for who it finds. Members only."""
    model = get_user_model()

    def check_auth(self, request):
        """
        Members, and whoever is in charge of a client: a client adds their own
        organization's people on its edit page (events.views.orgs.orgedit).
        """
        from events.models import Organization
        user = request.user
        if user.is_authenticated and Organization.objects.filter(user_in_charge=user).exists():
            return
        require_member(request)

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

    def get_objects(self, ids):
        people = super().get_objects(ids)
        prefetch_related_objects(people, 'groups')  # each one picked is shown with their groups
        return people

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

    def check_auth(self, request):
        """ Members only: attendance is taken by officers, never by a client. """
        require_member(request)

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
        require_member(request)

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
        require_member(request)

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
        require_member(request)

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
