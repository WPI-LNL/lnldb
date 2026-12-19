// Preferences' calendar invites (accounts.forms.UserPreferencesForm). While "Every kind of meeting" is ticked, every
// kind shows ticked and can't be changed; unticking it puts back the kinds the person picked. Locked boxes aren't sent,
// and the form keeps the saved kinds while every kind is ticked. Without this script the kinds only fade (CSS).
(function () {
    'use strict';
    var every = document.getElementById('id_meeting_invites_all');
    if (!every) {
        return;
    }
    var kinds = document.querySelectorAll('.lnl-pref-kinds input[type="checkbox"]');
    var picked = new Map();
    kinds.forEach(function (box) {
        picked.set(box, box.checked);
        box.addEventListener('change', function () { picked.set(box, box.checked); });
    });

    function show() {
        kinds.forEach(function (box) {
            box.disabled = every.checked;
            box.checked = every.checked || picked.get(box);
        });
    }

    every.addEventListener('change', show);
    show();
}());
