/* The letter editor's live preview (emails/letter_edit.html): a moment after typing stops, the words in the form are
   sent to the draft page and the email it draws replaces the preview. Nothing is saved. Words the preview already shows
   are not sent again, so moving through the text with the arrow keys asks for nothing. */
(function () {
    var form = document.getElementById('letter-form');
    var frame = document.getElementById('letter-preview');
    var said = document.getElementById('letter-said');
    if (!form || !frame) return;
    var OLD = 'The preview is out of date.';
    var timer;
    var turn = 0;
    function words() { return new URLSearchParams(new FormData(form)).toString(); }
    /* The words the preview shows, or was last asked for. The frame opens on the saved ones, which the form holds too. */
    var shown = 'typed' in form.dataset ? null : words();
    function refresh() {
        var typed = words();
        if (typed === shown) return;
        shown = typed;
        var mine = ++turn;
        fetch(form.dataset.draft, {method: 'POST', body: new FormData(form), credentials: 'same-origin'})
            .then(function (response) { return response.ok ? response.text() : null; })
            /* On a slow line an answer can come after the answer to later words. Only the latest is shown. */
            .then(function (html) {
                if (html && mine === turn) frame.srcdoc = html;
                /* Refused: these words are not shown, so the next key asks again. */
                if (!html && mine === turn) shown = null;
                if (mine === turn) said.textContent = html ? '' : OLD;
            })
            /* The line dropped: the preview stays as it was, and the next key asks again. */
            .catch(function () { if (mine === turn) { shown = null; said.textContent = OLD; } });
    }
    function later() { clearTimeout(timer); timer = setTimeout(refresh, 600); }
    form.addEventListener('input', later);
    form.addEventListener('keyup', later);  // EasyMDE writes to the hidden box on each change, without an input event
    form.addEventListener('change', later);
    if ('typed' in form.dataset) refresh();  // back from a test or a refused save: the frame loads the saved words, not these
})();
