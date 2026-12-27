/* Tables of rows to fill in (Django formsets), on every page of the site: the X
   that removes a row, and the button that adds one. An event's services, crew
   and charges, a split's entries, a funding request's lines.

   Removing. Django deletes a row only if its DELETE box is ticked when the form
   is sent, so the box is still in the row, hidden (partials/_row_remove.html),
   and the X drives it. The box's change event is sent too, for the pages that
   keep a running total.

   A saved row stays on screen, struck through, until the form is saved, and its
   X becomes an undo: nothing is gone yet, and losing a saved line to a slip of
   the mouse should cost one click. A row that was never saved has nothing to
   lose, so it goes at once. It is hidden, not taken out of the page, because
   formset rows are numbered. Its boxes are switched off, or the browser would
   hold the form back over a bad value nobody can see.

   Adding. The button (partials/_row_add.html) names the formset, the table body
   the row goes in and the <template> it is made from: the formset's empty form,
   with __prefix__ for its number. The table body then sends formset:row-added,
   with the new row in event.detail.row, for anything a page does to its rows.
   The funding request form adds its own rows (fr_lines.js), because they go
   under a category. */
(function () {
    'use strict';

    var CROSS = '&times;';
    var UNDO = '<span class="bi bi-arrow-clockwise" aria-hidden="true"></span>';

    function flagOf(row) {
        return row.querySelector('.lnl-row-flag input[type="checkbox"]');
    }

    function setFlag(row, removed) {
        var flag = flagOf(row);
        flag.checked = removed;
        flag.dispatchEvent(new Event('change', {bubbles: true}));
    }

    function stage(row, removed) {
        var button = row.querySelector('.lnl-row-drop');
        var text = removed ? 'Keep this line' : 'Remove this line';
        setFlag(row, removed);
        row.classList.toggle('lnl-row-removed', removed);
        button.classList.toggle('text-danger', !removed);
        button.innerHTML = removed ? UNDO : CROSS;
        button.title = text;
        button.setAttribute('aria-label', text);
    }

    function drop(row) {
        var flag = flagOf(row);
        var errors = row.nextElementSibling;
        setFlag(row, true);
        row.querySelectorAll('input:not([type="hidden"]), select, textarea').forEach(function (box) {
            if (box !== flag) { box.disabled = true; }
        });
        row.hidden = true;
        if (errors && errors.classList.contains('lnl-row-errors')) { errors.hidden = true; }
    }

    function remove(row) {
        if (row.hasAttribute('data-saved')) {
            stage(row, !flagOf(row).checked);
        } else {
            drop(row);
        }
    }

    /* A row that goes takes its X with it, and the focus would go back to the top of the page. The next row's X takes it,
       else the one's before, else the button that adds a row. */
    function focusNear(row) {
        var left = Array.prototype.filter.call(row.parentElement.children, function (each) {
            return each === row || (!each.hidden && each.querySelector('.lnl-row-drop'));
        });
        var at = left.indexOf(row), near = left[at + 1] || left[at - 1];
        var next = near ? near.querySelector('.lnl-row-drop')
            : row.parentElement.id && document.querySelector('[data-add-row][data-rows="#' + row.parentElement.id + '"]');
        if (next) { next.focus(); }
    }

    function add(button) {
        var body = document.querySelector(button.getAttribute('data-rows'));
        var empty = document.querySelector(button.getAttribute('data-empty'));
        var total = document.getElementsByName(button.getAttribute('data-add-row') + '-TOTAL_FORMS')[0];
        var index = parseInt(total.value, 10) || 0;
        // Every id and name, so a picker's own <span> and <div> belong to the new row.
        var copy = document.createElement('template');
        copy.innerHTML = empty.innerHTML.replace(/__prefix__/g, index);
        var row = copy.content.querySelector('tr');
        body.appendChild(copy.content);
        total.value = index + 1;
        // ajax_select.js wires each picker up once, on load or on this event.
        window.jQuery(window).trigger('init-autocomplete');
        body.dispatchEvent(new CustomEvent('formset:row-added', {bubbles: true, detail: {row: row}}));
        var first = row.querySelector('input:not([type="hidden"]), select, textarea');
        if (first) { first.focus(); }
    }

    /* Several boxes to tick in a cell fold into one line (lnldb_tags.line_cell), which says what is ticked: "3 of 7",
       or the field's own words for none and for all. */
    function foldSummary(fold) {
        var boxes = fold.querySelectorAll('input[type="checkbox"]');
        var ticked = Array.prototype.filter.call(boxes, function (box) { return box.checked; }).length;
        fold.querySelector('.lnl-choices-sum').textContent = !ticked ? fold.getAttribute('data-none')
            : ticked === boxes.length ? fold.getAttribute('data-all') : ticked + ' of ' + boxes.length;
    }

    document.addEventListener('change', function (event) {
        var fold = event.target.closest && event.target.closest('.lnl-choices');
        if (fold) { foldSummary(fold); }
    });

    document.addEventListener('click', function (event) {
        var button = event.target.closest('.lnl-row-drop, [data-add-row]');
        if (!button) { return; }
        if (button.hasAttribute('data-add-row')) {
            add(button);
        } else {
            var row = button.closest('tr, [data-saved]');  // a table's row, or a saved line drawn as a list item
            remove(row);
            if (row.hidden) { focusNear(row); }
        }
    });

    /* A form sent back with errors keeps its ticked boxes. */
    document.addEventListener('DOMContentLoaded', function () {
        document.querySelectorAll('.lnl-row-flag input[type="checkbox"]:checked').forEach(function (flag) {
            var row = flag.closest('tr, [data-saved]');
            if (row.hasAttribute('data-saved')) { stage(row, true); } else { drop(row); }
        });
    });
})();
