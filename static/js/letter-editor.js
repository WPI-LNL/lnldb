/* The letter editor's live preview (emails/letter_edit.html): a moment after typing stops, the words in the form are
   sent to the draft page and the email it draws replaces the preview. Nothing is saved. */
(function () {
    var form = document.getElementById('letter-form');
    var frame = document.getElementById('letter-preview');
    if (!form || !frame) return;
    var timer;
    function refresh() {
        fetch(form.dataset.draft, {method: 'POST', body: new FormData(form), credentials: 'same-origin'})
            .then(function (response) { return response.ok ? response.text() : null; })
            .then(function (html) { if (html) frame.srcdoc = html; });
    }
    function later() { clearTimeout(timer); timer = setTimeout(refresh, 600); }
    form.addEventListener('input', later);
    form.addEventListener('keyup', later);  // EasyMDE writes to the hidden box on each change, without an input event
    form.addEventListener('change', later);
    if ('typed' in form.dataset) refresh();  // back from a test or a refused save: the frame loads the saved words, not these
})();
