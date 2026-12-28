/* Saves the agenda and minutes boxes of Edit meeting as they are typed, three seconds after the last key
   (meetings.views.autosave), so the Secretary can take minutes here during the meeting rather than in another program.
   Only on Edit: the form says where to send them (data-autosave-url). A line under each box says whether it is saved.
   The server refuses a box someone else changed since the page was opened, and then nothing more is sent for it. What
   the page saved goes into its hidden "opened" box, so it is never taken for someone else's change, in another tab too.
   Leaving the page with a box not saved yet asks first. */
(function () {
    'use strict';
    var NAMES = ['agenda', 'minutes', 'minutes_private'];

    document.addEventListener('DOMContentLoaded', function () {
        var form = document.querySelector('form[data-autosave-url]');
        if (!form) { return; }
        var url = form.getAttribute('data-autosave-url');
        var opened = form.querySelector('input[name="opened"]');
        if (!opened) { return; }
        var boxes = [], leaving = false;

        /* The page's own record of what each box held (data/since_opened.py): once a box is saved here, what it holds
           is this page's, so a later save, here or with Save changes, isn't taken for someone else's change. */
        function remember(name, mark) {
            var marks = JSON.parse(opened.value || '{}');
            marks[name] = mark;
            opened.value = JSON.stringify(marks);
        }

        function at(when) {
            return new Date(when).toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
        }

        function watch(area) {
            var box = {area: area, name: area.name, saved: area.value, tried: null, timer: null, stopped: false,
                       sending: false};
            var said = document.createElement('p');
            said.className = 'lnl-autosave-status text-body-secondary small mt-1';
            said.setAttribute('role', 'status');
            said.textContent = 'Saves itself as you type.';
            box.said = said;

            function text() {
                return area.EasyMDE ? area.EasyMDE.value() : area.value;
            }
            box.text = text;

            function send() {
                var now = text();
                if (leaving || box.stopped || now === box.saved) { return; }
                if (box.sending) { box.timer = window.setTimeout(send, 1000); return; }  // one at a time, in order
                box.sending = true;
                var data = new FormData();
                data.append('csrfmiddlewaretoken', form.querySelector('[name="csrfmiddlewaretoken"]').value);
                data.append('opened', opened.value);
                data.append('field', box.name);
                data.append('text', now);
                if (box.tried !== null) { data.append('tried', box.tried); }  // its answer may have been lost
                box.tried = now;
                fetch(url, {
                    method: 'POST', body: data, credentials: 'same-origin',
                    signal: window.AbortSignal && AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined
                }).then(function (answer) {
                    return answer.json().catch(function () { return {}; }).then(function (body) {
                        if (answer.ok && body.saved) {
                            box.saved = now;
                            box.tried = null;
                            remember(box.name, body.mark);
                            said.textContent = 'Saved at ' + at(Date.now()) + '.';
                        } else if (body.error) {
                            if (answer.status === 409) { box.stopped = true; }
                            said.textContent = body.error;
                            said.classList.add('text-danger');
                        } else {
                            throw new Error();
                        }
                    });
                }).catch(function () {
                    said.textContent = "Not saved: the site couldn't be reached. Keep typing, it tries again, or press Save.";
                    said.classList.add('text-danger');
                }).then(function () { box.sending = false; });
            }

            function changed() {
                if (box.stopped) { return; }
                said.classList.remove('text-danger');
                if (text() !== box.saved) { said.textContent = 'Not saved yet.'; }
                window.clearTimeout(box.timer);
                box.timer = window.setTimeout(send, 3000);
            }

            // The editor is drawn by a script of its own, which may run after this one.
            function hookUp(tries) {
                if (area.EasyMDE) {
                    area.EasyMDE.codemirror.on('change', changed);
                    var drawn = area.EasyMDE.codemirror.getWrapperElement().closest('.EasyMDEContainer');
                    drawn.parentNode.insertBefore(said, drawn.nextSibling);
                } else if (tries > 0) {
                    window.setTimeout(function () { hookUp(tries - 1); }, 250);
                } else {
                    area.addEventListener('input', changed);
                    area.parentNode.insertBefore(said, area.nextSibling);
                }
            }
            hookUp(20);
            boxes.push(box);
        }

        NAMES.forEach(function (name) {
            var area = form.querySelector('textarea[name="' + name + '"]');
            if (area && !area.disabled && !area.readOnly) { watch(area); }
        });

        form.addEventListener('submit', function () {
            leaving = true;
            boxes.forEach(function (box) { window.clearTimeout(box.timer); });
        });
        window.addEventListener('beforeunload', function (event) {
            if (!leaving && boxes.some(function (box) { return box.text() !== box.saved; })) { event.preventDefault(); }
        });
    });
})();
