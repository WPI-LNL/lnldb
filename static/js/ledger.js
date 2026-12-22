/* Spreadsheet ledger: multi-select and the bulk action bar. Which columns show is the site's Columns menu (lnl.js).
   jQuery and Bootstrap 5; written in ES5, like the rest of lnldb's scripts. */
(function ($) {
    'use strict';

    /* ---- Multi-select ----------------------------------------------------- */
    var $bar = $('#fin-bulk-bar');
    var $count = $('#fin-bulk-count');
    var $selected = $('#fin-bulk-selected');
    var lastChecked = null;

    function selectedIds() {
        return $('.fin-row-check:checked').map(function () { return this.value; }).get();
    }

    function refresh() {
        var ids = selectedIds();
        $count.text(ids.length);
        $selected.val(ids.join(','));
        $bar.toggleClass('is-visible', ids.length > 0);
        $('.fin-row-check').each(function () {
            $(this).closest('tr').toggleClass('fin-row-selected', this.checked);
        });
        var total = $('.fin-row-check').length;
        $('#fin-select-all').prop('checked', total > 0 && ids.length === total);
    }

    $('#fin-select-all').on('change', function () {
        $('.fin-row-check').prop('checked', this.checked);
        refresh();
    });

    $('.fin-row-check').on('click', function (e) {
        // Shift-click selects a contiguous range, like a real spreadsheet.
        if (e.shiftKey && lastChecked && lastChecked !== this) {
            var boxes = $('.fin-row-check');
            var start = boxes.index(lastChecked);
            var end = boxes.index(this);
            var checked = this.checked;
            boxes.slice(Math.min(start, end), Math.max(start, end) + 1)
                 .prop('checked', checked);
        }
        lastChecked = this;
        refresh();
    });

    $('#fin-bulk-cancel').on('click', function () {
        $('.fin-row-check, #fin-select-all').prop('checked', false);
        refresh();
    });

    /* ---- Bulk action: show only the relevant value picker ------------------ */
    function syncBulkValue() {
        var action = $('#fin-bulk-action').val();
        $('.fin-bulk-value').each(function () {
            $(this).toggle($(this).data('for') === action);
        });
    }

    $('#fin-bulk-action').on('change', syncBulkValue);
    syncBulkValue();

    $('#fin-bulk-form').on('submit', function () {
        $selected.val(selectedIds().join(','));
    });

    refresh();
})(jQuery);
