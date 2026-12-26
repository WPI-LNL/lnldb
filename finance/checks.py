"""
Checks: the rules the Treasurer can save past.

Finance has three kinds of rule:

* a **check** says "this isn't how it normally goes": a typo guard, or an
  SGA or LNL habit. Whoever is making the change can override it: tick *Save
  anyway* and say why. The save goes through and a
  :class:`~finance.models.RuleOverride` records it. This module is checks.
* a **fixed rule** would make lnldb's own figures contradict each other if it
  were broken: entries that don't add up to their Workday line, say. It
  stays a plain refusal, and the refusal names another way to record the odd
  case.
* **missing input**, a box left empty, has nothing to override.

A new refusal in finance is a check unless it is a fixed rule. That is what
lets the books carry on when SGA or Workday does something nobody predicted,
without a code change.

How a check works:

#. The rule calls :func:`check` (in a model's ``clean()``) or
   :func:`check_form` (in a form's), naming the record it is about and the
   **fingerprint**: the value it is about, such as the request number.
#. The check is skipped when this save acknowledged it, or when the record
   already holds an override in effect for the same rule and fingerprint. So
   editing the notes of a ``?.25.X`` request doesn't ask again, but changing
   its number does.
#. Otherwise it is a :class:`Check`, a ``ValidationError`` the page can tell
   apart from the others. The page lists the checks in an amber box with a
   *Save anyway* tick and a *Why* box (:class:`OverrideForm`), offered once
   nothing else is wrong.
#. Ticked and saved, :func:`record_overrides` writes one override for each
   check acknowledged, and marks any the record no longer trips as no longer
   needed.

The admin runs the same ``clean()``, so it respects overrides already made, but
doesn't offer *Save anyway* itself.
"""
import hashlib

from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.utils import timezone

#: Every check there is, by the code it is recorded under, with what the
#: Overrides report calls it.
RULES = {
    'reference-format': "Request number not in SGA's format",
    'reference-year': "Request number's year isn't the request's",
    'budget-name-year': "Budget name doesn't say its year",
    'one-budget-a-year': "More than one budget in a year",
    'approved-below-spent': "Approved amount below what's spent",
    'pending-with-money': "Line with money on it put back to pending",
    'request-id-twice': "Two budget lines with one Request ID",
    # Entries.
    'source-fund': "Income in a fund its source doesn't pay into",
    'sga-money-unnamed': "SGA's money in without its request or budget",
    'sga-spending-no-line': "SGA money spent without naming a line",
    'line-not-approved': "Charged to a line SGA hasn't approved",
    'payment-wrong-fund': "SGA's payment in a fund that doesn't draw on it",
    'line-wrong-fund': "Charged to a line its fund doesn't draw on",
    # Allowed by a box the page already had; recorded the same way.
    'cross-year': "Charged to another fiscal year's request",
    'partition-crossed': "Counted on the other side from its account",
    'po-double-count': "Settled despite an open purchase order encumbrance",
    # Billing.
    'worktag-format': "Worktag not in Workday's format",
    'worktag-unconfirmed': "Worktag not confirmed with the client",
    'isd-format': "ISD number not in Workday's format",
    'isd-twice': "One ISD recorded on two bills",
    'isd-after-today': "ISD created after the day it was recorded",
    'sent-after-today': "Bill marked sent after the day it was recorded",
    'sent-before-billed': "Bill marked sent before it was made",
    'paid-after-today': "Bill marked paid after the day it was recorded",
    'percent-range': "Fee or discount beyond 100%",
    'rental-credit': "Sub-rental entered as a credit",
    'mixed-clients': "One multi-bill for different clients",
    'closed-money-owed': "Closed with money still owed",
    'bill-below-zero': "Bill below zero",
    'bill-not-reviewed': "Billed a canceled or unreviewed event",
    'second-bill': "Second bill for one event",
    # Encumbrances and balances.
    'encumbered-twice': "Encumbrance like one already there",
    'transfer-fund-elsewhere': "Transfer names a fund held in another account",
    # Ways through a fixed rule (finance.corrections), recorded the same way.
    'line-removed': "Workday line removed",
    'side-moved': "Moved to the other side with its money",
}

#: Checks about a moment rather than a state: charging a line nobody had
#: approved, settling past an open encumbrance, closing an event still owed
#: for, billing one that isn't reviewed or has a bill already, or an
#: encumbrance that looked like another when it was new. A later save
#: doesn't trip them again (the entry is already on the line, the charge already
#: settled) and that is no reason to call the override no longer needed.
ONE_OFF_RULES = frozenset(('line-not-approved', 'po-double-count', 'side-moved', 'closed-money-owed',
                           'bill-not-reviewed', 'second-bill', 'encumbered-twice'))

