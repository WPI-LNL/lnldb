/* An event's pull list (partials/_pull_list.html).

   Tapping a line ticks it off, or back on, without reloading the page. The tick shows at once and is saved behind it;
   if the save fails it goes back and says so. Without this script each line is a form that reloads the page. On a
   rental of LNL's gear (data-pull-back on its place) the tick means the line went out, and each line has a second
   button, Back, ticked when it returns; each form says which box it ticks in data-field.

   Adding a line saves it the same way, keeping the cursor in the box (see the adder below).

   The page also keeps itself current, so a phone left open shows what others have ticked and added: it fetches the
   lines again (events.views.files.pull_list_now) every few seconds while the page is on screen, and at once when
   someone comes back to it. It skips a fetch while one of its own ticks is being saved, so it never shows a tick
   going back and forth.

   Nothing is ever shown as saved when it isn't: a line whose tick is still on its way is marked "Not saved yet"
   (is-saving), a save that fails or takes over 15 seconds puts the tick back, and while the phone is offline, or the
   list can't be fetched, a warning above it says the list may be out of date. */
(function () {
    'use strict';
    var EVERY = 10000;

    document.addEventListener('DOMContentLoaded', function () {
        var list = document.querySelector('[data-pull-list]');
        if (!list) { return; }
        var said = document.querySelector('[data-pull-said]');
        var saving = 0, ticked = 0, timer = null, warned = '';
        var WAIT = 15000;

        // A warning stays on screen until things work again; a passing note is only read out.
        function warn(words) {
            warned = words;
            said.className = words ? 'alert alert-warning' : 'visually-hidden';
            said.textContent = words;
        }
        function offlineWords() {
            return navigator.onLine === false ? "You're offline. Ticks won't save, and this list may be out of date." : '';
        }

        function show(form, ticked) {
            var field = form.dataset.field || 'pulled';
            var item = form.closest('.lnl-pull-item'), button = form.querySelector('button'), icon = form.querySelector('.bi');
            item.classList.toggle('is-' + field, ticked);
            button.setAttribute('aria-pressed', ticked ? 'true' : 'false');
            icon.className = 'bi bi-' + (ticked ? 'check-square-fill' : 'square');
            form.elements[field].value = ticked ? '0' : '1';
            var place = form.closest('.lnl-pull-place');
            var all = place.querySelectorAll('.lnl-pull-item').length;
            var out = place.querySelectorAll('.lnl-pull-item.is-pulled').length;
            place.querySelector('[data-pull-tally]').textContent = place.hasAttribute('data-pull-back') ?
                out + ' of ' + all + ' out, ' + place.querySelectorAll('.lnl-pull-item.is-returned').length + ' back' :
                out + ' of ' + all + ' pulled';
        }

        var SAID = {pulled: ['Ticked off.', 'Not pulled.'], returned: ['Back in.', 'Not back.']};

        list.addEventListener('submit', function (event) {
            var form = event.target.closest('.lnl-pull-form');
            if (!form) { return; }
            event.preventDefault();
            var field = form.dataset.field || 'pulled';
            var pulled = form.elements[field].value === '1', body = new FormData(form);  // read before show() flips it
            show(form, pulled);
            var item = form.closest('.lnl-pull-item');
            item.classList.add('is-saving');
            saving += 1;
            ticked += 1;
            var stop = new AbortController(), late = window.setTimeout(function () { stop.abort(); }, WAIT);
            fetch(form.action, {method: 'POST', body: body, credentials: 'same-origin', signal: stop.signal,
                                headers: {'Accept': 'application/json'}}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                warn(offlineWords());
                if (!warned) { said.textContent = SAID[field][pulled ? 0 : 1]; }
            }).catch(function () {
                show(form, !pulled);
                warn(offlineWords() || "That wasn't saved. Check your connection and tap it again.");
            }).finally(function () {
                window.clearTimeout(late);
                item.classList.remove('is-saving');
                saving -= 1;
            });
        });

        // Adding a line saves it without a reload, then fetches the list again, so the cursor stays in the box for the
        // next one and Pull from keeps its choice. Without this script the form reloads the page.
        var adder = document.querySelector('.lnl-pull-add');
        if (adder) {
            // Enter adds without the form being sent the browser's way, which a phone answers by hiding its keyboard,
            // and a script can't bring it back without a tap.
            adder.querySelectorAll('input:not([type="hidden"])').forEach(function (box) {
                box.setAttribute('enterkeyhint', 'enter');
                box.addEventListener('keydown', function (event) {
                    if (event.key !== 'Enter' || event.isComposing) { return; }
                    event.preventDefault();
                    adder.querySelector('button[type="submit"]').click();  // checks the boxes, and does nothing while disabled
                });
            });
            adder.addEventListener('submit', function (event) {
                event.preventDefault();
                var what = adder.querySelector('input[name$="item"]'), many = adder.querySelector('input[name$="quantity"]');
                var button = adder.querySelector('button[type="submit"]');
                button.disabled = true;
                fetch(adder.action, {method: 'POST', body: new FormData(adder), credentials: 'same-origin',
                                     headers: {'Accept': 'application/json'}}).then(function (answer) {
                    if (answer.status === 400) { throw new Error('Say what to bring, and how many.'); }
                    if (!answer.ok || answer.redirected) { throw new Error(); }
                    warn(offlineWords());
                    if (!warned) { said.textContent = 'Added ' + what.value + '.'; }
                    what.value = '';
                    if (many) { many.value = many.defaultValue; }
                    refresh();
                }).catch(function (problem) {
                    warn(problem.message || offlineWords() || "That wasn't added. Check your connection and try again.");
                }).finally(function () {
                    button.disabled = false;
                    what.focus();
                });
            });
        }

        function onScreen() {
            return document.visibilityState === 'visible' && list.offsetParent !== null;
        }

        // What the lines say, leaving out the forms' security tokens, which are written differently every time.
        function lines(box) {
            return box.innerHTML.replace(/name="csrfmiddlewaretoken" value="[^"]*"/g, '').replace(/\s+/g, ' ').trim();
        }

        function refresh() {
            if (saving || !onScreen()) { return; }
            var asked = ticked;
            fetch(list.dataset.pullList, {credentials: 'same-origin'}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                return answer.text();
            }).then(function (html) {
                if (warned) { warn(''); }
                // A tick made while this was on its way is newer than what came back: wait for the next one.
                if (saving || asked !== ticked) { return; }
                var fresh = document.createElement('div');
                fresh.innerHTML = html;
                if (lines(fresh) !== lines(list)) {
                    var focused = document.activeElement && list.contains(document.activeElement) ?
                        document.activeElement.closest('form') : null;
                    var action = focused && focused.getAttribute('action');
                    list.innerHTML = fresh.innerHTML;
                    if (action) {
                        var again = list.querySelector('form[action="' + action + '"] button');
                        if (again) { again.focus(); }
                    }
                }
            }).catch(function () {
                // The next one tries again; until then, say what is shown may be old.
                warn(offlineWords() || "Can't reach the site. This list may be out of date, and ticks may not save.");
            });
        }

        function start() {
            if (timer === null) { timer = window.setInterval(refresh, EVERY); }
        }
        function stop() {
            if (timer !== null) { window.clearInterval(timer); timer = null; }
        }

        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'visible') { refresh(); start(); } else { stop(); }
        });
        window.addEventListener('focus', refresh);
        window.addEventListener('pageshow', function (event) { if (event.persisted) { refresh(); } });
        document.addEventListener('shown.bs.tab', refresh);
        window.addEventListener('offline', function () { warn(offlineWords()); });
        window.addEventListener('online', function () { warn(''); refresh(); });
        start();
    });
})();
