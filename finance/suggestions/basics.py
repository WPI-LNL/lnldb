"""
How sure a suggestion is, where it came from, and :class:`Suggestion`, which
every suggester returns.
"""
from finance.models import SuggestionRule


HIGH, MEDIUM, LOW = 'high', 'medium', 'low'

#: Where a filled-in answer came from. See the module docstring; the order is
#: the order the suggesters try them in, most specific first.
AWARD, MEMO, EXPORT, DEFAULT, GUESS = 'award', 'memo', 'export', 'default', 'guess'
KEPT = 'kept'

#: The sources that entitle an answer to fill the form in rather than offer a
#: chip. ``GUESS`` is deliberately the only one left out.
FILLS_IN = (AWARD, MEMO, EXPORT, DEFAULT, KEPT)


def document_type_of(txn):
    """ Workday's Document Type for a line, trimmed and in lowercase, so it compares with the constants here. """
    return (txn.document_type or '').strip().lower()


def active_suggestion_rules():
    """ The rule table in priority order, category preloaded. """
    return list(SuggestionRule.objects.filter(is_active=True,
                                              spend_category__is_active=True)
                .select_related('spend_category'))


class Suggestion:
    """
    One proposed value for one field, and why it is being proposed.

    ``source`` is the interesting part; see the module docstring. It decides
    whether the form pre-fills this or only offers it, and it decides what
    the caption under the box says, which is what keeps a filled box from
    claiming more certainty than it has.
    """

    def __init__(self, value, confidence, reason, label='', source=GUESS):
        self.value = value
        self.confidence = confidence
        self.reason = reason
        self.label = label
        self.source = source

    def __repr__(self):
        return "<Suggestion %s (%s, %s)>" % (self.value, self.confidence, self.source)

    @property
    def is_lookup(self):
        """
        Whether this may fill the form in, rather than only offer itself.

        True for any of the sources in :data:`FILLS_IN`. The forms and
        templates ask this question, not which source it was.
        """
        return self.source in FILLS_IN

    @property
    def css_class(self):
        """ The end of the chip's class for this confidence: ``fin-suggest-success``, ``-info`` or ``-default``. """
        return {HIGH: 'success', MEDIUM: 'info', LOW: 'default'}.get(self.confidence, 'default')
