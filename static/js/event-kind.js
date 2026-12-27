// The event form's Kind box, and what follows from it: sub-types of other kinds are hidden, "LNL's own event" is put away
// for a kind that is never billed, and on a new event the kind's usual place and times are filled in and "LNL's own
// event" is ticked or not as the kind usually is (they come from the
// admin; see EventKind). Boxes someone has already changed are left alone. SGA-funded is grayed out while the event is
// LNL's own, when nobody is billed and it changes nothing.
document.addEventListener('DOMContentLoaded', function () {
    const own = document.getElementById('id_lnl_own');
    const sga = document.getElementById('id_is_sga_funded');
    const sgaIsTheirs = sga && !sga.disabled;

    function grayOutSga() {
        if (sgaIsTheirs) sga.disabled = Boolean(own && own.checked);
    }

    if (own) own.addEventListener('change', function () {
        own.dataset.touched = '1';
        grayOutSga();
    });
    grayOutSga();

    const kind = document.getElementById('id_kind');
    const subtype = document.getElementById('id_subtype');
    if (!kind || !subtype) return;

    const kinds = JSON.parse(document.getElementById('event-kinds').textContent);
    const filled = {};  // what this script last put in each box
    // On a form sent back with an error, what a box came with is what someone typed.
    const sentBack = kind.form.hasAttribute('data-sent-back');
    if (own && sentBack && own.checked) own.dataset.touched = '1';

    function showRow(id, shown) {
        const row = document.getElementById(id);
        if (!row) return;
        row.hidden = !shown;
        row.dataset.settled = '';  // until now lnl-theme.css kept the sub-type off the page, so nothing jumps
    }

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
        showRow('div_id_subtype', any);
    }

    // A kind with no usual one takes back what the kind before it put in.
    function fill(id, value) {
        const box = document.getElementById(id);
        value = value || '';
        if (!box || (!value && !filled[id])) return;
        const untouched = !box.value || box.value === filled[id] || (!sentBack && box.value === box.defaultValue);
        if (untouched || (!sentBack && box.tagName === 'SELECT' && filled[id] === undefined && !box.dataset.touched)) {
            box.value = value;
            // A time picker shows it (lnl.js), and may write it its own way. Not the place: its change means someone
            // chose it.
            if (box.tagName === 'INPUT') box.dispatchEvent(new Event('change'));
            filled[id] = box.value;
        }
    }

    function follow(chosen) {
        const mine = kinds[kind.value];
        showSubtypes();
        showRow('div_id_lnl_own', !mine || mine.billable);
        if (chosen && mine && mine.fill) {
            fill('id_location', mine.fill.location && String(mine.fill.location));
            fill('id_datetime_start_1', mine.fill.start);
            fill('id_datetime_end_1', mine.fill.end);
            if (own && !own.dataset.touched) own.checked = mine.fill.lnl_own;
        }
        grayOutSga();
    }

    const place = document.getElementById('id_location');
    if (place) place.addEventListener('change', function () { place.dataset.touched = '1'; });
    kind.addEventListener('change', function () { follow(true); });
    follow(false);
});
