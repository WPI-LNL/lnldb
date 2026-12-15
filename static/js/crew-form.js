// The Edit crew page (formset_crispy_positions.html). Each row's Role box is free text with suggestions from the admin
// (CrewRole): the shared list of suggestions is rebuilt for the row being typed in, so it offers that row's department's
// roles, and those for every department, and not the others. The Lead box is only for a crew chief, so it is greyed out
// and cleared on an assigned crew row. Works on rows added after the page loads, since it listens on the whole page.
document.addEventListener('DOMContentLoaded', function () {
    const data = document.getElementById('crew-role-suggestions');
    const list = document.getElementById('crew-roles');
    const suggestions = data ? JSON.parse(data.textContent) : [];

    function rowOf(element) {
        return element.closest('tr');
    }

    function departmentOf(row) {
        const box = row && row.querySelector('[data-crew-department]');
        return box && box.value ? Number(box.value) : null;
    }

    function offerFor(row) {
        if (!list) return;
        const department = departmentOf(row);
        list.replaceChildren(...suggestions
            .filter(function (role) { return role.department === null || department === null || role.department === department; })
            .map(function (role) {
                const option = document.createElement('option');
                option.value = role.name;
                return option;
            }));
    }

    function settleLead(row) {
        if (!row) return;
        const tier = row.querySelector('select[name$="-tier"]');
        const lead = row.querySelector('input[type="checkbox"][name$="-lead"]');
        if (!tier || !lead) return;
        const chief = tier.value === 'chief';
        lead.disabled = !chief;
        if (!chief) lead.checked = false;
    }

    document.addEventListener('focusin', function (event) {
        if (event.target.matches('[data-crew-role]')) offerFor(rowOf(event.target));
    });
    document.addEventListener('change', function (event) {
        if (event.target.matches('[data-crew-department]')) offerFor(rowOf(event.target));
        if (event.target.matches('select[name$="-tier"]')) settleLead(rowOf(event.target));
    });
    document.addEventListener('formset:row-added', function (event) {
        settleLead(event.detail.row);
    });
    document.querySelectorAll('select[name$="-tier"]').forEach(function (tier) { settleLead(rowOf(tier)); });
});
