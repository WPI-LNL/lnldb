"""
Project tags, the tree of projects that entries are tagged with, and what
each has cost.
"""
import reversion
from django.db import models
from django.db.models import Sum
from django.urls.base import reverse
from mptt.models import MPTTModel, TreeForeignKey

from finance.models.basics import ZERO, fiscal_year_bounds, money


# ---------------------------------------------------------------------------
# Project tags
# ---------------------------------------------------------------------------

def nested_option_label(text, depth):
    """
    ``text`` set at ``depth`` in a nested dropdown::

        New Equipment List 2026
            └ D60 Lustr Fixtures

    Every nested picker in finance uses it (projects under their parent,
    funding request lines under their request).

    Non-breaking spaces, since HTML collapses leading spaces in ``<option>``.
    """
    indent = '\xa0' * (4 * depth)
    marker = '└ ' if depth else ''
    return '%s%s%s' % (indent, marker, text)


@reversion.register()
class ProjectTag(MPTTModel):
    """
    A tree of projects, for what something cost across every fiscal year and
    funding source.

    Parent nodes are projects (*New Equipment List 2026*); children are the
    individual assets bought under them (*D60 Lustrs*).
    """
    icon = 'tags'

    name = models.CharField(max_length=128)
    parent = TreeForeignKey('self', on_delete=models.PROTECT, null=True, blank=True,
                            related_name='children', verbose_name="Parent project",
                            help_text="Leave blank to create a top-level project")
    description = models.TextField(blank=True)
    is_projection = models.BooleanField(
        default=False, verbose_name="Projection project",
        help_text="Projects belonging to the Projection partition")
    archived = models.BooleanField(default=False)

    created_on = models.DateTimeField(auto_now_add=True)

    class MPTTMeta:
        order_insertion_by = ['name']

    class Meta:
        verbose_name = "project tag"
        # Django supplies add/change/delete/view_projecttag automatically.
        permissions = (
            ('manage_projecttag', 'Create and edit project tags'),
        )

    def __str__(self):
        return self.name

    @property
    def indented_label(self):
        """
        Option label for every project picker, nested by depth, shared by the
        forms and the ledger filter; :func:`nested_option_label` is the format.
        """
        return nested_option_label(self.name, getattr(self, 'level', 0) or 0)

    def get_absolute_url(self):
        """ This tag's branch of the project explorer. """
        return reverse('finance:projects-detail', args=[self.pk])

    # -----------------------------------------------------------------------
    # Rollups
    # -----------------------------------------------------------------------
    # ``self.transactions`` is the entries tagged straight to this node; the
    # rollup has its own name so it doesn't shadow it.
    def rollup_transactions(self, include_descendants=True):
        """ All allocation slices tagged to this node (and optionally below it). """
        from finance.models.ledger import ParsedTransaction  # that module imports this one
        if not include_descendants:
            return ParsedTransaction.objects.filter(project_tag=self)

        # MPTT's bounds on the instance go stale when anything else in the
        # forest is written, and stale bounds give the wrong cost, so read
        # them again.
        node = self
        if self.pk is not None:
            try:
                node = type(self)._default_manager.get(pk=self.pk)
            except type(self).DoesNotExist:
                node = self

        nodes = node.get_descendants(include_self=True)
        return ParsedTransaction.objects.filter(project_tag__in=nodes)

    def total_cost(self, include_descendants=True, fiscal_year=None):
        """
        What this node cost: expenses net of refunds, as a positive number.
        """
        qs = self.rollup_transactions(include_descendants)
        if fiscal_year:
            start, end = fiscal_year_bounds(fiscal_year)
            qs = qs.filter(effective_date__range=(start, end))
        return -money(qs.aggregate(t=Sum('amount'))['t'])


def project_tag_costs(fiscal_year=None):
    """
    Every project tag's cost, in two queries instead of two per tag.

    For a page of tags, such as the explorer's sidebar;
    :meth:`ProjectTag.total_cost` asks twice for each. The figures are the
    same, with the bounds from one read of the tree.

    :returns: ``(direct, rollup)``, two ``{tag pk: cost}`` maps. ``direct`` is
        what was tagged straight to that node; ``rollup`` is that plus
        everything beneath it. Both are positive figures, net of refunds,
        matching :meth:`ProjectTag.total_cost`. A tag with no spending is
        absent from both: callers should default to zero.
    """
    from finance.models.ledger import ParsedTransaction  # that module imports this one
    entries = ParsedTransaction.objects.exclude(project_tag__isnull=True)
    if fiscal_year:
        start, end = fiscal_year_bounds(fiscal_year)
        entries = entries.filter(effective_date__range=(start, end))
    raw = {row['project_tag']: row['t']
           for row in entries.values('project_tag').annotate(t=Sum('amount'))}

    direct = {pk: -money(total) for pk, total in raw.items()}

    # The whole forest, archived nodes too: an archived child's spending still
    # counts toward its parent, as in total_cost().
    nodes = list(ProjectTag.objects.values_list('pk', 'tree_id', 'lft', 'rght'))

    trees = {}
    for pk, tree_id, lft, rght in nodes:
        trees.setdefault(tree_id, []).append((pk, lft, rght))

    rollup = {}
    for members in trees.values():
        for pk, lft, rght in members:
            # Everything under a node has an ``lft`` between its bounds.
            total = sum((direct.get(other_pk, ZERO) for other_pk, other_lft, _ in members
                         if lft <= other_lft <= rght), ZERO)
            if total:
                rollup[pk] = total
    return direct, rollup
