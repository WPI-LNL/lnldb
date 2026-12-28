"""
Every form the finance pages put in front of a Treasurer.

The organizing idea is Poka-Yoke: wherever a rule can be enforced by the
form not *having* a field, it is enforced that way rather than by
validating one. :class:`BaseAllocationForm` removes expense routing from a
revenue form outright, so a revenue entry cannot carry a spend category even
if the client-side JS is bypassed, which matters, because the database
has a constraint saying the same thing and a stray value would surface as
an IntegrityError rather than a field error.

The custom fields in ``fields.py`` exist for a related reason. A dropdown is a
place to make a quiet mistake, so each one is labeled with whatever makes
the wrong option obviously wrong: the year a funding request belongs to,
how much of a line is left, which purchase a refund is against.

The package is split by subject, and this file brings every name back
together, so ``from finance.forms import X`` works for all of them:

* ``fields.py``: the shared crispy helper, the dropdown drawn without
  templates, and the labeled pickers and choice fields.
* ``uploads.py``: uploading Workday exports.
* ``entries.py``: the entry forms (:class:`BaseAllocationForm`,
  :class:`AllocationForm`, :class:`ReconcileForm`) and :class:`KeepsOthers`.
* ``encumbrances.py``: encumbrances and their lines.
* ``splits.py``: splitting a bank line into several entries.
* ``bulk.py``: the ledger's and the queue's bulk bars.
* ``funding.py``: funding requests, budgets and their lines, and project tags.
* ``balances.py``: checkpoints, fund transfers, opening balances and year close.
"""
from finance.forms.fields import (
    finance_form_helper,
    _drawn,
    _drawn_attrs,
    QuickSelects,
    QUICK_SELECTS,
    share_row_choices,
    rows_and_blank,
    ProjectTagChoiceField,
    FRLineSelect,
    FRLineChoiceIterator,
    FRLineChoiceField,
    FundingKindSelect,
    LineRequestChoiceField,
    REQUEST_ORDER,
    open_fr_lines,
    offer_fr_lines,
    fr_request_mismatch,
    cross_year_problem,
    RefundTargetChoiceField,
    FundingRequestChoiceField,
    MultiBillChoiceIterator,
    MultiBillChoiceField,
    RevenueSourceSelect,
    FundSourceSelect,
)
from finance.forms.uploads import (
    MultipleFileInput,
    MultipleFileField,
    WorkdayCSVUploadForm,
)
from finance.forms.entries import (
    name_boxes,
    REQUESTS_TO_PAY,
    BaseAllocationForm,
    KeepsOthers,
    RowSinceOpened,
    FoldedBoxes,
    AllocationForm,
    ReconcileForm,
)
from finance.forms.encumbrances import (
    unname_receipt,
    EncumbranceForm,
    EncumbranceLineForm,
    POEncumbranceLineForm,
    BaseEncumbranceLineFormSet,
    EncumbranceLineFormSet,
)
from finance.forms.splits import (
    SplitLineForm,
    BaseSplitFormSet,
    SplitFormSet,
)
from finance.forms.bulk import (
    BULK_CHECK_HINT,
    bulk_refusal,
    BulkSelectionForm,
    BulkActionForm,
    BulkReconcileForm,
    OpenEncumbranceChoiceField,
    BulkEncumbranceForm,
)
from finance.forms.funding import (
    kind_for,
    FundingRequestForm,
    FRLineItemForm,
    BaseFRLineItemFormSet,
    FRLineItemFormSet,
    BudgetCategoryForm,
    BaseBudgetCategoryFormSet,
    BudgetCategoryFormSet,
    ProjectTagForm,
)
from finance.forms.balances import (
    _money_field,
    BalanceCheckpointForm,
    FundTransferForm,
    OpeningBalancesForm,
    YearCloseForm,
)

__all__ = [
    'finance_form_helper',
    '_drawn',
    '_drawn_attrs',
    'QuickSelects',
    'QUICK_SELECTS',
    'share_row_choices',
    'rows_and_blank',
    'ProjectTagChoiceField',
    'FRLineSelect',
    'FRLineChoiceIterator',
    'FRLineChoiceField',
    'FundingKindSelect',
    'LineRequestChoiceField',
    'REQUEST_ORDER',
    'open_fr_lines',
    'offer_fr_lines',
    'fr_request_mismatch',
    'cross_year_problem',
    'RefundTargetChoiceField',
    'FundingRequestChoiceField',
    'MultiBillChoiceIterator',
    'MultiBillChoiceField',
    'RevenueSourceSelect',
    'FundSourceSelect',
    'MultipleFileInput',
    'MultipleFileField',
    'WorkdayCSVUploadForm',
    'name_boxes',
    'REQUESTS_TO_PAY',
    'BaseAllocationForm',
    'KeepsOthers',
    'RowSinceOpened',
    'FoldedBoxes',
    'AllocationForm',
    'ReconcileForm',
    'unname_receipt',
    'EncumbranceForm',
    'EncumbranceLineForm',
    'POEncumbranceLineForm',
    'BaseEncumbranceLineFormSet',
    'EncumbranceLineFormSet',
    'SplitLineForm',
    'BaseSplitFormSet',
    'SplitFormSet',
    'BULK_CHECK_HINT',
    'bulk_refusal',
    'BulkSelectionForm',
    'BulkActionForm',
    'BulkReconcileForm',
    'OpenEncumbranceChoiceField',
    'BulkEncumbranceForm',
    'kind_for',
    'FundingRequestForm',
    'FRLineItemForm',
    'BaseFRLineItemFormSet',
    'FRLineItemFormSet',
    'BudgetCategoryForm',
    'BaseBudgetCategoryFormSet',
    'BudgetCategoryFormSet',
    'ProjectTagForm',
    '_money_field',
    'BalanceCheckpointForm',
    'FundTransferForm',
    'OpeningBalancesForm',
    'YearCloseForm',
]
