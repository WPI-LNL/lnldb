""" Re-exported so ``finance/urls.py`` can refer to ``views.<name>`` uniformly. """
# flake8: noqa: F401
from finance.views.balances import (balance_sheet, checkpoint_delete, checkpoint_new,
                                    close_year, opening_balances, reopen_year, transfer_delete,
                                    transfer_new)
from finance.views.billing import (BillingCreate, BillingDelete, BillingEmailCreate, BillingUpdate,
                                   MultiBillingDelete, MultiBillingEmailCreate, bill_isd, bill_mark_paid,
                                   bill_mark_sent, bill_mark_unpaid, bill_worktag, billing_close, billing_page,
                                   generate_multibill_pdf,
                                   multibill_charge, multibill_charge_delete, multibill_detail, multibill_edit,
                                   multibill_isd, multibill_list, multibill_mark_paid, multibill_mark_sent,
                                   multibill_mark_unpaid,
                                   multibill_update_total, multibill_worktag, no_bill_needed,
                                   no_bill_needed_undo, sent_multibill_pdf)
from finance.views.corrections import move_to_other_side, remove_line
from finance.views.dashboard import dashboard
from finance.views.detail import entry_delete, entry_detail, receipt, transaction_detail
from finance.views.events import event_pnl
from finance.views.ingest import (bulk_match_encumbrance, bulk_match_purchase_orders, bulk_reconcile, encumbrance,
                                 encumbrance_delete, match_encumbrance, po_review, queue, reconcile,
                                 settle, suggestions_json, unreconcile, upload, upload_confirm)
from finance.views.ledger import bulk_action, ledger
from finance.views.projects import (funding_detail, funding_edit, funding_list, project_edit,
                                    project_explorer)
from finance.views.reports import (budget_report_save, delete_kept_report, keep_report, kept_report, report,
                                   report_list)
