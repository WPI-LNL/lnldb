// The New and Edit event page (site_tmpl/event_form.html), all optional: without it the form still works. (The list of
// sections at the left is every form in parts', in lnl.js.)
// - Billing's folded line says what the event will be billed with, from the boxes under it, and keeps up as they change.
// - Moving the start date moves the end date with it, keeping the days between them, as the meeting form does. Changing
//   the end sets how many days that is.
// - On a new event, choosing a program fills in its usual payer and LNL contact, as saving would for empty ones. A
//   payer or contact someone chose themselves is left alone.
document.addEventListener('DOMContentLoaded', function () {
    'use strict';
    const form = document.querySelector('.lnl-event-form');
    if (!form) return;

    // ---- Billing's line ----
    const summary = document.getElementById('billing-summary');
    function chosen(name) {
        return Array.from(form.querySelectorAll('input[name="' + name + '"]:checked')).map(function (box) {
            return box.closest('.form-check').querySelector('label').textContent.trim();
        });
    }
    function ticked(id) {
        const box = document.getElementById(id);
        return Boolean(box && box.checked && !box.disabled);
    }
    function payerName() {
        const hidden = document.getElementById('id_billing_org');
        if (!hidden) return null;
        if (!hidden.value) return '';
        const deck = document.getElementById('id_billing_org_on_deck');
        if (!deck) return 'a payer';
        const copy = deck.cloneNode(true);
        copy.querySelectorAll('.ui-icon, .lnl-picker-remove, [id^="kill_"]').forEach(function (mark) { mark.remove(); });
        return copy.textContent.replace(/\s+/g, ' ').replace(/^X\s*/, '').trim() || 'a payer';
    }
    function describe() {
        if (ticked('id_lnl_own')) return "LNL's own event, so nobody is billed";
        const parts = [];
        const list = document.getElementById('id_pricelist');
        if (list) {
            const option = list.options[list.selectedIndex];
            parts.push(option && option.value ? option.textContent.trim() + ' price list' : 'No price list');
        }
        const payer = payerName();
        // Left empty, a new event takes its program's or kind's payer when it is saved; a saved one has none.
        const noPayer = form.hasAttribute('data-new') ? 'Payer from its program or kind' : 'No payer';
        if (payer !== null) parts.push(payer ? 'Payer: ' + payer : noPayer);
        const extras = chosen('applied_fees').concat(chosen('applied_discounts'));
        if (document.getElementById('div_id_applied_fees') || document.getElementById('div_id_applied_discounts')) {
            parts.push(extras.length ? extras.join(', ') : 'No fees or discounts');
        }
        if (ticked('id_is_sga_funded')) parts.push('SGA-funded');
        if (ticked('id_billed_in_bulk')) parts.push('Billed in bulk');
        return parts.join(' · ');
    }
    if (summary) {
        const write = function () { summary.textContent = describe() || summary.textContent; };
        const billing = document.getElementById('billing');
        billing.addEventListener('change', write);
        const deck = document.getElementById('id_billing_org_on_deck');
        if (deck) new MutationObserver(write).observe(deck, {childList: true, subtree: true});
        // Choosing a kind can tick or untick LNL's own event without a change on the box itself.
        form.addEventListener('change', function (event) { if (event.target.id === 'id_kind') write(); });
        write();
    }

    // ---- A new event's payer and LNL contact follow its program ----
    const program = document.getElementById('id_program');
    const programs = document.getElementById('event-programs');
    if (program && programs && window.jQuery) {
        const usual = JSON.parse(programs.textContent);
        const names = ['billing_org', 'lnl_contact'];
        const put = {};  // what the program last put in each box
        const of = function (name) { return (usual[program.value] || {})[name]; };
        names.forEach(function (name) {
            const box = document.getElementById('id_' + name);
            if (box && of(name) && String(of(name)[0]) === box.value) put[name] = box.value;  // the page opened with it
        });
        program.addEventListener('change', function () {
            names.forEach(function (name) {
                const box = document.getElementById('id_' + name);
                if (!box || box.disabled || (box.value && box.value !== put[name])) return;
                const now = of(name);
                if (now) {
                    window.jQuery(box).trigger('didAddPopup', now);  // the picker's own way in (ajax_select)
                } else if (box.value) {
                    box.value = '';
                    document.getElementById('id_' + name + '_on_deck').replaceChildren();
                }
                put[name] = box.value;
            });
        });
    }

    // ---- The end date follows the start date ----
    const startDate = document.getElementById('id_datetime_start_0');
    const endDate = document.getElementById('id_datetime_end_0');
    if (startDate && endDate) {
        const day = 24 * 60 * 60 * 1000;
        const asDay = function (value) { return value ? Date.parse(value + 'T12:00:00') : NaN; };
        const gap = function () { return Math.round((asDay(endDate.value) - asDay(startDate.value)) / day); };
        let length = gap() >= 0 ? gap() : 0;
        endDate.addEventListener('change', function () { if (gap() >= 0) length = gap(); });
        startDate.addEventListener('change', function () {
            const start = asDay(startDate.value);
            if (isNaN(start)) return;
            endDate.value = new Date(start + length * day).toISOString().slice(0, 10);
            endDate.dispatchEvent(new Event('change'));  // the date picker shows the new day (lnl.js)
        });
    }
});
