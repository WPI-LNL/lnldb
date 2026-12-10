/* Split-purchase modal: live remainder, and a Save button that stays disabled
   until the unallocated remainder is exactly $0.00. */
(function ($) {
    'use strict';

    var $form = $('#fin-split-form');
    if (!$form.length) { return; }

    var $remainder = $('#fin-remainder');
    var $save = $('#fin-split-save');
    var $hint = $('#fin-split-hint');
    /* Work in integer cents. Floating-point dollars would let 0.1 + 0.2 read as
       unbalanced, which is exactly the bug this control exists to prevent. */
    function cents(value) {
        var n = parseFloat(value);
        if (isNaN(n)) { return 0; }
        return Math.round(n * 100);
    }

    /* Amounts are typed unsigned, as they read on the receipt: the bank line
       says which way the money went, and the server gives every slice its
       sign (SplitLineForm.clean_amount). So everything here is a magnitude,
       and a minus typed out of habit counts the same. */
    var targetCents = Math.abs(cents($remainder.data('target')));

    /* As the finance pages write a figure: $0 for nothing, and parentheses
       below zero. */
    function money(c) {
        if (!c) { return '$0'; }
        var body = '$' + (Math.abs(c) / 100).toLocaleString(undefined, {
            minimumFractionDigits: 2, maximumFractionDigits: 2
        });
        return c < 0 ? '(' + body + ')' : body;
    }

    function recalc() {
        var total = 0;
        $form.find('.split-amount').each(function () {
            var $row = $(this).closest('tr');
            var $del = $row.find('input[type="checkbox"][name$="-DELETE"]');
            if ($del.length && $del.is(':checked')) { return; }
            total += Math.abs(cents($(this).val()));
        });

        var remainder = targetCents - total;
        var balanced = (remainder === 0) && (total !== 0);

        $remainder.text(money(remainder))
                  .toggleClass('is-balanced', balanced)
                  .toggleClass('is-unbalanced', !balanced);

        $save.prop('disabled', !balanced);

        if (balanced) {
            $hint.text('Balanced — ready to save.').removeClass('text-danger').addClass('text-success');
        } else if (total === 0) {
            $hint.text('Enter at least one entry.').removeClass('text-success text-danger');
        } else {
            $hint.text(money(Math.abs(remainder)) +
                       (remainder < 0 ? ' more than the line.' : ' left to settle.'))
                 .removeClass('text-success').addClass('text-danger');
        }
    }

    $form.on('input change', '.split-amount, input[name$="-DELETE"]', recalc);

    // A row added by formset_rows.js is blank, which can still change the message.
    $form.on('formset:row-added', recalc);

    recalc();
})(jQuery);
