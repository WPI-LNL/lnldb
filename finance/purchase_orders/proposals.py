"""
What an upload proposes: the review page's sections, and the groups and rows
in them.
"""
from finance.models import ZERO, dollars, money


NEW, ADOPT, CREDITED, NEEDS_YOU = 'new', 'adopt', 'credited', 'needs_you'
CHANGED, RELEASE = 'changed', 'release'

#: Sections that change encumbrance lines already there, rather than add new ones.
KEEP_IN_STEP = (CHANGED, RELEASE)

#: Sections of the review page, in order: (kind, heading, explanation). The
#: explanations are listed in the page's folded *How this works*.
SECTIONS = (
    (NEW, "New", "open purchase order lines with nothing encumbered for them yet."),
    (ADOPT, "Replaces your encumbrance",
     "an encumbrance you made by hand that looks like this order. Applying it replaces your "
     "encumbrance's line with the PO's lines at the PO's amounts, and keeps your fund, SGA line, "
     "category and event. Ticked only when one order fits."),
    (CHANGED, "Changed in Workday",
     "lines already encumbered whose amount Workday changed since the last upload, or that lnldb "
     "holds less for than is still to be charged. Applying one changes what is encumbered and "
     "keeps everything else about it. A line split between funds changes in proportion."),
    (RELEASE, "Finished: release what's left",
     "lines with money still encumbered that will not be charged again: Workday has closed the "
     "purchase order, or the ledger has charged the line in full. Applying one removes what is "
     "still encumbered; what was already charged stays. Not ticked when Workday still expects "
     "a charge."),
    (NEEDS_YOU, "Needs you",
     "lines that couldn't be saved as filled in; the reason is above each. Not ticked: fill them "
     "in and tick them, or leave them."),
    (CREDITED, "Charged, then credited back",
     "Workday charged these lines, credited the charge back, and still holds them open. That "
     "happens when an order is canceled, and also when the supplier will bill again, for "
     "example once the delivery is received in Workday. Not ticked: tick them if you expect to "
     "pay, or ask procurement to close the purchase orders listed."),
)

class ProposalRow:
    """ One encumbrance line an upload proposes, before its form is built. """

    def __init__(self, prefix, po_line, amount, suggestions, initial=None):
        self.prefix = prefix
        self.po_line = po_line
        self.amount = money(amount)
        self.suggestions = suggestions
        self.initial = dict(initial or {})
        self.form = None


class Adjustment:
    """
    One open encumbrance line a later upload changes: what it holds now and
    what it would hold, both as positive amounts. ``new`` of zero releases it.
    """

    def __init__(self, entry, old, new):
        self.entry = entry
        self.old = money(old)
        self.new = money(new)

    @property
    def difference(self):
        return self.new - self.old


class ProposalGroup:
    """
    What applying one tick box does: one PO line encumbered, one hand-made
    encumbrance line replaced by its PO's lines, or the open encumbrance lines
    of one PO line changed or released.
    """

    def __init__(self, kind, key, po_lines, ticked=True, replaces=None):
        self.kind = kind
        self.key = key
        self.po_lines = po_lines
        self.ticked = ticked
        self.replaces = replaces
        self.rows = []
        #: For a change or release: [Adjustment], one per open line.
        self.adjustments = []
        #: Facts worth knowing; and things to check before ticking, shown louder.
        self.notes = []
        self.warnings = []

    @property
    def keeps_in_step(self):
        return self.kind in KEEP_IN_STEP

    @property
    def columns(self):
        """ How many columns the group's table has, for its heading row. """
        return 5 if self.keeps_in_step else 8

    @property
    def held(self):
        """ What the lines being changed hold now. """
        return sum((adjustment.old for adjustment in self.adjustments), ZERO)

    @property
    def becomes(self):
        """ What they would hold afterwards. """
        return sum((adjustment.new for adjustment in self.adjustments), ZERO)

    @property
    def order(self):
        return self.po_lines[0].purchase_order

    @property
    def total(self):
        return sum((row.amount for row in self.rows), ZERO)

    @property
    def tick_name(self):
        return 'apply-%s' % self.key

    @property
    def lines_label(self):
        """ ``26100578-PO · lines 3, 4, 5`` """
        numbers = [str(line.line_number) for line in self.po_lines]
        return "%s · line%s %s" % (self.order.number, 's' if len(numbers) > 1 else '',
                                   ', '.join(numbers))

    @property
    def memos(self):
        """ The lines' memos, each once, or their items where a memo is blank. """
        out = []
        for line in self.po_lines:
            text = line.memo or line.item
            if text and text not in out:
                out.append(text)
        return out

    @property
    def goods(self):
        return sum((money(line.extended) for line in self.po_lines), ZERO)

    @property
    def extras(self):
        """ Freight, tax and other charges on the lines. """
        return sum((line.extras for line in self.po_lines), ZERO)

    @property
    def obligation(self):
        return sum((money(line.obligation) for line in self.po_lines), ZERO)

    @property
    def account(self):
        """ The account the lines are in, e.g. ``226-AG``, or ``''``. """
        return self.po_lines[0].partition_code_label


