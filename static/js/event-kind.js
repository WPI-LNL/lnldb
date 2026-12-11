// The event form's Kind box. Sub-types of other kinds are hidden, and on a new event the kind's usual place and times
// are filled in (they come from the admin; see EventKind). Boxes someone has already changed are left alone.
document.addEventListener('DOMContentLoaded', function () {
    const kind = document.getElementById('id_kind');
    const subtype = document.getElementById('id_subtype');
    if (!kind || !subtype) return;

    const data = document.getElementById('kind-defaults');
    const defaults = data ? JSON.parse(data.textContent) : null;
    const filled = {};  // what this script last put in each box

    function showSubtypes() {
        const chosen = kind.options[kind.selectedIndex];
        const name = chosen ? chosen.textContent.trim() : '';
        let any = false;
        subtype.querySelectorAll('optgroup').forEach(function (group) {
            const mine = group.label === name;
            group.hidden = group.disabled = !mine;
            any = any || mine;
            if (!mine && group.querySelector('option:checked')) subtype.value = '';
        });
        const row = document.getElementById('div_id_subtype');
        if (row) row.hidden = !any;
    }

    function fill(id, value) {
        const box = document.getElementById(id);
        if (!box || !value) return;
        const untouched = !box.value || box.value === filled[id] || box.value === box.defaultValue;
        if (untouched || (box.tagName === 'SELECT' && filled[id] === undefined && !box.dataset.touched)) {
            box.value = value;
            filled[id] = box.value;
        }
    }

    function fillDefaults() {
        const mine = defaults && defaults[kind.value];
        if (!mine) return;
        fill('id_location', mine.location && String(mine.location));
        fill('id_datetime_start_1', mine.start);
        fill('id_datetime_end_1', mine.end);
        const own = document.getElementById('id_lnl_own');
        if (own && !own.dataset.touched) own.checked = mine.lnl_own;
    }

    const place = document.getElementById('id_location');
    if (place) place.addEventListener('change', function () { place.dataset.touched = '1'; });
    const ownBox = document.getElementById('id_lnl_own');
    if (ownBox) ownBox.addEventListener('change', function () { ownBox.dataset.touched = '1'; });
    kind.addEventListener('change', function () {
        showSubtypes();
        fillDefaults();
    });
    showSubtypes();
});
