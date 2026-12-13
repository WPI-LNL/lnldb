/* The split page: what is left of the line to place, worked out as amounts are typed, rows added or rows removed. Below
   zero is written in parentheses, as every figure on the site is. */
(function () {
    'use strict';

    var form = document.getElementById('analytics-split');
    var left = document.getElementById('analytics-split-left');
    if (!form || !left) { return; }
    var total = Number(form.getAttribute('data-total')) || 0;

    function money(value) {
        var cents = Math.round(value * 100);
        if (!cents) { return '$0'; }
        var body = '$' + (Math.abs(cents) / 100).toLocaleString(undefined, {
            minimumFractionDigits: 2, maximumFractionDigits: 2
        });
        return cents < 0 ? '(' + body + ')' : body;
    }

    function update() {
        var placed = 0;
        form.querySelectorAll('input[data-split-amount]').forEach(function (input) {
            var row = input.closest('tr');
            var flag = row ? row.querySelector('.lnl-row-flag input[type="checkbox"]') : null;
            if (flag && flag.checked) { return; }
            placed += Number(input.value) || 0;
        });
        left.textContent = money(total - placed);
    }

    form.addEventListener('input', update);
    form.addEventListener('change', update);
    document.addEventListener('formset:row-added', update);
    update();
}());
