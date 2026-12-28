/* A meeting's page keeps its agenda and minutes current while it is open, so someone following along sees what the
   Secretary types on Edit meeting, which saves itself as it is typed (minutes_autosave.js). As the pull list does
   (pull-list.js): every few seconds while the page is on screen, at once when someone comes back to it, and never while
   it is hidden. It fetches meetings.views.notes and swaps in each box that changed, saying when under the minutes. While
   the site can't be reached, that line says what is shown may be out of date. */
(function () {
    'use strict';
    var EVERY = 10000;

    document.addEventListener('DOMContentLoaded', function () {
        var tabs = document.querySelector('[data-meeting-notes]');
        if (!tabs) { return; }
        var url = tabs.getAttribute('data-meeting-notes');
        var said = document.querySelector('[data-meeting-notes-said]');
        var timer = null, asking = false;

        function say(words, warning) {
            if (!said) { return; }
            said.textContent = words;
            said.classList.toggle('text-danger', !!warning);
        }
        function at(when) {
            return new Date(when).toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
        }
        function even(html) { return html.replace(/\s+/g, ' ').trim(); }

        function refresh() {
            if (asking || document.visibilityState !== 'visible') { return; }
            asking = true;
            fetch(url, {credentials: 'same-origin', headers: {'Accept': 'application/json'}}).then(function (answer) {
                if (!answer.ok || answer.redirected) { throw new Error(); }
                return answer.json();
            }).then(function (notes) {
                var changed = false;
                Object.keys(notes).forEach(function (name) {
                    var box = document.querySelector('[data-meeting-note="' + name + '"]');
                    if (box && even(box.innerHTML) !== even(notes[name])) {
                        box.innerHTML = notes[name];
                        changed = true;
                    }
                });
                if (changed) { say('Updated at ' + at(Date.now()) + '.'); }
                else if (said && said.classList.contains('text-danger')) { say(''); }
            }).catch(function () {
                say(navigator.onLine === false ? "You're offline. The minutes may be out of date."
                    : "Can't reach the site. The minutes may be out of date.", true);
            }).then(function () { asking = false; });
        }

        function start() { if (timer === null) { timer = window.setInterval(refresh, EVERY); } }
        function stop() { if (timer !== null) { window.clearInterval(timer); timer = null; } }

        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'visible') { refresh(); start(); } else { stop(); }
        });
        window.addEventListener('pageshow', function (event) { if (event.persisted) { refresh(); } });
        window.addEventListener('online', refresh);
        start();
    });
})();