class Review:
    """ Everything one upload of the report would change, for the review page. """

    def __init__(self, po_file):
        self.po_file = po_file
        self.groups = []
        self.charged_in_full = 0
        self.on_finished_orders = 0
        self.already_encumbered = 0
        self.waiting_to_match = 0
        # [(po_line, how much more than its order the ledger has charged)]
        self.over_charged = []
        # [(PurchaseOrder, what is encumbered on it, an Encumbrance id)]: orders
        # with money encumbered that the report doesn't list.
        self.missing = []
        # {PO line key: what was ordered before Workday cut it}: the cuts not made here yet.
        self.cuts = {}

    def groups_of(self, kind):
        return [group for group in self.groups if group.kind == kind]

    @property
    def sections(self):
        """ ``[(kind, heading, explanation, groups)]`` for the sections that have any. """
        return [(kind, heading, text, self.groups_of(kind)) for kind, heading, text in SECTIONS
                if self.groups_of(kind)]

    @property
    def nothing_to_do(self):
        """ The lines needing nothing, counted by why, as phrases for the page's footer. """
        out = []
        for count, what in ((self.charged_in_full, "already charged in full"),
                            (self.on_finished_orders, "on closed purchase orders"),
                            (self.already_encumbered, "already encumbered"),
                            (self.waiting_to_match,
                             "on closed purchase orders with charges still to match in the queue")):
            if count:
                out.append("%s line%s %s" % (count, '' if count == 1 else 's', what))
        return out

    @property
    def over_charged_warnings(self):
        """
        One sentence per line the ledger has charged past its order. A supplier
        that ships the wrong thing often bills again and credits later, so
        nothing is encumbered for it, but the treasurer should know.
        """
        return ["%s · line %s (%s) is charged %s more than ordered, so nothing is encumbered for it. "
                "If the supplier billed twice, a credit should follow."
                % (line.purchase_order.number, line.line_number, line.purchase_order.supplier,
                   dollars(excess))
                for line, excess in self.over_charged]

    @property
    def ticked_total(self):
        return sum((group.total for group in self.groups if group.ticked), ZERO)

    @property
    def ticked_changes(self):
        """ How many ticked groups change or release lines already encumbered. """
        return sum(1 for group in self.groups if group.ticked and group.keeps_in_step)

    @property
    def missing_total(self):
        return sum((held for order, held, header in self.missing), ZERO)

    @property
    def apply_label(self):
        """ The button's words for what is ticked; po_review.js keeps them up to date. """
        return apply_label(self.ticked_total, self.ticked_changes)

    @property
    def all_sections(self):
        """ Every section's heading and explanation, for *How this works*. """
        return [(heading, text) for kind, heading, text in SECTIONS]

    @property
    def credited_orders(self):
        """ The PO numbers holding lines charged and credited back, for procurement. """
        numbers = []
        for group in self.groups_of(CREDITED):
            if group.order.number not in numbers:
                numbers.append(group.order.number)
        return numbers

    def group(self, key):
        for group in self.groups:
            if group.key == key:
                return group
        return None


def apply_label(total, changes):
    """
    ``Encumber $1,100.00``, ``Apply 2 changes``, or both joined: what the
    review page's button says it will do.
    """
    changed = "%s %s change%s" % ("apply" if total else "Apply", changes, '' if changes == 1 else 's')
    if total and changes:
        return "Encumber %s and %s" % (dollars(total), changed)
    if changes:
        return changed
    return "Encumber %s" % dollars(total)
