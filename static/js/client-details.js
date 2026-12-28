// The event form's box of client details (site_tmpl/event_form.html, #client-details): what is on file for each client
// and the payer picked, from events.views.orgs.details_for_event_form. It is fetched again when either picker changes,
// and when the person comes back to the page, since "Edit client" opens in another tab.
document.addEventListener('DOMContentLoaded', function () {
    'use strict';
    const box = document.getElementById('client-details');
    if (!box) return;
    const clients = document.getElementById('id_org');
    const payer = document.getElementById('id_billing_org');

    function picked(input) {
        return input ? input.value.split('|').filter(function (part) { return /^\d+$/.test(part); }) : [];
    }

    let asked = 0;
    function refresh() {
        const query = new URLSearchParams({clients: picked(clients).join(','), payer: picked(payer).join(',')});
        const mine = ++asked;
        if (!query.get('clients') && !query.get('payer')) {
            box.replaceChildren();
            box.removeAttribute('aria-busy');
            return;
        }
        box.setAttribute('aria-busy', 'true');
        fetch(box.dataset.url + '?' + query, {credentials: 'same-origin'})
            .then(function (response) {
                // A redirect is the login page, once they are signed out. It would break the form it is drawn in.
                if (!response.ok || response.redirected) throw new Error(response.status);
                return response.text();
            })
            .catch(function () { return '<p class="lnl-section-note">Couldn\'t load what is on file.</p>'; })
            .then(function (html) {
                if (mine !== asked) return;
                box.innerHTML = html;
                box.removeAttribute('aria-busy');
            });
    }

    // The pickers (django-ajax-selects) say "added" and "killed" through jQuery on their lists of picked items.
    if (window.jQuery) {
        window.jQuery(document).on('added killed', '#id_org_on_deck, #id_billing_org_on_deck', function () {
            setTimeout(refresh, 0);
        });
    }
    document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
    refresh();
});
