/* Keeps what is typed into a crew chief report (the form's data-autosave), and says so in .lnl-report-status.
   "server": a draft not yet handed in. What is typed goes to the server three seconds after the last key, and only its
   author can see it until it is sent.
   "local": a report already handed in, or one in someone else's name. Saving it changes what officers read, so it isn't
   saved as it is typed. Instead a copy stays in this browser, and the next visit offers to put it back. Typing doesn't
   write over a copy that is still on offer. Nor does saving throw this visit's away, since the save may not arrive: it
   goes once the page opens with the same words, and until then the offer says it was sent.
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
        var older = [], mine = null;  // copies from earlier visits, waiting for an answer, and this visit's own
        try { older = [].concat(JSON.parse(window.localStorage.getItem(key) || '[]')); } catch (err) { /* none to be had */ }

        function editor() {
            var drawn = form.querySelector('.CodeMirror');
            return drawn && drawn.CodeMirror;
        }
        function text() {
            return editor() ? editor().getValue() : box.value;
        }
        function at(when) {
            return new Date(when).toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
        }
        // With the day too, unless it is today: a copy can be offered back days later
        function moment(when) {
            var day = new Date(when);
            return (day.toDateString() === new Date().toDateString() ? 'at '
                : 'on ' + day.toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'}) + ' at ') + at(when);
        }
        function say(words) {
            if (said) { said.textContent = words; }
        }
        // Back from a save that was refused (data-typed), what is in the box isn't saved anywhere
        var opened = box.value, saved = form.hasAttribute('data-typed') ? null : opened;

        function saveToServer() {
            var now = text();
            if (leaving || now === saved) { return; }
            var data = new FormData();
            data.append('csrfmiddlewaretoken', form.querySelector('[name="csrfmiddlewaretoken"]').value);
            data.append('autosave', '1');
            data.append('report', now);
            fetch(window.location.href, {
                method: 'POST', body: data, credentials: 'same-origin',
                // A line that has gone quiet counts as failed, so the page says the draft isn't saved
                signal: window.AbortSignal && AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined
            }).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                saved = now;
                say('Draft saved at ' + at(Date.now()) + '. Only you can see it until you send it.');
            }).catch(function () {
                say("Your draft couldn't be saved. Copy what you've written before you leave this page.");
            });
        }

        // Whether the copies are kept: not in private browsing, or when there is no room.
        function store() {
            var copies = older.concat(mine || []);
            try {
                if (copies.length) { window.localStorage.setItem(key, JSON.stringify(copies)); }
                else { window.localStorage.removeItem(key); }
                return true;
            } catch (err) { return false; }
        }

        function keepHere() {
            var now = text();
            mine = now === saved ? null : {text: now, at: Date.now()};
            if (store() && !older.length) {  // an offer stays on screen until it is answered
                say(mine ? 'Not saved yet. A copy is kept in this browser until you save.' : usual);
            }
        }

        // The server keeps a text with its ends trimmed and its line ends its own way
        function even(words) { return words.replace(/\r\n?/g, '\n').trim(); }

        // Offers the latest copy from an earlier visit, and once that is answered the one before it.
        function offerBack() {
            older = older.filter(function (copy) {
                if (!copy || !copy.text) { return false; }
                if (even(copy.text) !== even(opened)) { return true; }
                if (saved !== null) { return false; }
                if (mine) { return true; }
                mine = copy;  // the save was refused, so the copy sent with it is this visit's, still unsaved
                return false;
            });
            store();
            var kept = older[older.length - 1];
            if (!kept || !said) { return; }
            said.textContent = kept.sent ? 'What you sent ' + moment(kept.at) + " is still kept here, in case it wasn't saved. "
                : 'You made changes ' + moment(kept.at) + ' that were never saved. ';
            [['Put them back', function () {
                older.pop();
                if (text() !== saved) { older.push({text: text(), at: Date.now()}); }  // what it replaces is offered in turn
                if (editor()) { editor().setValue(kept.text); } else { box.value = kept.text; }
                keepHere();
                if (older.length) { offerBack(); } else { say('Put back. Save to keep them.'); }
            }], ['Throw them away', function () {
                older.pop();
                store();
                say(usual);
                offerBack();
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
            leaving = false;  // still typing: the send was stopped, or they came back to the page
            window.clearTimeout(timer);
            timer = window.setTimeout(save, mode() === 'server' ? 3000 : 1000);
        }

        // The name is picked with ajax_select, which tells jQuery, not the page, when it changes
        function showWhose() {
            if (!drafting) { return; }
            if (draftButton) { draftButton.hidden = !own(); }
            if (submit) { submit.textContent = own() ? 'Send report' : 'Add report'; }
            usual = own() ? draftWords : localWords;
            say(usual);
            // Not on opening: put back while the page is still your own, it would be saved as your own draft.
            if (mode() === 'local') { offerBack(); }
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
            if (mode() === 'server') { return; }
            older = older.filter(function (copy) { return !copy.sent; });  // one sent copy is enough
            mine = text() ? {text: text(), at: Date.now(), sent: true} : null;
            store();
        });
        window.addEventListener('beforeunload', function (event) {
            if (!leaving && text() !== saved) { event.preventDefault(); }
        });
        if (mode() === 'local') { offerBack(); }
    });
})();
