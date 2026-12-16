// The Edit crew page (formset_crispy_positions.html). The Lead box is only for a crew chief, so it is greyed out and
// cleared on an assigned crew row. Works on rows added after the page loads, since it listens on the whole page.
document.addEventListener('DOMContentLoaded', function () {
    function settleLead(row) {
        if (!row) return;
        const tier = row.querySelector('select[name$="-tier"]');
        const lead = row.querySelector('input[type="checkbox"][name$="-lead"]');
        if (!tier || !lead) return;
        const chief = tier.value === 'chief';
        lead.disabled = !chief;
        if (!chief) lead.checked = false;
    }

    document.addEventListener('change', function (event) {
        if (event.target.matches('select[name$="-tier"]')) settleLead(event.target.closest('tr'));
    });
    document.addEventListener('formset:row-added', function (event) {
        settleLead(event.detail.row);
    });
    document.querySelectorAll('select[name$="-tier"]').forEach(function (tier) { settleLead(tier.closest('tr')); });
});
