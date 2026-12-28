/* The encumbrance page: the running total of the lines. Adding and removing a
   line is formset_rows.js. */
(function ($) {
    'use strict';

    var $form = $('#fin-encumbrance-form');
    if (!$form.length) { return; }

    var $total = $('#fin-encumbrance-total');

    /* Amounts are typed unsigned and the server makes them money going out. */
    var cents = window.lnlCents;

    function recalc() {
        var sum = 0;
        $form.find('.fin-line-amount').each(function () {
            var $del = $(this).closest('tr').find('input[name$="-DELETE"]');
            if ($del.length && $del.is(':checked')) { return; }
            sum += cents($(this).val());
        });
        $total.text(window.lnlMoney(sum, {cents: true}));
    }

    $form.on('input change', '.fin-line-amount, input[name$="-DELETE"]', recalc);

    recalc();
})(jQuery);
