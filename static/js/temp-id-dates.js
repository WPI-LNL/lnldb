// The temp ID form (access.forms.TempIDForm). Ticking or unticking an event fills From and To with the dates suggested
// for the ticked events: the earliest start and the latest end, which each tick box carries. A date the person has
// changed themselves is left alone. Without this script the boxes keep what they have, and blank ones are worked out
// on saving. Picking someone else to ask for opens the form again for them, so the events offered are theirs.
document.addEventListener('DOMContentLoaded', function () {
    // The picker (ajax_select) announces a pick through jQuery, which a plain listener never hears.
    if (window.jQuery) {
        window.jQuery('#id_person').on('change', function () {
            if (this.value) window.location.search = '?person=' + encodeURIComponent(this.value);
        });
    }
    const ticks = document.querySelectorAll('input[data-temp-id-starts]');
    const starts = document.getElementById('id_starts');
    const ends = document.getElementById('id_ends');
    if (!ticks.length || !starts || !ends) return;
    let filling = false;

    [starts, ends].forEach(function (box) {
        box.addEventListener('change', function () { if (!filling) box.dataset.typed = 'yes'; });
    });

    // Set through the calendar when lnl.js gave the box one, since it hides the real box (as lnl.js fillDates does).
    function put(box, date) {
        if (box.dataset.typed || box.value === date) return;
        filling = true;
        if (box._flatpickr) {
            box._flatpickr.setDate(date, true);
        } else {
            box.value = date;
            box.dispatchEvent(new Event('change', {bubbles: true}));
        }
        filling = false;
    }

    function fill() {
        const ticked = Array.from(ticks).filter(function (tick) { return tick.checked; });
        if (!ticked.length) return;
        // ISO dates sort as text.
        put(starts, ticked.map(function (tick) { return tick.dataset.tempIdStarts; }).sort()[0]);
        put(ends, ticked.map(function (tick) { return tick.dataset.tempIdEnds; }).sort().pop());
    }

    ticks.forEach(function (tick) { tick.addEventListener('change', fill); });
});
