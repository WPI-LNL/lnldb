"""
The people pickers behind the site's autocomplete boxes.

The channels are registered and named in ``settings.AJAX_LOOKUP_CHANNELS`` and
reached at ``/db/lookups/ajax_lookup/<channel>``, by anyone who knows the
address. Each answer names people and their groups, and the Users channel can
look someone up in WPI's directory and make them an account, so every channel
refuses whoever may not search.

``check_auth`` must **raise** ``PermissionDenied``. ``ajax_select`` calls it
and throws away what it returns, so a check that returns ``False`` protects
nothing. ``finance/lookups.py`` has the longer story.

No picker offers a deactivated account (``still_here``). One already on a record still shows in its box and saves.
"""
from collections import Counter

from ajax_select import LookupChannel
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Count, Exists, OuterRef, prefetch_related_objects
from django.utils.html import format_html

from data.search import text_matches
from helpers.challenges import Role, has_role, still_here, with_role

from . import graph

#: Where a picker looks for each word typed.
NAME_FIELDS = ('username', 'first_name', 'nickname', 'last_name')
#: Who may look people up, and who the Members picker finds.
LOOKUP_ROLES = (Role.ALUMNI, Role.ACTIVE, Role.OFFICER)
#: The most people a picker answers with. Typing more of the name narrows it.
LIMIT = 30
#: A picker waits for this many characters, in the browser and here: one letter matches most of the club.
MIN_LENGTH = 2
#: WPI's directory is only asked about this many characters or more. It is slow, and the request waits for it.
DIRECTORY_MIN_LENGTH = 3


class Picked(int):
    """A person's id with the person on it, so the box that shows them doesn't ask for them again (``load_picked``)."""
    person = None


def load_picked(forms, name):
    """Fetch the people a table's rows already hold in their ``name`` box, with their groups, in one go. Left alone,
    each row's box asks for its own person and then their groups."""
    ids = {form.initial.get(name) for form in forms} - {None}
    people = get_user_model().objects.prefetch_related('groups').in_bulk(ids) if ids else {}
    for form in forms:
        person = people.get(form.initial.get(name))
        if person is not None:
            form.initial[name] = Picked(person.pk)
            form.initial[name].person = person


def tell_apart(people):
    """The people a picker found, with those who share a name marked to be shown with their usernames (``shown_name``)."""
    names = Counter(map(str, people))
    for person in people:
        person.shares_a_name = names[str(person)] > 1
    return people


def shown_name(person):
    """What a picker calls someone: their name, with their username when another person found has the same one."""
    return '%s [%s]' % (person, person.username) if getattr(person, 'shares_a_name', False) else str(person)


def require_member(request):
    """ Refuse, by raising, anyone who is not signed in and has one of ``LOOKUP_ROLES`` (or a superuser). """
    user = request.user
    if user.is_authenticated and (user.is_superuser or has_role(user, *LOOKUP_ROLES)):
        return
    raise PermissionDenied


class UserLookup(LookupChannel):
    """``Users``: anyone, by username, first name, nickname or last name, Active members first. If nobody matches,
    it searches WPI's directory and makes accounts for who it finds. Members, and whoever is in charge of a client (``check_auth``)."""
    model = get_user_model()
    min_length = MIN_LENGTH
    plugin_options = {'minLength': MIN_LENGTH}

    def check_auth(self, request):
        """
        Members, and whoever is in charge of a client: a client adds their own
        organization's people on its edit page (events.views.orgs.orgedit).
        """
        from events.models import Organization
        user = request.user
        try:
            require_member(request)  # first: nearly everyone who types in a picker is a member
        except PermissionDenied:
            if not (user.is_authenticated and Organization.objects.filter(user_in_charge=user).exists()):
                raise

    def get_query(self, q, request, search_ldap=True):
        """Accounts matching every word typed, Active members first. With none, and enough typed, WPI's directory is
        searched once and the accounts it makes are returned, when a picker's box is what asked."""
        results = text_matches(get_user_model().objects.filter(still_here()), q.split(), NAME_FIELDS).\
            annotate(is_prioritized=Count("groups", filter=with_role(Role.ACTIVE))).\
            order_by("-is_prioritized", "last_name", "first_name", "class_year").\
            prefetch_related('groups').distinct()[:LIMIT]
        if results or search_ldap is False or len(q.strip()) < DIRECTORY_MIN_LENGTH:
            return tell_apart(results)
        if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
            return results  # only a picker's own request, which jQuery marks so, makes accounts

        results = graph.search_or_create_users(q)
        if results:  # search again, so the new accounts come back ordered and prefetched like the rest
            return self.get_query(q, request, search_ldap=False)
        return []

    def get_objects(self, ids):
        if ids and all(isinstance(pk, Picked) for pk in ids):
            return [pk.person for pk in ids]
        people = super().get_objects(ids)
        prefetch_related_objects(people, 'groups')  # each one picked is shown with their groups
        return people

    def get_result(self, obj):
        """What the box shows while the arrow keys are on a name: plain text, which the picker puts in as text, so a
        nickname's quotes aren't shown as &quot;."""
        return shown_name(obj)

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        groups = ", ".join(map(str, obj.groups.all()))
        if groups:
            return format_html('&nbsp;<strong>{}</strong> <i>({})</i>', shown_name(obj), groups)
        return format_html('&nbsp;<strong>{}</strong>', shown_name(obj))