#: Checks a page lets through with a box it already had (note_override),
#: so a save past one isn't news to whoever ticked it.
TICKED_RULES = frozenset(('cross-year', 'partition-crossed', 'po-double-count', 'mixed-clients'))


class Check(ValidationError):
    """
    A rule a record broke that the Treasurer may save past.

    ``record`` is the model instance it is about (saved or not), and
    ``fingerprint`` the value: what an override is kept for.
    """

    def __init__(self, rule, message, record, fingerprint=''):
        if rule not in RULES:
            raise ValueError("Unknown check %r: add it to finance.checks.RULES." % rule)
        super().__init__(message, code='check')
        self.rule = rule
        self.record = record
        self.fingerprint = str(fingerprint)[:255]
        self.acknowledged = False
        #: The reason, when the page let it through its own way rather than
        #: through Save anyway (:func:`note_override`), or it was carried over
        #: from another record (:func:`inherit_overrides`).
        self.reason = ''
        #: Who decided it, when that was someone other than whoever is saving.
        self.by = None
        #: Another record the message is about, for the page to link to.
        self.about = None

    @property
    def label(self):
        """ What the Overrides report calls the rule. """
        return RULES[self.rule]

    @property
    def token(self):
        """
        Which check this is, as the page acknowledges it: the rule, the record
        and the value, so ticking *Save anyway* covers the checks that were on
        the page and not one that turns up on the next try.
        """
        return check_token(self.rule, self.record, self.fingerprint)


def check_token(rule, record, fingerprint):
    """ See :attr:`Check.token`. A record not saved yet is ``new`` of its kind. """
    identity = '%s|%s|%s|%s' % (rule, record._meta.label_lower,
                                record.pk if record.pk is not None else 'new', fingerprint)
    return hashlib.sha1(identity.encode('utf-8')).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Raising a check
# ---------------------------------------------------------------------------

def _fired(record):
    """ The checks ``record`` tripped in this save, by token, overridden or not. """
    return record.__dict__.setdefault('_checks_fired', {})


def stored_overrides(record):
    """ The overrides in effect for ``record``; none for a record not saved yet. """
    from finance.models import RuleOverride

    if record.pk is None:
        return RuleOverride.objects.none()
    return RuleOverride.objects.filter(
        content_type=ContentType.objects.get_for_model(record, for_concrete_model=False),
        object_id=record.pk, cleared_on__isnull=True)


def is_overridden(tripped):
    """
    Whether ``tripped`` is to be let through: acknowledged on this page,
    overridden before for the same value, or carried over from the record it
    was made from.
    """
    record = tripped.record
    # Asked first: a save sent twice acknowledges a check its first sending already recorded.
    if stored_overrides(record).filter(rule=tripped.rule, fingerprint=tripped.fingerprint).exists():
        return True
    if tripped.token in getattr(record, '_acknowledged', ()):
        tripped.acknowledged = True
        return True
    for override in getattr(record, '_inherited', ()):
        if (override.rule, override.fingerprint) == (tripped.rule, tripped.fingerprint):
            tripped.acknowledged = True
            tripped.reason = override.reason
            tripped.by = override.created_by
            return True
    return False


def inherit_overrides(record, source):
    """
    Let ``record`` through the checks ``source`` was saved past, for the same
    values: an entry drawn from an encumbrance line was decided about when
    the encumbrance was. :func:`record_overrides` then records them on
    ``record`` too, with the original reason and who gave it.
    """
    record._inherited = list(stored_overrides(source).select_related('created_by'))


def trip(rule, message, record, fingerprint=''):
    """
    The :class:`Check` for ``record`` breaking ``rule``, noted as tripped; or
    ``None`` when it is overridden and the save may go on.
    """
    tripped = Check(rule, message, record, fingerprint)
    _fired(record)[tripped.token] = tripped
    return None if is_overridden(tripped) else tripped


def check(errors, field, record, rule, message, fingerprint=''):
    """
    In a model's ``clean()``: add the check to ``errors`` (a dict of field
    to list of errors, raised together at the end) unless it is overridden.
    """
    tripped = trip(rule, message, record, fingerprint)
    if tripped is not None:
        errors.setdefault(field, []).append(tripped)


