/* The analytics review page: each line's one button says Accept while its boxes are as the rules left them, and Save
   once one is changed, so the person sees which they are about to do. The server decides the same way by comparing the
   boxes, so without JavaScript the button still does the right thing under the word Accept. */
(function () {
    'use strict';

    document.querySelectorAll('form[data-analytics-line]').forEach(function (form) {
        var button = form.querySelector('[data-analytics-accept]');
        var boxes = document.querySelectorAll('select[form="' + form.id + '"]');
        if (!button || !boxes.length) { return; }
        var start = Array.prototype.map.call(boxes, function (box) { return box.value; });
        boxes.forEach(function (box) {
            box.addEventListener('change', function () {
                var changed = Array.prototype.some.call(boxes, function (b, i) { return b.value !== start[i]; });
                button.textContent = changed ? 'Save' : 'Accept';
                button.classList.toggle('btn-primary', changed);
                button.classList.toggle('btn-outline-secondary', !changed);
            });
        });
    });
}());
