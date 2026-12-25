/* The letter editor's live preview (emails/letter_edit.html): a moment after typing stops, the words in the form are
   sent to the draft page and the email it draws replaces the preview. Nothing is saved. */
(function () {
    var form = document.getElementById('letter-form');
    var frame = document.getElementById('letter-preview');
    if (!form || !frame) return;
    var timer;
    var turn = 0;
    function refresh() {
        var mine = ++turn;
        fetch(form.dataset.draft, {method: 'POST', body: new FormData(form), credentials: 'same-origin'})
            .then(function (response) { return response.ok ? response.text() : null; })
            /* On a slow line an answer can come after the answer to later words. Only the latest is shown. */
            .then(function (html) { if (html && mine === turn) frame.srcdoc = html; })
            .catch(function () {});  // the line dropped: the preview stays as it was
    }
    function later() { clearTimeout(timer); timer = setTimeout(refresh, 600); }
    form.addEventListener('input', later);
    form.addEventListener('keyup', later);  // EasyMDE writes to the hidden box on each change, without an input event
    form.addEventListener('change', later);
    if ('typed' in form.dataset) refresh();  // back from a test or a refused save: the frame loads the saved words, not these
})();
