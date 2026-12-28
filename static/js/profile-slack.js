// A profile's Slack row (site_tmpl/userdetail.html, #profile-slack): asked for once the page is shown, since it asks
// Slack twice and Slack may be slow. Nothing shows when they aren't on Slack, Slack didn't answer, or the fetch failed.
document.addEventListener('DOMContentLoaded', function () {
    'use strict';
    const row = document.getElementById('profile-slack');
    if (!row) return;
    fetch(row.dataset.url, {credentials: 'same-origin'})
        .then(function (response) {
            if (!response.ok || response.redirected) throw new Error(response.status);
            return response.text();
        })
        .then(function (html) {
            if (html.trim()) row.outerHTML = html;
        })
        .catch(function () {});
});