def check_form(form, field, rule, message, fingerprint='', record=None):
    """
    In a form's ``clean()``: :func:`check`, on the form's own instance by
    default. Returns whether it stopped the save.
    """
    tripped = trip(rule, message, form.instance if record is None else record, fingerprint)
    if tripped is not None:
        form.add_error(field, tripped)
    return tripped is not None


def note_override(record, rule, message, fingerprint, reason):
    """
    A check the page already lets through its own way (the *Charge a
    different fiscal year* tick, the partition's reason box, *Settle anyway*,
    a multi-bill's *Bill these together* tick)
    noted so :func:`record_overrides` records it like any other, with
    ``reason`` as its reason. Once recorded for this value, it isn't again.
    """
    tripped = Check(rule, message, record, fingerprint)
    _fired(record)[tripped.token] = tripped
    if not stored_overrides(record).filter(rule=rule, fingerprint=tripped.fingerprint).exists():
        tripped.acknowledged = True
        tripped.reason = reason
    return tripped


# ---------------------------------------------------------------------------
# On the page
# ---------------------------------------------------------------------------

def acknowledge(records, tokens):
    """
    Tell each of ``records`` which checks this save may let through, before
    the forms are validated. Also forgets what an earlier validation tripped.
    """
    for record in records:
        record._acknowledged = frozenset(tokens)
        record.__dict__.pop('_checks_fired', None)


def take_checks(form):
    """
    Take the checks out of a form's errors, so they show in the amber box
    rather than in red beside the boxes, and return them. Whatever is left is
    something to fix.
    """
    if getattr(form, '_errors', None) is None:
        return []
    found = []
    for field in list(form._errors):
        kept = form.error_class(error_class='nonfield' if field == NON_FIELD_ERRORS else None,
                                renderer=form.renderer, field_id=form._errors[field].field_id)
        for error in form._errors[field].as_data():
            if isinstance(error, Check):
                found.append(error)
            else:
                kept.append(error)
        if kept:
            form._errors[field] = kept
        else:
            del form._errors[field]
    return found


def take_formset_checks(formset):
    """ :func:`take_checks` across a formset's rows and its own errors. """
    found = []
    for form in formset.forms:
        found.extend(take_checks(form))
    non_form = formset._non_form_errors
    if non_form:
        kept = formset.error_class(error_class='nonform', renderer=formset.renderer)
        for error in non_form.as_data():
            if isinstance(error, Check):
                found.append(error)
            else:
                kept.append(error)
        formset._non_form_errors = kept
    return found


def unique_checks(checks):
    """ ``checks`` with each one once, in order, by token. """
    seen, out = set(), []
    for tripped in checks:
        if tripped.token not in seen:
            seen.add(tripped.token)
            out.append(tripped)
    return out


class OverrideForm(forms.Form):
    """
    The *Save anyway* box. ``tokens`` are the checks the page showed; ticking
    the box with a reason lets exactly those through on the next save.
    """
    tokens = forms.CharField(required=False, widget=forms.HiddenInput)
    confirm = forms.BooleanField(required=False, label="Save anyway")
    reason = forms.CharField(
        required=False, max_length=500, label="Why",
        widget=forms.TextInput(attrs={'class': 'form-control'}),
        help_text="One line for whoever looks at this later.")

    def __init__(self, *args, **kwargs):
        self.checks = kwargs.pop('checks', ())
        super().__init__(*args, **kwargs)

    def acknowledged(self):
        """
        The tokens to let through on this save: those the page showed, when
        the box is ticked and there is a reason; otherwise none.
        """
        if not self.is_bound or not self.is_valid():
            return frozenset()
        if not self.cleaned_data.get('confirm') or not self.reason_given:
            return frozenset()
        return frozenset(token for token in (self.cleaned_data.get('tokens') or '').split(',')
                         if token)

    @property
    def reason_given(self):
        return ' '.join((self.cleaned_data.get('reason') or '').split()) if self.is_valid() else ''

    @property
    def ticked_without_reason(self):
        """ The box ticked but *Why* left empty, which saves nothing. """
        return self.is_bound and self.is_valid() and self.cleaned_data.get('confirm') \
            and not self.reason_given

    def for_page(self, checks):
        """
        The box as the page draws it after a save stopped: the checks listed,
        the tick cleared, the reason kept.
        """
        reason = self.cleaned_data.get('reason', '') if self.is_bound and self.is_valid() else ''
        return OverrideForm(
            initial={'tokens': ','.join(tripped.token for tripped in checks), 'reason': reason},
            checks=checks, prefix=self.prefix)

    #: Set by the page when *Save anyway* was ticked with no reason.
    missing_reason = False


