"""
Autocomplete channels for the finance forms.

django-ajax-selects calls these over AJAX as the user types, so each one is
deliberately capped and ordered: an unbounded ``icontains`` across every
event we have ever run would be both slow and useless to read. Every string
that reaches ``format_item_display`` is escaped by hand because the return
value is injected into the page as raw HTML.

.. warning::

   ``check_auth`` must **raise** ``PermissionDenied``. It must not return a
   boolean. ``ajax_select.views.ajax_lookup`` calls it and throws the result
   away::

       if hasattr(lookup, "check_auth"):
           lookup.check_auth(request)

   so a channel that returns ``False`` instead of raising is not protected at
   all; the endpoint stays open to anyone who knows the URL, logged in or
   not.
"""
from ajax_select import LookupChannel
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils.html import escape

from events.models import BaseEvent
from finance.models import ProjectTag, local_day


class LedgerLookup(LookupChannel):
    """ What both channels share: who may ask, and that a match and a chosen item are drawn alike. """

    def check_auth(self, request):
        """
        Gate the endpoint behind the same permission as the ledger itself.

        Raises rather than returning; see the module docstring for why that
        distinction is the whole of the protection here.
        """
        if not (request.user.is_authenticated
                and request.user.has_perm('finance.view_subledger')):
            raise PermissionDenied

    def get_result(self, obj):
        """ Return the plain text that lands in the input once a row is picked. """
        return str(obj)

    def format_match(self, obj):
        """ Render the dropdown row; identical to the chosen-item chip. """
        return self.format_item_display(obj)


class EventLookup(LedgerLookup):
    """
    Powers the event picker on both directions: "Link to event" on revenue,
    "Incurred for event" on a cost billed straight through to one show.
    """
    model = BaseEvent

    def get_query(self, q, request):
        """ Match on the event name or on any of the orgs attached to it, among kinds that count in the stats. """
        qs = BaseEvent.objects.filter(
            Q(event_name__icontains=q) | Q(org__name__icontains=q) |
            Q(org__shortname__icontains=q) | Q(billing_org__name__icontains=q)
        ).filter(kind__counts_in_stats=True).select_related('billing_org').prefetch_related('org').distinct()
        # Most recent first: the Treasurer is nearly always reconciling this term.
        return qs.order_by('-datetime_start')[:25]

    def format_item_display(self, obj):
        """ Render one event as name, date and billing org, or its first client when it has no billing org. """
        org = obj.billing_org or obj.org.first()
        return '&nbsp;<strong>%s</strong> <span class="text-muted">%s%s</span>' % (
            escape(obj.event_name),
            escape(local_day(obj.datetime_start).strftime('%b %d, %Y')),
            ' &middot; ' + escape(org.retname) if org else '',
        )


class ProjectTagLookup(LedgerLookup):
    """
    Projects by name. Unused by any page: every form picks a project from a
    dropdown (:class:`finance.forms.ProjectTagChoiceField`). The channel is
    still registered (``settings.AJAX_LOOKUP_CHANNELS``), so it answers.
    """
    model = ProjectTag

    def get_query(self, q, request):
        """ Match on the name, and never offer an archived tag. """
        return ProjectTag.objects.filter(name__icontains=q, archived=False)[:25]

    def format_item_display(self, obj):
        """ Render one tag by its name. """
        return '&nbsp;%s' % escape(obj.name)
