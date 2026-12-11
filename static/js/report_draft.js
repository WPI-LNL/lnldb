/* Saves a crew chief report as a draft while it is being written, and says so beside the buttons. Only runs while the
   report is a draft (the form has data-autosave). What is typed goes to the server three seconds after the last key. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        var form = document.querySelector('form[data-autosave]');
        if (!form) { return; }
        var said = document.getElementById('draft-status');
        var box = form.querySelector('textarea[name="report"]');
        var timer = null, leaving = false;

        function editor() {
            var drawn = form.querySelector('.CodeMirror');
            return drawn && drawn.CodeMirror;
        }
        function text() {
            return editor() ? editor().getValue() : box.value;
        }
        var saved = box.value;

        function save() {
            var now = text();
            if (leaving || now === saved) { return; }
            var data = new FormData();
            data.append('csrfmiddlewaretoken', form.querySelector('[name="csrfmiddlewaretoken"]').value);
            data.append('autosave', '1');
            data.append('report', now);
            fetch(window.location.href, {method: 'POST', body: data, credentials: 'same-origin'}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                saved = now;
                said.textContent = 'Draft saved at ' + new Date().toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}) + '.';
            }).catch(function () {
                said.textContent = "Your draft couldn't be saved. Copy what you've written before you leave this page.";
            });
        }
        function changed() {
            window.clearTimeout(timer);
            timer = window.setTimeout(save, 3000);
        }

        // The editor is drawn by a script of its own, which may run after this one.
        window.setTimeout(function () {
            if (editor()) { editor().on('change', changed); }
        }, 500);
        form.addEventListener('input', changed);
        form.addEventListener('submit', function () { leaving = true; window.clearTimeout(timer); });
        window.addEventListener('beforeunload', function (event) {
            if (!leaving && text() !== saved) { event.preventDefault(); }
        });
    });
})();