def checks_payload(checks, posted, fixes_needed):
    """
    The amber box as JSON, for a page that saves without reloading (the
    queue): what to list, which checks it covers, the field names to post
    back, and whether *Save anyway* can be offered yet.
    """
    reason = posted.cleaned_data.get('reason', '') if posted.is_bound and posted.is_valid() else ''
    return {
        'messages': [str(tripped.message) for tripped in checks],
        'tokens': ','.join(tripped.token for tripped in checks),
        'prefix': posted.prefix,
        'reason': reason,
        'fixes_needed': bool(fixes_needed),
        'missing_reason': bool(posted.ticked_without_reason),
    }


# ---------------------------------------------------------------------------
# After the save
# ---------------------------------------------------------------------------

def record_overrides(records, reason, user, rules=None):
    """
    After a save: write an override for each check one of ``records``
    tripped and this save acknowledged, and mark as no longer needed any it
    held that nothing tripped this time.

    Only overrides of ``rules`` are cleared, when it is given: the checks this
    page asks. Without it, call this only for records whose every check was
    run in this save, or an override for a check that wasn't asked
    would be cleared. Returns the overrides written.
    """
    from finance.models import RuleOverride

    written = []
    now = timezone.now()
    for record in records:
        if record.pk is None:
            # Deleted in this save.
            continue
        fired = _fired(record).values()
        tripped = {(item.rule, item.fingerprint) for item in fired}
        for item in fired:
            if not item.acknowledged:
                continue
            written.append(RuleOverride.objects.create(
                content_type=ContentType.objects.get_for_model(record, for_concrete_model=False),
                object_id=record.pk, rule=item.rule, message=str(item.message),
                fingerprint=item.fingerprint, reason=item.reason or reason,
                created_by=item.by or user))
            item.acknowledged = False
        for override in stored_overrides(record):
            if override.rule in ONE_OFF_RULES or (rules is not None and override.rule not in rules):
                continue
            if (override.rule, override.fingerprint) not in tripped:
                override.cleared_on = now
                override.save(update_fields=['cleared_on'])
        record.__dict__.pop('_checks_fired', None)
        record.__dict__.pop('_inherited', None)
        record._acknowledged = frozenset()
    return written


def clear_overrides(record, rules=None):
    """
    Mark ``record``'s overrides of ``rules`` (all of them, without) no longer
    needed, when what they were about is gone: the ISD taken off a bill, the
    bill marked unpaid, the charge deleted.
    """
    overrides = stored_overrides(record)
    if rules is not None:
        overrides = overrides.filter(rule__in=rules)
    overrides.update(cleared_on=timezone.now())


def saved_past(written):
    """
    The overrides in ``written`` the person saving should hear about: those
    from *Save anyway*, not from a box the page already had.
    """
    return [item for item in written if item.rule not in TICKED_RULES]


def stopped_page(posted, *forms):
    """
    After a save stopped, on a page with :class:`OverrideForm`: the box to
    draw, with the checks taken out of ``forms`` (forms or formsets), and
    whether something else must be fixed first. ``(override, fixes_needed)``.
    """
    found = []
    for form in forms:
        found.extend(take_formset_checks(form) if hasattr(form, 'forms') else take_checks(form))
    checks = unique_checks(found)
    override = posted.for_page(checks)
    override.missing_reason = bool(posted.ticked_without_reason and checks)
    fixes_needed = any(_has_errors(form) for form in forms)
    return override, fixes_needed


def _has_errors(form):
    if hasattr(form, 'forms'):
        return any(sub.errors for sub in form.forms) or bool(form.non_form_errors())
    return bool(form.errors)


def overrides_for(records):
    """ The overrides in effect for any of ``records``, oldest first. """
    from finance.models import RuleOverride

    by_type = {}
    for record in records:
        if record.pk is not None:
            kind = ContentType.objects.get_for_model(record, for_concrete_model=False)
            by_type.setdefault(kind.pk, set()).add(record.pk)
    if not by_type:
        return []
    found = []
    for kind, pks in by_type.items():
        found.extend(RuleOverride.objects.filter(content_type_id=kind, object_id__in=pks,
                                                 cleared_on__isnull=True)
                     .select_related('created_by'))
    return sorted(found, key=lambda override: (override.created_on, override.pk))
