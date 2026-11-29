/* The purchase order review page: ticking a line in or out, the total on the
   button, and applying a suggestion chip. */
(function ($) {
    'use strict';

    var $form = $('#fin-po-review');
    if (!$form.length) { return; }

    var $total = $('#fin-po-total');
    var $apply = $('#fin-po-apply');

    /* Integer cents, as in encumbrance.js: 0.1 + 0.2 must add up. */
    function cents(value) {
        var n = parseFloat(value);
        return isNaN(n) ? 0 : Math.abs(Math.round(n * 100));
    }

    function recalc() {
        var sum = 0;
        $form.find('.fin-po-group').each(function () {
            var $group = $(this);
            if (!$group.find('.fin-po-check').is(':checked')) { return; }
            $group.find('.fin-line-amount').each(function () { sum += cents($(this).val()); });
        });
        $total.text(sum ? '$' + (sum / 100).toLocaleString(undefined, {
            minimumFractionDigits: 2, maximumFractionDigits: 2
        }) : '$0');
        $apply.prop('disabled', !sum);
    }

    $form.on('change', '.fin-po-check', function () {
        $(this).closest('.fin-po-group').toggleClass('is-off', !this.checked);
        recalc();
    });
    $form.on('input change', '.fin-line-amount', recalc);

    function escapeHtml(text) {
        return $('<div>').text(text).html();
    }

    /* The same as a queue row's chips: fill the box the chip names. */
    $form.on('click', '.fin-suggest', function () {
        var $badge = $(this);
        var targetId = $badge.data('target');
        var value = String($badge.data('value'));
        if (!targetId) { return; }

        var hiddenId = String(targetId).replace(/_text$/, '');
        if (hiddenId !== targetId && $('#' + hiddenId + '_on_deck').length) {
            // The label is injected into the deck as HTML by ajax_select.js.
            $('#' + hiddenId).trigger('didAddPopup',
                                      [value, escapeHtml(String($badge.data('label') || ''))]);
            $badge.addClass('fin-suggest-applied');
            return;
        }
        var $target = $('#' + targetId);
        if (!$target.length) { return; }
        $target.val(value).trigger('change');
        $badge.addClass('fin-suggest-applied');
    });

    recalc();
})(jQuery);
