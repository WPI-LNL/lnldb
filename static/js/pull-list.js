/* An event's pull list (partials/_pull_list.html).

   Tapping a line ticks it off, or back on, without reloading the page. The tick shows at once and is saved behind it;
   if the save fails it goes back and says so. Without this script each line is a form that reloads the page. On a
   rental of LNL's gear (data-pull-back on its place) the tick means the line went out, and each line has a second
   button, Back, ticked when it returns; each form says which box it ticks in data-field.

   The page also keeps itself current, so a phone left open shows what others have ticked and added: it fetches the
   lines again (events.views.files.pull_list_now) every few seconds while the page is on screen, and at once when
   someone comes back to it. It skips a fetch while one of its own ticks is being saved, so it never shows a tick
   going back and forth. */
(function () {
    'use strict';
    var EVERY = 10000;

    document.addEventListener('DOMContentLoaded', function () {
        var list = document.querySelector('[data-pull-list]');
        if (!list) { return; }
        var said = document.querySelector('[data-pull-said]');
        var saving = 0, ticked = 0, timer = null;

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
            saving += 1;
            ticked += 1;
            fetch(form.action, {method: 'POST', body: body, credentials: 'same-origin',
                                headers: {'Accept': 'application/json'}}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                said.classList.add('visually-hidden');
                said.textContent = SAID[field][pulled ? 0 : 1];
            }).catch(function () {
                show(form, !pulled);
                said.classList.remove('visually-hidden');
                said.textContent = "That wasn't saved. Reload the page and try again.";
            }).finally(function () { saving -= 1; });
        });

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
            }).catch(function () { /* Offline for a moment: the next one will try again. */ });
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
        start();
    });
})();
