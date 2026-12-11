/* Drag an event's services into order. The handle works with a mouse or a finger, and with the up and down arrow keys.
   A row only moves among its own kind: services of one category, or its extras (data-among). The new order is saved as
   soon as the row is let go. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        var table = document.querySelector('[data-order-lines]');
        if (!table) { return; }
        var said = document.getElementById('order-status');

        function peer(row, step) {
            var next = step < 0 ? row.previousElementSibling : row.nextElementSibling;
            return next && next.dataset.among === row.dataset.among ? next : null;
        }
        function swap(row, step) {
            var other = peer(row, step);
            if (!other) { return false; }
            row.parentNode.insertBefore(row, step < 0 ? other : other.nextElementSibling);
            return true;
        }
        function save() {
            var data = new FormData();
            data.append('csrfmiddlewaretoken', table.dataset.token);
            table.querySelectorAll('tr[data-line]').forEach(function (row) { data.append('line', row.dataset.line); });
            fetch(table.dataset.orderLines, {method: 'POST', body: data, credentials: 'same-origin'}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                said.textContent = 'Order saved.';
            }).catch(function () { said.textContent = "The new order couldn't be saved. Reload the page and try again."; });
        }

        table.addEventListener('keydown', function (event) {
            var handle = event.target.closest('.lnl-drag');
            var step = {ArrowUp: -1, ArrowDown: 1}[event.key];
            if (!handle || !step) { return; }
            event.preventDefault();
            if (swap(handle.closest('tr'), step)) { handle.focus(); save(); }
        });
        table.addEventListener('pointerdown', function (event) {
            var handle = event.target.closest('.lnl-drag');
            if (!handle) { return; }
            event.preventDefault();
            var row = handle.closest('tr'), moved = false;
            row.classList.add('lnl-dragging');
            function move(at) {
                var box = row.getBoundingClientRect(), before = peer(row, -1), after = peer(row, 1);
                if (before && at.clientY < before.getBoundingClientRect().top + before.offsetHeight / 2) {
                    moved = swap(row, -1) || moved;
                } else if (after && at.clientY > after.getBoundingClientRect().top + after.offsetHeight / 2 && at.clientY > box.bottom) {
                    moved = swap(row, 1) || moved;
                }
            }
            function drop() {
                document.removeEventListener('pointermove', move);
                document.removeEventListener('pointerup', drop);
                document.removeEventListener('pointercancel', drop);
                row.classList.remove('lnl-dragging');
                if (moved) { save(); }
            }
            // On the page, not the handle: moving a row in the table would end a hold on its handle.
            document.addEventListener('pointermove', move);
            document.addEventListener('pointerup', drop);
            document.addEventListener('pointercancel', drop);
        });
    });
})();
