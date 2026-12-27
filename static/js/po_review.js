/* The purchase order review page: ticking a line in or out, and what the button
   says it will do. A suggestion chip is applied by routing.js. */
(function ($) {
    'use strict';

    var $form = $('#fin-po-review');
    if (!$form.length) { return; }

    var $label = $('#fin-po-label');
    var $apply = $('#fin-po-apply');

    /* Integer cents, as in encumbrance.js: 0.1 + 0.2 must add up. */
    function cents(value) {
        var n = parseFloat(value);
        return isNaN(n) ? 0 : Math.abs(Math.round(n * 100));
    }

    function dollars(sum) {
        return sum ? '$' + (sum / 100).toLocaleString(undefined, {
            minimumFractionDigits: 2, maximumFractionDigits: 2
        }) : '$0';
    }

    /* The same words as purchase_orders.apply_label. With nothing ticked the
       button still saves the report, whose invoice numbers are what match the
       charges in the queue. */
    function label(sum, changes) {
        var changed = changes + ' change' + (changes === 1 ? '' : 's');
        if (!sum && !changes) { return 'Save the purchase orders'; }
        if (sum && changes) { return 'Encumber ' + dollars(sum) + ' and apply ' + changed; }
        if (changes) { return 'Apply ' + changed; }
        return 'Encumber ' + dollars(sum);
    }

    function recalc() {
        var sum = 0;
        var changes = 0;
        $form.find('.fin-po-group').each(function () {
            var $group = $(this);
            if (!$group.find('.fin-po-check').is(':checked')) { return; }
            if ($group.is('[data-change]')) { changes += 1; return; }
            $group.find('.fin-line-amount').each(function () { sum += cents($(this).val()); });
        });
        $label.text(label(sum, changes));
        $apply.prop('disabled', false);
    }

    $form.on('change', '.fin-po-check', function () {
        $(this).closest('.fin-po-group').toggleClass('is-off', !this.checked);
        recalc();
    });
    $form.on('input change', '.fin-line-amount', recalc);

    /* Enter in a box, or on a tick, does nothing: it would press the form's
       first button, and apply the page before it is checked. */
    $form.on('keydown', 'input', function (event) {
        if (event.key === 'Enter') { event.preventDefault(); }
    });

    /* One click applies once: a second, while the page is still working out
       the first, would encumber every line again (the server skips lines
       encumbered since, but needn't be asked). The button has no name, so
       disabling it changes nothing that is posted. */
    $form.on('submit', function () {
        $apply.prop('disabled', true).addClass('fin-busy');
    });
    /* Back to the page from the browser's cache: usable again. */
    $(window).on('pageshow', function () {
        $apply.removeClass('fin-busy');
        recalc();
    });

    recalc();
})(jQuery);
