/* The event form's fees and discounts follow its price list: choosing another list hides the ones it doesn't have and
   unticks them. Opening the page only hides the empty ones, so one that has since left the list stays on the event
   until someone unticks it. The list's choices come from load_pricelist (events/views/mkedrm.py), whose address is on the element
   with data-load-pricelist-url. Services are chosen on the services page, at the event's price list, so they aren't here. */
document.addEventListener('DOMContentLoaded', function () {
    const pricelistSelect = document.getElementById('id_pricelist');
    const holder = document.querySelector('[data-load-pricelist-url]');
    const feesContainer = document.getElementById('div_id_applied_fees');
    const discountsContainer = document.getElementById('div_id_applied_discounts');
    // Someone who can't see what the event costs has no price list to follow.
    if (!pricelistSelect || !holder) return;
    const loadPricelistUrl = holder.dataset.loadPricelistUrl;

    function refreshCheckboxes(allowedList, container, opening) {
        if (!container) return;
        const checkboxes = container.querySelectorAll('input[type="checkbox"]');
        checkboxes.forEach(checkbox => {
            const isAllowed = allowedList.some(item => item.id === parseInt(checkbox.value, 10)) || (opening && checkbox.checked);
            const listItem = checkbox.closest('div');

            if (!isAllowed)  {
                checkbox.checked = false;
                if (listItem) listItem.style.display = 'none';
            } else {
                if (listItem) listItem.style.display = '';
            }
        });
    }
    const failed = document.createElement('div');
    failed.className = 'invalid-feedback';
    failed.setAttribute('role', 'alert');
    pricelistSelect.insertAdjacentElement('afterend', failed);

    function say(words) {
        failed.textContent = words;
        failed.classList.toggle('d-block', Boolean(words));
    }
    function changePricelist(newPricelistId, opening) {
        const chosen = () => pricelistSelect.value === String(newPricelistId);  // not one chosen since
        fetch(`${loadPricelistUrl}?pricelist=${newPricelistId}`)
            .then(response => {
                if (!response.ok) throw new Error(response.status);
                return response.json();
            })
            .then(data => {
                if (!chosen()) return;
                say('');
                refreshCheckboxes(data.fees, feesContainer, opening);
                refreshCheckboxes(data.discounts, discountsContainer, opening);
            })
            .catch(() => { if (chosen()) say("Couldn't load this price list's fees and discounts. Choose another, then this one again."); });
    }

    pricelistSelect.addEventListener('change', function () {
        changePricelist(this.value);
    });

    if (pricelistSelect.value) {
        changePricelist(pricelistSelect.value, true);
    }
});
