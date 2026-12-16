/* Drag an event's services into order on the services page (event_services.html). The handle works with a mouse or a
   finger, and with the up and down arrow keys. A service only moves among the others of its category (data-among).
   Each move numbers the hidden order boxes ([data-order]) again, and the order is kept when the page is saved. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        var said = document.getElementById('order-status');

        function peer(row, step) {
            var next = step < 0 ? row.previousElementSibling : row.nextElementSibling;
            return next && next.dataset.among === row.dataset.among ? next : null;
        }
        function renumber(list) {
            list.querySelectorAll('[data-line]').forEach(function (row, at) {
                var box = row.querySelector('input[data-order]');
                if (box) { box.value = at + 1; }
            });
        }
        function swap(row, step) {
            var other = peer(row, step);
            if (!other) { return false; }
            row.parentNode.insertBefore(row, step < 0 ? other : other.nextElementSibling);
            return true;
        }
        function moved(row) {
            renumber(row.parentNode);
            if (said) { said.textContent = row.dataset.name + ' moved. Save to keep the new order.'; }
        }

        document.querySelectorAll('[data-order-lines]').forEach(function (list) {
            list.addEventListener('keydown', function (event) {
                var handle = event.target.closest('.lnl-drag');
                var step = {ArrowUp: -1, ArrowDown: 1}[event.key];
                if (!handle || !step) { return; }
                event.preventDefault();
                var row = handle.closest('[data-line]');
                if (swap(row, step)) { handle.focus(); moved(row); }
            });
            list.addEventListener('pointerdown', function (event) {
                var handle = event.target.closest('.lnl-drag');
                if (!handle) { return; }
                event.preventDefault();
                var row = handle.closest('[data-line]'), shifted = false;
                row.classList.add('lnl-dragging');
                function move(at) {
                    var box = row.getBoundingClientRect(), before = peer(row, -1), after = peer(row, 1);
                    if (before && at.clientY < before.getBoundingClientRect().top + before.offsetHeight / 2) {
                        shifted = swap(row, -1) || shifted;
                    } else if (after && at.clientY > after.getBoundingClientRect().top + after.offsetHeight / 2 && at.clientY > box.bottom) {
                        shifted = swap(row, 1) || shifted;
                    }
                }
                function drop() {
                    document.removeEventListener('pointermove', move);
                    document.removeEventListener('pointerup', drop);
                    document.removeEventListener('pointercancel', drop);
                    row.classList.remove('lnl-dragging');
                    if (shifted) { moved(row); }
                }
                // On the page, not the handle: moving a row in the list would end a hold on its handle.
                document.addEventListener('pointermove', move);
                document.addEventListener('pointerup', drop);
                document.addEventListener('pointercancel', drop);
            });
        });
    });
})();
