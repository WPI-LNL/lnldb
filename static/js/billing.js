/* The Billing page: "Tick every" on the tabs that close events, and the Create ISD tab's copy buttons. */
(function () {
    'use strict';

    // "Tick every" on the Paid and No bill needed tabs, leaving rows that cannot be closed here alone.
    document.addEventListener('change', function (event) {
        var all = event.target;
        if (!all.classList || !all.classList.contains('fin-close-all')) { return; }
        var boxes = document.querySelectorAll('input[name="close"]');
        for (var i = 0; i < boxes.length; i++) { boxes[i].checked = all.checked; }
    });

    // Copy buttons, so each value goes into Workday exactly as lnldb has it. Without a clipboard the value is still
    // on screen to copy by hand.
    document.addEventListener('click', function (event) {
        var button = event.target.closest ? event.target.closest('.fin-copy') : null;
        if (!button || !navigator.clipboard) { return; }
        navigator.clipboard.writeText(button.getAttribute('data-copy')).then(function () {
            // Never the words on the button now: a second press inside the wait would keep "Copied" for good.
            button.textContent = 'Copied';
            setTimeout(function () { button.textContent = 'Copy'; }, 1200);
        });
    });
})();
