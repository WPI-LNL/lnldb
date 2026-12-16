/* Keeps what is typed into a crew chief report (the form's data-autosave), and says so in .lnl-report-status.
   "server": a draft not yet handed in. What is typed goes to the server three seconds after the last key, and only its
   author can see it until it is submitted.
   "local": a report already handed in, or one in someone else's name. Saving it changes what officers read, so it isn't
   saved as it is typed. Instead a copy stays in this browser until the form is saved, and if the page is closed first,
   the next visit offers to put it back.
   An officer's page also asks whose report it is (crew_chief). A draft is only ever your own, so naming someone else
   turns a "server" page into a "local" one, without Save draft, until the name is yours again. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        var form = document.querySelector('form[data-autosave]');
        if (!form) { return; }
        var drafting = form.getAttribute('data-autosave') === 'server';
        var said = form.querySelector('.lnl-report-status');
        var usual = said ? said.textContent : '';  // what the line says when there is nothing to report
        var draftWords = usual, localWords = form.getAttribute('data-local-copy') || '';
        var me = form.getAttribute('data-me');
        var whose = form.querySelector('input[type="hidden"][name="crew_chief"]');
        var submit = form.querySelector('[data-report-submit]'), draftButton = form.querySelector('[data-report-draft]');
        function own() { return !whose || !whose.value || whose.value === me; }
        function mode() { return drafting && own() ? 'server' : 'local'; }
        var box = form.querySelector('textarea[name="report"]');
        var key = 'lnldb-report:' + window.location.pathname;
        var timer = null, leaving = false;

        function editor() {
            var drawn = form.querySelector('.CodeMirror');
            return drawn && drawn.CodeMirror;
        }
        function text() {
            return editor() ? editor().getValue() : box.value;
        }
        function at(when) {
            return new Date(when).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
        }
        function say(words) {
            if (said) { said.textContent = words; }
        }
        var saved = box.value;

        function saveToServer() {
            var now = text();
            if (leaving || now === saved) { return; }
            var data = new FormData();
            data.append('csrfmiddlewaretoken', form.querySelector('[name="csrfmiddlewaretoken"]').value);
            data.append('autosave', '1');
            data.append('report', now);
            fetch(window.location.href, {method: 'POST', body: data, credentials: 'same-origin'}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                saved = now;
                say('Draft saved at ' + at(Date.now()) + '. Only you can see it until you submit it.');
            }).catch(function () {
                say("Your draft couldn't be saved. Copy what you've written before you leave this page.");
            });
        }

        function keepHere() {
            var now = text();
            try {
                if (now === saved) {
                    window.localStorage.removeItem(key);
                    say(usual);
                } else {
                    window.localStorage.setItem(key, JSON.stringify({text: now, at: Date.now()}));
                    say('Not saved yet. A copy is kept in this browser until you save.');
                }
            } catch (err) { /* private browsing or full: nothing to keep it in */ }
        }

        function offerBack() {
            var kept;
            try { kept = JSON.parse(window.localStorage.getItem(key) || 'null'); } catch (err) { kept = null; }
            if (!kept || !kept.text || kept.text === saved || !said) { return; }
            said.textContent = 'You have changes from ' + at(kept.at) + ' that were never saved. ';
            [['Put them back', function () {
                if (editor()) { editor().setValue(kept.text); } else { box.value = kept.text; }
                say('Put back. Save to keep them.');
            }], ['Throw them away', function () {
                window.localStorage.removeItem(key);
                say(usual);
            }]].forEach(function (choice, i) {
                var button = document.createElement('button');
                button.type = 'button';
                button.className = 'btn btn-link p-0 align-baseline' + (i ? ' ms-2' : '');
                button.textContent = choice[0];
                button.addEventListener('click', choice[1]);
                said.appendChild(button);
            });
        }

        function save() { return mode() === 'server' ? saveToServer() : keepHere(); }
        function changed() {
            window.clearTimeout(timer);
            timer = window.setTimeout(save, mode() === 'server' ? 3000 : 1000);
        }

        // The name is picked with ajax_select, which tells jQuery, not the page, when it changes
        function showWhose() {
            if (!drafting) { return; }
            if (draftButton) { draftButton.hidden = !own(); }
            if (submit) { submit.textContent = own() ? 'Submit report' : 'Save'; }
            usual = own() ? draftWords : localWords;
            say(usual);
            changed();
        }
        if (whose && window.jQuery) {
            window.jQuery(whose).on('change', showWhose);
            window.jQuery('#' + whose.id + '_on_deck').on('killed', showWhose);
        }

        // The editor is drawn by a script of its own, which may run after this one.
        window.setTimeout(function () {
            if (editor()) { editor().on('change', changed); }
        }, 500);
        form.addEventListener('input', changed);
        form.addEventListener('submit', function () {
            leaving = true;
            window.clearTimeout(timer);
            try { window.localStorage.removeItem(key); } catch (err) { /* nothing kept */ }
        });
        window.addEventListener('beforeunload', function (event) {
            if (!leaving && text() !== saved) { event.preventDefault(); }
        });
        if (mode() === 'local') { offerBack(); }
    });
})();