class AttendeeLookup(UserLookup):
    """
    ``Attendees``, for taking attendance at a meeting: matches first and last names only, never nicknames or
    usernames, so typing one member's first name never puts someone else, nicknamed that, at the top (#1007).
    Nicknames are still shown. Only when no real name matches does it fall back to the wider search, which can also find
    someone new in the WPI directory.
    """

    def check_auth(self, request):
        """ Members only: attendance is taken by officers, never by a client. """
        require_member(request)

    def get_query(self, q, request, search_ldap=True):
        """People whose first or last name starts with every word typed. With none, what ``UserLookup`` finds."""
        terms = q.split()
        if not terms:
            return []
        qs = Q()
        for term in terms:
            qs &= (Q(first_name__istartswith=term) | Q(last_name__istartswith=term))
        results = get_user_model().objects.filter(still_here(), qs) \
            .annotate(is_prioritized=Count("groups", filter=with_role(Role.ACTIVE))) \
            .order_by("-is_prioritized", "first_name", "last_name", "class_year") \
            .prefetch_related('groups').distinct()[:LIMIT]
        # Read once: asking first whether anyone matches was a second query for every pause in the typing
        return tell_apart(results) if results else super().get_query(q, request, search_ldap)


class MemberLookup(LookupChannel):
    """``Members``: Active members, officers and alumni, by every word typed, Active members first. The pickers below
    it look for other ``roles``."""
    model = get_user_model()
    roles = LOOKUP_ROLES
    min_length = MIN_LENGTH
    plugin_options = {'minLength': MIN_LENGTH}

    def check_auth(self, request):
        require_member(request)

    def get_query(self, q, request):
        """People with this picker's roles matching every word typed, Active members first, as the Users picker has
        them: with two letters typed, alumni and associates alone can fill the list. Nothing typed finds nobody."""
        terms = q.split()
        people = get_user_model().objects.filter(still_here(), with_role(*self.roles)).distinct()
        if not terms:
            return people.none()
        active = Group.objects.filter(user=OuterRef('pk'), roles__role=Role.ACTIVE)
        return tell_apart(text_matches(people, terms, NAME_FIELDS).annotate(is_prioritized=Exists(active)).order_by(
            '-is_prioritized', 'last_name', 'first_name', 'class_year')[:LIMIT])

    def get_result(self, obj):
        """What the box shows while the arrow keys are on a name: plain text, which the picker puts in as text, so a
        nickname's quotes aren't shown as &quot;."""
        return shown_name(obj)

    def format_match(self, obj):
        return self.format_item_display(obj)

    def format_item_display(self, obj):
        return format_html('&nbsp;<strong>{}</strong>', shown_name(obj))


class OfficerLookup(MemberLookup):
    """``Officers``: people in the Officer group."""
    roles = (Role.OFFICER,)


class AssocMemberLookup(MemberLookup):
    """``AssocMembers``: members as above plus Associates."""
    roles = (Role.ASSOCIATE, *LOOKUP_ROLES)
