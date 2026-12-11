document.addEventListener('DOMContentLoaded', function () {
    const pricelistSelect = document.getElementById('id_pricelist');
    const servicesContainer = document.querySelector('#services tbody');
    const feesContainer = document.getElementById('div_id_applied_fees');
    const discountsContainer = document.getElementById('div_id_applied_discounts');
    // Someone who can't see what the event costs has no price list to follow.
    if (!pricelistSelect) return;
    const loadPricelistUrl = document.getElementById('services').dataset.loadPricelistUrl;

    function refreshServices(serviceList) {
        // Someone who can't change the event's charges sees the services as plain text.
        if (!servicesContainer) return;
        const fields = servicesContainer.querySelectorAll('select[id$="-service"]');
        // Each box keeps its own empty choice ("Choose a service").
        const blank = field => {
            const first = field.querySelector('option[value=""]');
            field.replaceChildren(new Option(first ? first.textContent : '---------', '', true, true));
        };
        if (!serviceList) {
            fields.forEach(blank);
            return;
        }
        fields.forEach(field => {
            const preserveValue = field.value;
            blank(field);
            serviceList.forEach(item => {
                const option = document.createElement('option');
                option.value = item.id;
                option.textContent = item.longname;
                if (preserveValue && String(item.id) === preserveValue) {
                    option.selected = true;
                }
                field.appendChild(option);
            })
        })
    }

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
                refreshServices(data.services);
                refreshCheckboxes(data.fees, feesContainer);
                refreshCheckboxes(data.discounts, discountsContainer);
            })
            .catch(error => console.error('Error loading new pricelist:', error));
    }

    pricelistSelect.addEventListener('change', function () {
        changePricelist(this.value);
    });

    if (servicesContainer) servicesContainer.addEventListener('formset:row-added', function () {
        changePricelist(pricelistSelect.value);
    });

    if (pricelistSelect.value) {
        changePricelist(pricelistSelect.value);
    }
});
