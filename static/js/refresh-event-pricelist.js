/* The event form's fees and discounts follow its price list: choosing another list hides the ones it doesn't have and
   unticks them. The list's choices come from load_pricelist (events/views/mkedrm.py), whose address is on the element
   with data-load-pricelist-url. Services are chosen on the services page, at the event's price list, so they aren't here. */
document.addEventListener('DOMContentLoaded', function () {
    const pricelistSelect = document.getElementById('id_pricelist');
    const holder = document.querySelector('[data-load-pricelist-url]');
    const feesContainer = document.getElementById('div_id_applied_fees');
    const discountsContainer = document.getElementById('div_id_applied_discounts');
    // Someone who can't see what the event costs has no price list to follow.
    if (!pricelistSelect || !holder) return;
    const loadPricelistUrl = holder.dataset.loadPricelistUrl;

    function refreshCheckboxes(allowedList, container) {
        if (!container) return;
        const checkboxes = container.querySelectorAll('input[type="checkbox"]');
        checkboxes.forEach(checkbox => {
            const isAllowed = allowedList.some(item => item.id === parseInt(checkbox.value, 10));
            const listItem = checkbox.closest('div');

            if (!isAllowed)  {
                checkbox.checked = false;
                if (listItem) listItem.style.display = 'none';
            } else {
                if (listItem) listItem.style.display = '';
            }
        });
    }
    function changePricelist(newPricelistId) {
        fetch(`${loadPricelistUrl}?pricelist=${newPricelistId}`)
            .then(response => response.json())
            .then(data => {
                refreshCheckboxes(data.fees, feesContainer);
                refreshCheckboxes(data.discounts, discountsContainer);
            })
            .catch(error => console.error('Error loading new pricelist:', error));
    }

    pricelistSelect.addEventListener('change', function () {
        changePricelist(this.value);
    });

    if (pricelistSelect.value) {
        changePricelist(pricelistSelect.value);
    }
});
